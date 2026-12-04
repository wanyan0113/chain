"""Ordered execution instances survive conversion, review and FDNA propagation."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fdna.bridge_intake import draft_mapping, compile_bundle
from fdna.equipment_bridge import bridge
from fdna.engine import evaluate
from fdna.model import ModelError
from fdna.workflow_common import make_model


def source(subjects=('eye', 'coord1', 'coord2', 'act')):
    roles=['insight']+['coordination']*(len(subjects)-2)+['manifestation']
    steps=[dict(id=f's{i}', activity={'insight':'observe','coordination':'decide','manifestation':'act'}[r],
                role=r, artifact=a) for i,(r,a) in enumerate(zip(roles,subjects))]
    links=[dict(**{'from':a,'to':b}, communicates=True, blocking_issue_ids=[])
           for a,b in zip(subjects,subjects[1:])]
    chain=dict(id='selected', artifacts={s['id']:s['artifact'] for s in steps}, link_evidence=links,
               plan=dict(mode='ordered_steps', steps=steps,
                         members={r:list(dict.fromkeys(s['artifact'] for s in steps if s['role']==r)) for r in set(roles)},
                         connections=[dict(**{'from':a,'to':b},relation='communication') for a,b in zip(subjects,subjects[1:])]))
    return dict(status='complete', network=dict(chains=['selected']), tasks=[dict(task='task', chains=[chain])])


def approved(report):
    mapping=draft_mapping(report)
    mapping['review_gate'].update(status='approved_assumption',reviewed_by='test',note='synthetic assumptions')
    for a in mapping['activities']:
        a.update(context='synthetic task',state_identity_reason='per execution product')
        a['metric']['definition']='synthetic product quality'
    for a in mapping['state_sharing']:
        a.update(rationale='separate execution products',coupling='fixed synthetic condition',resource_scope='no scheduling')
    for a in mapping['activities']+mapping['state_sharing']:
        a.update(review_status='approved_assumption',review_note='synthetic assumption')
    for r in mapping['reviews']:
        r.update(status='approved_assumption',rationale='synthetic consumption')
    return mapping


class OrderedBridgeTests(unittest.TestCase):
    def test_variable_length_and_unselected_candidates(self):
        for count in (3,5,7):
            report=source(tuple(['eye']+[f'coord{i}' for i in range(count-2)]+['act']))
            report['tasks'][0]['chains'].append(dict(id='unselected'))
            network,_=bridge(report,approved(report))
            self.assertEqual(len(network['nodes']),count)
            self.assertEqual(len(network['edges']),count-1)

    def test_four_steps_compile_and_propagate_without_collapsing_coordinators(self):
        report=source();mapping=approved(report);network,side=bridge(report,mapping)
        nodes=[a['id'] for a in mapping['activities']]
        self.assertEqual(network['edges'],sorted([dict(feeder=a,receiver=b) for a,b in zip(nodes,nodes[1:])],key=lambda e:(e['feeder'],e['receiver'])))
        self.assertEqual(len(network['nodes']),4)
        self.assertEqual([a['step_id'] for a in side['capability_instances'].values()],['s0','s1','s2','s3'])
        model=make_model(network)
        for e in model['edges']:e.update(alpha=1.,beta=0.)
        scenario=dict(id='test',basis='synthetic',node_values={nodes[0]:80.})
        base=evaluate(model,scenario)
        after=evaluate(model,scenario,intervention=dict(basis='synthetic',node_values={nodes[1]:20.}))
        self.assertEqual([n['value'] for n in base['nodes']],[80.]*4)
        self.assertEqual({n['id']:n['value'] for n in after['nodes']},{nodes[0]:80.,**{n:20. for n in nodes[1:]}})
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)/'compiled';compile_bundle(report,mapping,out)
            self.assertEqual(json.loads((out/'输入_拓扑.json').read_text(encoding='utf8')),network)

    def test_repeated_member_stays_distinct_and_requires_shared_state(self):
        report=source(('eye','coord1','coord2','coord1','act'));mapping=approved(report)
        network,_=bridge(report,mapping)
        self.assertEqual(len(network['nodes']),5)
        self.assertEqual(len(mapping['state_sharing']),1)
        mapping['state_sharing']=[]
        with self.assertRaises(ModelError):bridge(report,mapping)

    def test_step_binding_and_source_consistency_are_checked(self):
        for kind in ('missing','duplicate','wrong_subject','wrong_role','members','artifacts','connections'):
            report=source();mapping=approved(report)
            if kind=='missing':mapping['activities'].pop()
            elif kind=='duplicate':mapping['activities'][2]['step_id']='s1'
            elif kind=='wrong_subject':mapping['activities'][1]['subject']='coord2'
            elif kind=='wrong_role':mapping['activities'][1]['role']='insight'
            else:
                chain=report['tasks'][0]['chains'][0]
                if kind=='members':chain['plan']['members']['coordination'].pop()
                elif kind=='artifacts':chain['artifacts']['s1']='other'
                else:chain['plan']['connections'].pop()
                # Rebuild binding so source hash alone does not mask validation.
                from fdna.structure import digest
                mapping['source_report_sha256']=digest(report)
            with self.subTest(kind=kind),self.assertRaises(ModelError):bridge(report,mapping)

    def test_pending_draft_and_missing_links_do_not_export(self):
        report=source()
        with self.assertRaises(ModelError):bridge(report,draft_mapping(report))
        report['tasks'][0]['chains'][0]['link_evidence'].pop()
        with self.assertRaises(ModelError):bridge(report,approved(report))

    def test_reverse_physical_link_uses_validated_execution_direction(self):
        report=source()
        e=report['tasks'][0]['chains'][0]['link_evidence'][0]
        e.update(used_from=e['from'],used_to=e['to'],reversed_physical_link=True)
        e['from'],e['to']=e['to'],e['from']
        network,_=bridge(report,approved(report))
        self.assertEqual(len(network['edges']),3)

    def test_real_design_report(self):
        from tests.test_sequences import make_fixture, ROOT
        from design.engine import design
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as directory:
            root=Path(directory)
            doc,_=make_fixture(root,('observe','decide','decide','act'))
            coordinator=next(a for a in doc['artifacts'] if a['id']=='demo-coordinator')
            doc['artifacts'].append({**deepcopy(coordinator),'id':'coordinator-2'})
            edge=doc['links'][0]
            doc['links']=[{**deepcopy(edge),'from':a['id'],'to':b['id'],'controls':True}
                          for a in doc['artifacts'] for b in doc['artifacts'] if a['id']!=b['id']]
            with patch('design.knowledge.KNOWLEDGE_ROOT',root):report=design(doc)
        self.assertEqual(report['status'],'complete')
        network,_=bridge(report,approved(report))
        self.assertEqual(len(network['nodes']),4*len(report['network']['chains']))
        self.assertEqual(len(network['edges']),3*len(report['network']['chains']))

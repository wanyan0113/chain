from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from fdna.capability_state_bridge import draft,compile_states,node_id,model_template
from fdna.equipment_bridge import bridge
from fdna.bridge_intake import compile_bundle,inspect_mapping
from fdna.graph_analysis import analyze as analyze_graph,from_model
from fdna.edge_analysis import analyze,default_config
from fdna.edge_analysis_io import direct_jobs
from fdna.edge_analysis_verify import verify
from fdna.model import validate_model
from fdna.structure import digest

ROOT=Path(__file__).resolve().parents[1]
CAP='http://example.org/arcaneweb#RapidResponseCoordinationCapability'
OTHER='http://example.org/arcaneweb#MultiArtifactOrchestrationCapability'


def source():return json.loads((ROOT/'docs/edge-path-analysis/shared-coordinator/evidence/design-report.json').read_text(encoding='utf8'))


def approved(report,scenario='scene-A'):
    m=draft(report,scenario);m['review_gate'].update(status='approved_assumption',reviewed_by='test fixture',note='one capability SE; union of unique approved feeders')
    for n in m['states']:n.update(review_status='approved_assumption',review_note='explicit synthetic ability state')
    for r in m['reviews']:r.update(status='approved_assumption',rationale='explicit synthetic capability dependency')
    return m


class CapabilityStateBridgeTests(unittest.TestCase):
    def test_shared_capability_one_node_three_task_references(self):
        report=source();m=approved(report);network,side=bridge(report,m)
        self.assertEqual((len(network['nodes']),len(network['edges'])),(7,6))
        shared=[n for n in side['capability_instances'].values() if n['subject']=='C_shared']
        self.assertEqual(len(shared),1);self.assertEqual(shared[0]['capability'],CAP)
        self.assertEqual(shared[0]['tasks'],['T1','T2','T3']);self.assertEqual(len(shared[0]['task_references']),3)
        self.assertEqual(sum(e['receiver']==shared[0]['id'] for e in network['edges']),3)
        self.assertEqual(sum(e['feeder']==shared[0]['id'] for e in network['edges']),3)
        model=model_template(network,side);validate_model(model)
        self.assertTrue(all(e['alpha'] is None and e['beta'] is None for e in model['edges']))
        structure=analyze_graph(from_model(model,side));n=next(n for n in structure['nodes'] if n['id']==shared[0]['id'])
        self.assertEqual(n['betweenness'],9);self.assertAlmostEqual(n['betweenness_normalized'],.3)
        self.assertEqual(n['closeness_in'],.5);self.assertEqual(n['closeness_out'],.5)

    def test_different_ability_same_member_is_not_merged(self):
        report=source();task=report['tasks'][1];task['required_capabilities']['coordination']=[OTHER]
        for row in task['selection']:
            if row.get('artifact')=='C_shared':row['ontology_capabilities'].append(OTHER)
        report['ontology_inference']['relations']['capabilities']['C_shared'].append(OTHER)
        network,side=compile_states(report,approved(report))
        shared=[n for n in side['capability_instances'].values() if n['subject']=='C_shared']
        self.assertEqual(len(shared),2);self.assertEqual({n['capability'] for n in shared},{CAP,OTHER});self.assertEqual(len(network['nodes']),8)

    def test_explicit_alias_binding_resolves_same_capability(self):
        report=source();task=report['tasks'][1];task['required_capabilities']['coordination']=['快速响应能力']
        task['ontology_bindings'].append(dict(role='coordination',capability='快速响应能力',status='mapped',canonical_uri=CAP))
        m=approved(report);network,_=compile_states(report,m)
        self.assertEqual(len(network['nodes']),7)
        task['ontology_bindings']=[b for b in task['ontology_bindings'] if b.get('capability')!='快速响应能力']
        with self.assertRaisesRegex(ValueError,'规范URI'):draft(report,'scene-A')

    def test_scenario_and_task_changes_do_not_confuse_identity(self):
        report=source();first=draft(report,'A');second=draft(report,'B')
        self.assertFalse({n['id'] for n in first['states']}&{n['id'] for n in second['states']})
        subset=draft(report,'A',[report['network']['chains'][0]])
        self.assertTrue({n['id'] for n in subset['states']}<={n['id'] for n in first['states']})
        self.assertEqual(len(subset['states']),3)

    def test_pending_unknown_capability_tampering_and_task_copy_rejected(self):
        report=source();m=approved(report)
        bad=deepcopy(m);bad['review_gate']['status']='pending'
        self.assertEqual(inspect_mapping(report,bad)['status'],'blocked')
        for kind in ('duplicate','references','capability','source'):
            bad=deepcopy(m)
            if kind=='duplicate':bad['states'].append(deepcopy(bad['states'][0]))
            if kind=='references':bad['states'][0]['task_references']=[]
            if kind=='capability':bad['states'][0]['capability']=OTHER
            if kind=='source':bad['source_report_sha256']='0'*64
            with self.subTest(kind=kind),self.assertRaises(ValueError):compile_states(report,bad)
        report['tasks'][0]['required_capabilities']['coordination']=[OTHER]
        with self.assertRaisesRegex(ValueError,'本体能力证据'):draft(report,'A')

    def test_repeated_task_edge_deduplicated_and_provenance_retained(self):
        report=source();first=next(c for c in report['tasks'][0]['chains'] if c['id'] in report['network']['chains'])
        task=report['tasks'][1]
        for chain in task['chains']:
            if chain['id'] not in report['network']['chains']:continue
            chain['artifacts']['insight']='O1';chain['plan']['members']['insight']=['O1']
            chain['plan']['connections'][0]['from']='O1';chain['link_evidence'][0]['from']='O1'
        row=deepcopy(next(s for s in report['tasks'][0]['selection'] if s['artifact']=='O1'));task['selection'].append(row)
        network,side=compile_states(report,approved(report))
        a=node_id('scene-A','O1','http://example.org/arcaneweb#AirInsightCapability');b=node_id('scene-A','C_shared',CAP)
        candidates=[e for e in side['candidates'] if (e['feeder'],e['receiver'])==(a,b)]
        self.assertEqual(len(candidates),1);self.assertEqual(len(candidates[0]['references']),2)
        self.assertEqual(len(network['edges']),5)

    def test_missing_connection_and_unreviewed_edge_never_auto_approved(self):
        report=source();m=approved(report);m['reviews'][0]['status']='pending'
        network,side=compile_states(report,m)
        self.assertEqual(len(network['edges']),5);self.assertFalse(side['candidates'][0]['exported'])
        for task in report['tasks']:
            for chain in task['chains']:
                if chain['id'] in report['network']['chains']:chain['link_evidence']=[]
        with self.assertRaisesRegex(ValueError,'通信'):compile_states(report,approved(report))

    def test_multistep_and_cycle_after_identity_merge(self):
        from tests.test_bridge_ordered_steps import source as ordered_source
        report=ordered_source(('A','B','A','F'));task=report['tasks'][0];chain=task['chains'][0]
        # Same subject must have one role. Use a repeated coordination member.
        report=ordered_source(('O','A','B','A','F'));task=report['tasks'][0];chain=task['chains'][0]
        for step in chain['plan']['steps']:
            step['required_capabilities']=['urn:test:'+step['role']]
        task['selection']=[dict(artifact=s['artifact'],accepted=True,step=s['id']) for s in chain['plan']['steps']]
        report['ontology_inference']=dict(relations=dict(capabilities={s['artifact']:s['required_capabilities'] for s in chain['plan']['steps']}))
        with self.assertRaisesRegex(ValueError,'成环'):compile_states(report,approved(report))
        # Different coordination capabilities on the same member remain distinct and avoid that cycle.
        chain['plan']['steps'][3]['required_capabilities']=['urn:test:coordination-2']
        report['ontology_inference']['relations']['capabilities']['A'].append('urn:test:coordination-2')
        network,_=compile_states(report,approved(report));self.assertEqual(len(network['nodes']),5)

    def test_compile_export_with_unknown_parameters_and_shared_fdna_degradation(self):
        report=source();m=approved(report);network,side=compile_states(report,m)
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)/'new';compile_bundle(report,m,out)
            model=json.loads((out/'model_template.json').read_text(encoding='utf8'))
            self.assertTrue((out/'task_references.json').exists())
            self.assertEqual(len(model['nodes']),7)
        for e in model['edges']:e.update(alpha=.6,beta=80.)
        roots=sorted(set(network['nodes'])-{e['receiver'] for e in network['edges']})
        targets={n:1. for n,s in side['capability_instances'].items() if s['role']=='manifestation'}
        bundle=dict(id='test',basis='synthetic capability states',data_kind='simulated',model=model,mapping=side,
                    scenarios=[dict(id='s',basis='synthetic roots',node_values={n:70. for n in roots})])
        config=default_config(targets,roots);config['retained_fractions']=[1.,0.]
        result=analyze(direct_jobs(bundle),config);verify(result)
        shared=node_id('scene-A','C_shared',CAP)
        row=next(r for r in result['jobs'][0]['nodes_analysis']['records'] if r['id']==shared and r['fraction']==0)
        self.assertTrue(all(row['per_node_loss'][t]>0 for t in targets));self.assertAlmostEqual(row['loss'],.492)

    def test_import_and_structural_projection_validate_declared_identity(self):
        report=source();network,side=compile_states(report,approved(report));model=model_template(network,side)
        for kind in ('identity','reverse_reference','role'):
            bad=deepcopy(side)
            first=next(iter(bad['capability_instances'].values()))
            if kind=='identity':first['capability']=OTHER
            if kind=='reverse_reference':bad['task_references']={}
            if kind=='role':first['role']='coordination' if first['role']!='coordination' else 'insight'
            with self.subTest(kind=kind),self.assertRaises(ValueError):from_model(model,bad)

    def test_multiple_capabilities_in_one_single_member_slot_stay_separate(self):
        report=source()
        for task in report['tasks']:
            task['required_capabilities']['coordination'].append(OTHER)
            for row in task['selection']:
                if row.get('artifact')=='C_shared':row['ontology_capabilities'].append(OTHER)
        report['ontology_inference']['relations']['capabilities']['C_shared'].append(OTHER)
        network,side=compile_states(report,approved(report))
        self.assertEqual(len(network['nodes']),8);self.assertEqual(len(network['edges']),12)
        self.assertEqual(len([s for s in side['capability_instances'].values() if s['subject']=='C_shared']),2)
        model=model_template(network,side);validate_model(model)
        ids={s['id'] for s in side['capability_instances'].values() if s['subject']=='C_shared'}
        self.assertEqual(len({n['subject'] for n in model['nodes'] if n['id'] in ids}),1)
        from fdna.engine import evaluate
        for e in model['edges']:e.update(alpha=.6,beta=80.)
        roots=set(network['nodes'])-{e['receiver'] for e in network['edges']}
        scene=dict(id='s',basis='synthetic',node_values={n:70. for n in roots})
        before={n['id']:n['value'] for n in evaluate(model,scene)['nodes']}
        one=node_id('scene-A','C_shared',CAP);other=node_id('scene-A','C_shared',OTHER)
        after={n['id']:n['value'] for n in evaluate(model,scene,intervention=dict(basis='single ability only',node_values={one:0.}))['nodes']}
        self.assertEqual(after[one],0.);self.assertEqual(after[other],before[other])

    def test_multiple_members_in_one_stage_remain_unsupported(self):
        report=source()
        chain=next(c for c in report['tasks'][0]['chains'] if c['id'] in report['network']['chains'])
        chain['plan']['members']['coordination'].append('C_alt')
        with self.assertRaisesRegex(ValueError,'成员不一致'):draft(report,'A')

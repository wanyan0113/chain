from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from design.plans import attach_plan
from fdna.bridge_intake import inspect_mapping, compile_bundle
from fdna.equipment_bridge import bridge
from fdna.structure import digest
from workflow_tools.confluence_case import case_document, product_mapping, fdna_input


def fixture():
    """Small unit fixture only; actual OWL/design execution is the integration CLI."""
    doc=case_document();tasks=[];selected=[];artifacts={a['id']:a for a in doc['artifacts']}
    for i,task in enumerate(doc['tasks'],1):
        members=dict(insight=f'O{i}',coordination=f'C{i}',manifestation=f'F{i}')
        chain=dict(id='c'+str(i),task=task['id'],artifacts=members,start_s=task['start_s'],end_s=task['start_s']+3,
                   link_evidence=[deepcopy(e) for e in doc['links'] if (e['from'],e['to']) in [(f'O{i}',f'C{i}'),(f'C{i}',f'F{i}')]])
        attach_plan(chain,artifacts);tasks.append(dict(task=task['id'],chains=[chain]));selected.append(chain['id'])
    report=dict(status='complete',input_sha256=digest(doc),tasks=tasks,network=dict(chains=selected,
        relations=[dict(kind='serial',**{'from':'c'+a[1:],'to':'c'+b[1:]}) for a,b in [('T1','T2'),('T1','T3'),('T2','T3')]]))
    mapping,slots=product_mapping(report,doc)
    return doc,report,mapping,slots


def rebind(doc,report,mapping):
    report['input_sha256']=digest(doc);mapping['source_report_sha256']=digest(report)
    for rule in mapping['reviews']:
        if 'cross_chain' in rule:rule['cross_chain']['source_input_sha256']=digest(doc)


class CrossChainBridgeTests(unittest.TestCase):
    def test_explicit_cross_task_contracts_make_connected_branch_and_merge(self):
        doc,report,mapping,slots=fixture();network,side=bridge(report,mapping,source_document=doc)
        self.assertEqual((len(network['nodes']),len(network['edges'])),(9,9))
        cross=[c for c in side['candidates'] if c.get('cross_chain_evidence')]
        self.assertEqual(len(cross),3);self.assertTrue(all(c['exported'] for c in cross))
        self.assertEqual(sum(e['feeder']==slots['T1','manifestation']['id'] for e in network['edges']),2)
        self.assertEqual(sum(e['receiver']==slots['T3','coordination']['id'] for e in network['edges']),3)
        bundle,config=fdna_input(network,side)
        from fdna.edge_analysis_io import direct_jobs
        from fdna.edge_analysis import analyze
        from fdna.edge_analysis_verify import verify
        result=analyze(direct_jobs(bundle),config);self.assertEqual(verify(result)['status'],'passed')
        self.assertEqual(len(result['jobs'][0]['structure']['graph_summary']['weak_components']),1)

    def test_source_document_and_contract_are_mandatory(self):
        doc,report,mapping,_=fixture()
        self.assertEqual(inspect_mapping(report,mapping)['status'],'blocked')
        with self.assertRaisesRegex(ValueError,'source_document'):bridge(report,mapping)
        del mapping['reviews'][-1]['cross_chain']
        with self.assertRaisesRegex(ValueError,'契约'):bridge(report,mapping,source_document=doc)

    def test_document_tampering_or_wrong_contract_binding_rejected(self):
        doc,report,mapping,_=fixture();changed=deepcopy(doc);changed['scope']+=' changed'
        with self.assertRaisesRegex(ValueError,'摘要'):bridge(report,mapping,source_document=changed)
        for field,value in [('source_input_sha256','0'*64),('after_task','T1')]:
            m=deepcopy(mapping);m['reviews'][-1]['cross_chain'][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):bridge(report,m,source_document=doc)

    def test_missing_or_out_of_range_or_blocked_channel_cannot_export(self):
        for change in ('missing','communication','range','issue'):
            doc,report,mapping,_=fixture()
            own=next(e for e in doc['links'] if (e['from'],e['to'])==('F2','C3'))
            if change=='missing':doc['links'].remove(own)
            if change=='communication':own['communicates']=False
            if change=='range':own['distance']['value']=own['max_distance']['value']
            if change=='issue':own['blocking_issue_ids']=['unresolved_delivery']
            rebind(doc,report,mapping)
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'连接'):bridge(report,mapping,source_document=doc)

    def test_no_dependency_or_missing_selected_serial_relation_rejected(self):
        doc,report,mapping,_=fixture();doc['dependencies']=doc['dependencies'][:-1];rebind(doc,report,mapping)
        with self.assertRaisesRegex(ValueError,'先后约束'):bridge(report,mapping,source_document=doc)
        doc,report,mapping,_=fixture();report['network']['relations'].pop();rebind(doc,report,mapping)
        with self.assertRaisesRegex(ValueError,'已选网关系'):bridge(report,mapping,source_document=doc)

    def test_early_delivery_or_unmatched_product_rejected(self):
        doc,report,mapping,_=fixture();report['tasks'][0]['chains'][0]['end_s']=7;rebind(doc,report,mapping)
        with self.assertRaisesRegex(ValueError,'完成|交付'):bridge(report,mapping,source_document=doc)
        doc,report,mapping,_=fixture();mapping['reviews'][-1]['product']='not_consumed'
        with self.assertRaisesRegex(ValueError,'消费'):bridge(report,mapping,source_document=doc)

    def test_pending_cross_contracts_do_not_silently_export(self):
        doc,report,mapping,_=fixture()
        for r in mapping['reviews']:
            if 'cross_chain' in r:r['status']='pending'
        network,side=bridge(report,mapping,source_document=doc)
        self.assertEqual(len(network['edges']),6)
        self.assertTrue(all(not r['exported'] for r in side['candidates'] if r.get('cross_chain_evidence')))

    def test_compile_manifest_contains_the_bound_source_document(self):
        doc,report,mapping,_=fixture()
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)/'compiled';compile_bundle(report,mapping,out,source_document=doc)
            manifest=json.loads((out/'manifest.json').read_text(encoding='utf8'))
            self.assertIn('source_document.json',manifest)
            self.assertEqual(json.loads((out/'source_document.json').read_text(encoding='utf8')),doc)

    def test_same_chain_cannot_mislabel_a_cross_contract(self):
        doc,report,mapping,_=fixture();mapping['reviews'][0]['cross_chain']=deepcopy(mapping['reviews'][-1]['cross_chain'])
        with self.assertRaisesRegex(ValueError,'同链'):bridge(report,mapping,source_document=doc)

from copy import deepcopy
import unittest

from design.plans import attach_plan
from fdna.bridge_intake import draft_mapping
from fdna.equipment_bridge import bridge
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs
from fdna.edge_analysis_verify import verify
from fdna.graph_analysis import analyze as graph_analyze
from fdna.graph_analysis_verify import verify as graph_verify
from fdna.structure import digest
from workflow_tools.verify_edge_path_analysis import register_simulated_mapping, bundle_for_network
from workflow_tools.verify_shared_coordinator import source_document, member_graph, condition_bundle, check_hand_values


def fixture():
    doc=source_document();tasks=[];artifacts={a['id']:a for a in doc['artifacts']}
    for i in range(1,4):
        chain=dict(id=f'chain-{i}',task=f'T{i}',start_s=0,end_s=3,artifacts=dict(insight=f'O{i}',coordination='C_shared',manifestation=f'F{i}'),
                   link_evidence=[deepcopy(e) for e in doc['links'] if (e['from'],e['to']) in [(f'O{i}','C_shared'),('C_shared',f'F{i}')]])
        attach_plan(chain,artifacts);tasks.append(dict(task=f'T{i}',chains=[chain]))
    report=dict(status='complete',input_sha256=digest(doc),tasks=tasks,network=dict(chains=[t['chains'][0]['id'] for t in tasks],relations=[]))
    mapping=register_simulated_mapping(report)
    return report,mapping


class SharedCoordinatorCaseTests(unittest.TestCase):
    def test_source_has_shared_and_alternative_members_not_preselected_chains(self):
        doc=source_document()
        self.assertEqual(len(doc['artifacts']),8)
        self.assertEqual([a['capacity'] for a in doc['artifacts'] if a['id']=='C_shared'],[3])
        self.assertTrue(all(t['start_s']==0 for t in doc['tasks']))
        self.assertFalse(doc['dependencies'])
        self.assertTrue(all('role' not in a and 'capabilities' not in a for a in doc['artifacts']))

    def test_shared_identity_preserved_without_automatic_state_merging(self):
        report,mapping=fixture();network,side=bridge(report,mapping)
        self.assertEqual((len(network['nodes']),len(network['edges'])),(9,6))
        shared=[n for n,a in side['capability_instances'].items() if a['subject']=='C_shared']
        self.assertEqual(len(shared),3);self.assertEqual(len(set(shared)),3)
        self.assertEqual(set(side['state_sharing'][0]['instance_ids']),set(shared))

    def test_unregistered_sharing_and_implicit_merge_are_rejected(self):
        report,mapping=fixture()
        missing=deepcopy(mapping);missing['state_sharing']=[]
        with self.assertRaisesRegex(ValueError,'共享'):bridge(report,missing)
        mapping['state_sharing'][0]['mode']='one_merged_state'
        with self.assertRaisesRegex(ValueError,'不同任务产品状态'):bridge(report,mapping)

    def test_hand_values_for_member_product_and_declared_condition_graphs(self):
        report,mapping=fixture();network,side=bridge(report,mapping);bundle,cfg=bundle_for_network(network,side)
        cfg.update(retained_fractions=[1.,.5,0.])
        member=graph_analyze(member_graph(report));graph_verify(member)
        products=analyze(direct_jobs(bundle),cfg);verify(products)
        conditioned=condition_bundle(bundle);newcfg=deepcopy(cfg);newcfg['path_sources'].append('S_shared')
        extra=analyze(direct_jobs(conditioned),newcfg);verify(extra)
        checks=check_hand_values(member,products['jobs'][0]['structure'],extra['jobs'][0]['structure'])
        self.assertEqual(len(checks),32)
        self.assertEqual(len(member['graph_summary']['weak_components']),1)
        self.assertEqual(len(products['jobs'][0]['structure']['graph_summary']['weak_components']),3)
        self.assertEqual(len(extra['jobs'][0]['structure']['graph_summary']['weak_components']),1)

    def test_single_product_degradation_is_not_whole_member_degradation(self):
        report,mapping=fixture();network,side=bridge(report,mapping);bundle,cfg=bundle_for_network(network,side)
        products=analyze(direct_jobs(bundle),cfg)['jobs'][0]
        state=next(n for n,a in side['capability_instances'].items() if a['subject']=='C_shared')
        ownchain=side['capability_instances'][state]['chain_id']
        targets={n:a for n,a in side['capability_instances'].items() if a['role']=='manifestation'}
        rows=[r for r in products['nodes_analysis']['records'] if r['id']==state and r['fraction']==0]
        for row in rows:
            for n,a in targets.items():
                self.assertEqual(row['per_node_loss'][n]>0,a['chain_id']==ownchain)

    def test_common_condition_affects_all_targets_without_merging_products(self):
        report,mapping=fixture();network,side=bridge(report,mapping);bundle,cfg=bundle_for_network(network,side)
        conditioned=condition_bundle(bundle);cfg['path_sources'].append('S_shared')
        result=analyze(direct_jobs(conditioned),cfg);verify(result)
        rows=[r for r in result['jobs'][0]['nodes_analysis']['records'] if r['id']=='S_shared' and r['fraction']==0]
        self.assertTrue(rows)
        self.assertTrue(all(all(r['per_node_loss'][n]>0 for n in cfg['targets']) for r in rows))
        self.assertTrue(conditioned['mapping']['policies']['explicit_condition_fixture_not_automatic_bridge_output'])

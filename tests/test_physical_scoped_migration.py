from copy import deepcopy
import unittest

from design.plans import reuse_identities, resource_conflicts
from fdna.structure import digest
from task_flow.physical_scoped_migration import example, run, verify, compile_inputs, chain_records


class ComponentReuseTests(unittest.TestCase):
    def scene(self):
        return dict(policies=dict(physical_resource_mode='shared_equipment_v1', reuse_identity_scope='component'),
                    artifacts=[dict(id=n, attributes=dict(physical_id='physical-one', source_component_id=c),
                                    capacity=1, consumable=False, inventory=0, cooldown_s=0)
                               for n,c in [('a','decision'),('b','action'),('a-other-role','decision')]])

    def test_reuse_scope_is_distinct_from_resource_identity(self):
        scene=self.scene()
        self.assertEqual(reuse_identities(scene,['a','b']),{'decision','action'})
        self.assertEqual(reuse_identities(scene,['a','a-other-role']),{'decision'})
        scene['policies'].pop('reuse_identity_scope')
        self.assertEqual(reuse_identities(scene,['a','b']),{'physical-one'})

    def test_sequential_components_allowed_but_overlapping_capacity_rejected(self):
        scene=self.scene()
        def uses(second):
            return [dict(plan=dict(resource_usage=[dict(artifact=a,start_s=start,end_s=end,capacity=1,inventory=0)]))
                    for a,start,end in [('a',0,1),('b',second,second+1)]]
        self.assertEqual(resource_conflicts(uses(1),scene),[])
        self.assertIn(dict(code='PHYSICAL_CAPACITY',resource='physical-one'),resource_conflicts(uses(.5),scene))

    def test_shared_stock_is_not_duplicated_for_components(self):
        scene=self.scene()
        for a in scene['artifacts']:a.update(consumable=True,inventory=1)
        uses=[dict(plan=dict(resource_usage=[dict(artifact=a,start_s=i,end_s=i+1,capacity=1,inventory=1)])) for i,a in enumerate(['a','b'])]
        self.assertIn(dict(code='PHYSICAL_INVENTORY',resource='physical-one'),resource_conflicts(uses,scene))

    def test_cooldown_occupancy_remains_shared(self):
        scene=self.scene()
        for a in scene['artifacts']:a['cooldown_s']=.5
        uses=[dict(plan=dict(resource_usage=[dict(artifact='a',start_s=0,end_s=1.5,capacity=1,inventory=0),
                                            dict(artifact='b',start_s=1,end_s=2.5,capacity=1,inventory=0)]))]
        self.assertIn(dict(code='PHYSICAL_CAPACITY',resource='physical-one'),resource_conflicts(uses,scene))

    def test_component_identity_requires_one_physical_owner(self):
        scene=self.scene();scene['artifacts'][2]['attributes']['physical_id']='other-equipment'
        with self.assertRaisesRegex(ValueError,'多个物理装备'):reuse_identities(scene,['a'])
        scene=self.scene();scene['artifacts'][0]['attributes'].pop('source_component_id')
        with self.assertRaisesRegex(ValueError,'source_component_id'):reuse_identities(scene,['a'])


class ScopedMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload=example()
        cls.result=run(cls.payload)

    def test_fresh_full_chain_and_joint_resource_comparison(self):
        r=self.result;c=r['chain_comparison']
        self.assertEqual(c['new_counts'],{'job-T14':56,'job-T32':60,'job-T36':28})
        self.assertEqual(c['new_counts'],c['old_counts'])
        self.assertTrue(c['same_chain_set'] and c['same_feasible_network_set'])
        self.assertEqual(c['new_feasible_networks'],5118)
        self.assertEqual(c['arithmetic_mismatches'],[])
        self.assertTrue(c['candidate_coverage_complete'] and c['network_coverage_complete'])
        self.assertEqual(r['verification']['physical_resources']['status'],'passed')

    def test_original_primary_semantics_and_scoring_are_preserved(self):
        r=self.result;s=r['score_comparison']
        self.assertEqual(r['status'],'optimization_compared')
        self.assertTrue(s['same_raw_metrics'] and s['same_metric_pool_members'] and s['same_frozen_bounds'] and s['same_weights'])
        self.assertEqual(s['common_chain_count'],144)
        self.assertEqual(s['max_chain_score_difference'],0)
        self.assertAlmostEqual(s['new_network_score'],.6262585267336361,places=12)
        self.assertEqual(s['new_network_score'],s['old_network_score'])
        self.assertEqual(r['new_optimization']['source_report']['input_snapshot']['config']['organization_mode'],'primary_standby')

    def test_independent_reference_exhausts_all_94080_combinations(self):
        for v in self.result['verification']['optimization'].values():
            self.assertTrue(v['reference_complete'] and v['optimality_verified'])
            self.assertEqual(v['reference_combinations'],94080)
            self.assertEqual(v['reference_feasible'],5118)

    def test_selected_components_and_static_standby_options_match(self):
        r=self.result;s=r['score_comparison']
        self.assertTrue(s['same_selected_component_chains'] and s['same_static_standby_physical_options'])
        self.assertEqual(len(s['new_primary_standby']),9)
        self.assertAlmostEqual(r['new_optimization']['network']['makespan_s'],25.5)
        self.assertAlmostEqual(r['new_optimization']['network']['cost_per_execution'],18.9)
        standby=r['new_optimization']['primary_standby']
        self.assertFalse(standby['standby_capacity_reserved'])
        self.assertFalse(standby['failover_verified'])

    def test_original_reuse_flags_preserved_in_component_scope(self):
        compiled,old,issues=compile_inputs(self.result['screening'])
        self.assertFalse(issues)
        self.assertEqual(compiled['config']['execution']['allow_adjacent_reuse'],old['config']['execution']['allow_adjacent_reuse'])
        self.assertEqual(compiled['mapping']['allow_nonadjacent_reuse'],old['mapping']['allow_nonadjacent_reuse'])
        self.assertEqual(compiled['scene']['policies']['reuse_identity_scope'],'component')
        self.assertEqual(compiled['scene']['policies']['physical_resource_mode'],'shared_equipment_v1')

    def test_full_pools_kept_when_rejection_logs_are_sampled(self):
        team=self.result['new_team'];sample=team['network_rejection_retention']
        self.assertEqual(len(team['candidates']),144)
        self.assertEqual(len(team['feasible_networks']),5118)
        self.assertEqual(sample['total'],88962)
        self.assertEqual(sample['retained'],100)
        self.assertTrue(team['network_search_complete'])

    def test_unknown_states_block_full_chains_and_scores(self):
        payload=deepcopy(self.payload)
        for state in payload['screening_request']['physical_states']:
            state.update(available=None,origin='unassigned',source_refs=[],basis='')
        r=run(payload)
        self.assertEqual(r['status'],'blocked')
        self.assertIsNone(r['new_team']);self.assertIsNone(r['new_optimization'])
        self.assertTrue(r['blockers'])
        self.assertEqual(verify(r)['scope'],'blocked_input_only')

    def test_rehashed_evidence_projection_tamper_is_rejected(self):
        r=deepcopy(self.result)
        r['new_team']['input_snapshot']['scene']['artifacts'][0]['attributes']['physical_proven_capabilities'].append('urn:invented')
        r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError,'没有绑定实际组件证据'):verify(r)

    def test_chain_only_mode_cannot_claim_scores(self):
        r=deepcopy(self.result);r['input_snapshot']['mode']='chains'
        r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError,'仅成链模式'):verify(r)


if __name__=='__main__':unittest.main()

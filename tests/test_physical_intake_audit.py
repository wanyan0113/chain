from copy import deepcopy
import unittest

from fdna.structure import digest
from task_flow.physical_intake_audit import example, run, verify


class PhysicalIntakeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = example()
        cls.result = run(cls.payload)

    def test_fifteen_identity_counts_and_no_fabricated_migration(self):
        r = self.result
        self.assertEqual((r['summary']['role_entries'], r['summary']['physical_equipment']), (22, 15))
        self.assertEqual(r['summary']['unresolved_identity'], 0)
        self.assertEqual(r['role_to_physical']['D101'], r['role_to_physical']['A68'])
        self.assertFalse(r['executable'])
        self.assertIsNone(r['migrated_input'])
        self.assertEqual(r['comparison_status'], 'not_run')

    def test_differing_roles_not_merged_by_max_or_union(self):
        r = self.result
        d = next(x for x in r['attribute_differences'] if x['physical_id'] == 'physical-201' and x['field'] == 'is_controller')
        self.assertEqual({x['role_entry']: x['value'] for x in d['observations']}, {'A68': False, 'D101': True})
        device = next(x for x in r['equipment'] if x['physical_id'] == 'physical-201')
        self.assertNotIn('is_controller', device['matching_attributes_unapproved'])
        self.assertNotIn('target_types', device['matching_attributes_unapproved'])
        source = next(a for a in self.payload['scene']['artifacts'] if a['id'] == 'D101')
        self.assertEqual(device['matching_attributes_unapproved']['pos_x'], source['attributes']['pos_x'])

    def test_source_snapshot_is_not_modified(self):
        p = deepcopy(self.payload)
        before = digest(p)
        r = run(p)
        self.assertEqual(digest(p), before)
        self.assertEqual(r['input_snapshot'], p)
        self.assertEqual(r['input_sha256'], before)
        self.assertEqual(r['preserved_scene_sections']['resource_groups'], p['scene']['resource_groups'])

    def test_role_gated_ontology_and_primary_standby_are_visible(self):
        r = self.result
        self.assertEqual(r['summary']['role_gated_capability_axioms'], 5)
        self.assertIn('urn:declared-work:demo-v1:Dispatch', {x['capability_uri'] for x in r['role_gated_axioms']})
        policy = next(x for x in r['review_topics'] if x['code'] == 'PLANNER_POLICY_REVIEW')
        self.assertEqual(policy['organization_mode'], 'primary_standby')
        self.assertFalse(policy['article_table10'])

    def test_role_communication_is_not_expanded_to_all_roles(self):
        r = self.result
        self.assertEqual(sum(len(x['role_links']) for x in r['links']), len(self.payload['scene']['links']))
        self.assertTrue(any(x['values_differ'] for x in r['links']))
        link = next(x for x in r['links'] if x['physical_from'] == x['physical_to'] == 'physical-201')
        self.assertEqual(link['resolution'], 'pending_relation_and_latency_review')

    def test_activity_metrics_keep_original_alias_and_values(self):
        original = self.payload['config']['execution']['member_metrics']
        self.assertEqual([x['role_metric'] for x in self.result['activity_metrics']], original)
        self.assertEqual(next(x for x in self.result['activity_metrics'] if x['role_metric']['artifact'] == 'D101')['physical_id'], 'physical-201')

    def test_missing_identity_never_guessed_from_name(self):
        p = deepcopy(self.payload)
        row = next(a for a in p['scene']['artifacts'] if a['id'] == 'D101')
        row['attributes'].pop('physical_id')
        r = run(p)
        self.assertNotIn('D101', r['role_to_physical'])
        self.assertIn('D101', r['unresolved_role_entries'])
        self.assertTrue(r['unresolved_links'])
        self.assertEqual(r['summary']['physical_equipment'], 15)

    def test_missing_attribute_is_not_filled_from_another_alias(self):
        p = deepcopy(self.payload)
        next(a for a in p['scene']['artifacts'] if a['id'] == 'D101')['attributes'].pop('pos_x')
        r = run(p)
        difference = next(x for x in r['attribute_differences'] if x['physical_id'] == 'physical-201' and x['field'] == 'pos_x')
        self.assertEqual([x['present'] for x in difference['observations']], [True, False])
        self.assertNotIn('pos_x', next(x for x in r['equipment'] if x['physical_id'] == 'physical-201')['matching_attributes_unapproved'])

    def test_resource_disagreement_kept_separately(self):
        p = deepcopy(self.payload)
        next(a for a in p['scene']['artifacts'] if a['id'] == 'D101')['capacity'] = 2
        r = run(p)
        d = next(x for x in r['resource_differences'] if x['physical_id'] == 'physical-201' and x['field'] == 'capacity')
        self.assertEqual({x['value'] for x in d['observations']}, {1, 2})

    def test_replay_catches_rehashed_tampering(self):
        r = deepcopy(self.result)
        r['summary']['physical_equipment'] = 22
        r['result_sha256'] = digest({k: v for k, v in r.items() if k != 'result_sha256'})
        with self.assertRaises(ValueError):
            verify(r)
        self.assertEqual(verify(self.result)['method'], 'static_intake_replay')
        self.assertFalse(verify(self.result)['semantic_approval'])


if __name__ == '__main__':
    unittest.main()

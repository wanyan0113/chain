from copy import deepcopy
import unittest

from fdna.structure import digest
from task_flow.physical_scoping import example, run, verify, component_view, reconstruct_legacy, validate_document


class PhysicalScopingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = example()
        cls.result = run(cls.payload)

    def test_fifteen_unique_equipment_and_all_components(self):
        r = self.result
        self.assertEqual((r['summary']['equipment'], r['summary']['components']), (15, 22))
        self.assertEqual(r['summary']['links_preserved'], 342)
        self.assertFalse(r['executable'])
        self.assertEqual(r['comparison']['candidate_comparison'], 'not_run')
        self.assertEqual(verify(r)['status'], 'passed')

    def test_d101_and_a68_keep_different_capability_attributes(self):
        doc = self.result['scoped_input']
        d, a = component_view(doc, 'D101'), component_view(doc, 'A68')
        self.assertEqual(d['physical_id'], a['physical_id'])
        self.assertTrue(d['attributes']['is_controller'])
        self.assertFalse(a['attributes']['is_controller'])
        self.assertEqual(d['attributes']['processing_limit']['value'], 70)
        self.assertEqual(a['attributes']['processing_limit']['value'], 0)
        self.assertEqual(a['attributes']['target_types'], ['air'])
        self.assertEqual(d['attributes']['target_types'], ['air', 'surface'])
        self.assertNotEqual(d['attributes']['level_decide'], a['attributes']['level_decide'])

    def test_disabled_role_does_not_set_equipment_or_other_role_unavailable(self):
        doc = self.result['scoped_input']
        c, d, r = [component_view(doc, name) for name in ('C33', 'D33', 'R33')]
        self.assertEqual(c['availability_status'], 'disabled_component')
        self.assertFalse(c['component_enabled'])
        self.assertTrue(d['component_enabled'])
        self.assertTrue(r['component_enabled'])
        self.assertIsNone(c['physical_available'])
        self.assertEqual(d['availability_status'], 'unknown_physical_state')
        self.assertTrue(all(e['physical_available'] is None for e in doc['equipment']))

    def test_complete_input_roundtrip_includes_context_and_primary_standby(self):
        restored = reconstruct_legacy(self.result['scoped_input'])
        self.assertEqual(restored, self.payload['source'])
        self.assertEqual(restored['config']['organization_mode'], 'primary_standby')
        for key in ('contexts', 'resource_groups', 'dependencies'):
            self.assertEqual(restored['scene'][key], self.payload['source']['scene'][key])

    def test_original_input_is_not_mutated(self):
        payload = deepcopy(self.payload)
        before = digest(payload)
        run(payload)
        self.assertEqual(digest(payload), before)

    def test_public_coordinate_conflict_blocks_without_selecting_a_value(self):
        p = deepcopy(self.payload)
        next(x for x in p['source']['scene']['artifacts'] if x['id'] == 'D101')['attributes']['pos_x']['value'] += 1
        with self.assertRaisesRegex(ValueError, '公共属性不一致'):
            run(p)

    def test_missing_public_value_is_not_copied_from_another_role(self):
        p = deepcopy(self.payload)
        next(x for x in p['source']['scene']['artifacts'] if x['id'] == 'D101')['attributes'].pop('pos_x')
        with self.assertRaisesRegex(ValueError, '公共属性缺失不一致'):
            run(p)

    def test_unregistered_attribute_and_overlap_rejected(self):
        p = deepcopy(self.payload)
        p['source']['scene']['artifacts'][0]['attributes']['new_sensor_quality'] = dict(value=.8, unit='1')
        with self.assertRaisesRegex(ValueError, '作用域必须恰好覆盖'):
            run(p)
        p = deepcopy(self.payload)
        p['policy']['public_fields'].append('target_types')
        with self.assertRaisesRegex(ValueError, '多个作用域'):
            run(p)

    def test_missing_identity_and_resource_conflict_blocked(self):
        p = deepcopy(self.payload)
        p['source']['scene']['artifacts'][0]['attributes'].pop('physical_id')
        with self.assertRaisesRegex(ValueError, '未声明物理身份'):
            run(p)
        p = deepcopy(self.payload)
        next(x for x in p['source']['scene']['artifacts'] if x['id'] == 'D101')['capacity'] = 2
        with self.assertRaisesRegex(ValueError, '物理资源取值不一致'):
            run(p)

    def test_links_metrics_and_sources_are_preserved_without_expansion(self):
        doc, source = self.result['scoped_input'], self.payload['source']
        self.assertEqual(doc['component_links'], source['scene']['links'])
        self.assertEqual(doc['activity_metrics'], source['config']['execution']['member_metrics'])
        original = next(x for x in source['scene']['artifacts'] if x['id'] == 'A68')
        component = next(c for e in doc['equipment'] for c in e['components'] if c['id'] == 'A68')
        self.assertEqual(component['legacy_metadata']['source_refs'], original['source_refs'])
        self.assertEqual(component['capability_evidence_status'], 'not_reinferred')

    def test_rehashed_role_value_tampering_is_detected(self):
        r = deepcopy(self.result)
        component = next(c for e in r['scoped_input']['equipment'] for c in e['components'] if c['id'] == 'A68')
        component['attributes']['is_controller'] = True
        r['result_sha256'] = digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError, '重建输入与原输入不一致'):
            verify(r)

    def test_pending_health_and_capability_are_not_silently_approved(self):
        doc = deepcopy(self.result['scoped_input'])
        doc['equipment'][0]['physical_available'] = True
        with self.assertRaisesRegex(ValueError, '必须待登记'):
            validate_document(doc)
        doc = deepcopy(self.result['scoped_input'])
        doc['equipment'][0]['components'][0]['capability_evidence_status'] = 'approved'
        with self.assertRaisesRegex(ValueError, '不是新能力证据'):
            validate_document(doc)
        doc = deepcopy(self.result['scoped_input'])
        doc['equipment'][0]['components'][0]['proven_capabilities'] = ['urn:invented']
        with self.assertRaisesRegex(ValueError, '未知组件字段'):
            validate_document(doc)


if __name__ == '__main__':
    unittest.main()

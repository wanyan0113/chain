from copy import deepcopy
import unittest
from unittest.mock import patch

from rdflib import RDF, URIRef
from rdflib.compare import to_isomorphic
from design.vocabulary import ARTIFACT_TYPES, KW
from fdna.structure import digest
from task_flow.physical_scoped_owl import example, run, verify, build_graph, infer, capabilities, P


class ScopedOWLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = example()
        cls.result = run(cls.payload)

    def test_actual_engine_and_original_five_capability_comparison(self):
        r = self.result
        self.assertEqual(r['owl_reasoning']['engine'], 'HermiT')
        self.assertEqual(r['legacy_owl_reasoning']['engine'], 'HermiT')
        self.assertTrue(r['owl_reasoning']['ontology_consistent'])
        self.assertEqual(r['summary']['component_capability_pairs'], 26)
        self.assertEqual(r['summary']['components'], 22)
        self.assertTrue(r['comparison']['same_component_capabilities'])
        self.assertTrue(r['comparison']['same_task_requirements'])
        self.assertFalse(r['executable'])
        self.assertEqual(r['comparison']['candidate_comparison'], 'not_run')

    def test_physical_201_support_has_specific_component_witnesses(self):
        e = next(r for r in self.result['equipment'] if r['physical_id'] == 'physical-201')
        self.assertEqual(e['supporting_components'], {
            'urn:declared-work:demo-v1:Dispatch': ['D101'],
            'urn:declared-work:demo-v1:AirAct': ['A68']})
        self.assertIsNone(e['physical_available'])

    def test_graph_contains_no_role_type_or_direct_capability_assertions(self):
        graph, subjects, _, _ = build_graph(self.result['scoped_report']['scoped_input'])
        self.assertEqual(sum(s['kind'] == 'physical' for s in subjects.values()), 15)
        for subject, info in subjects.items():
            if info['kind'] not in ('artifact', 'physical'):
                continue
            node = URIRef(subject)
            self.assertFalse(any((node, RDF.type, r) in graph for r in ARTIFACT_TYPES.values()))
            self.assertFalse(list(graph.objects(node, KW.hasCapability)))
            self.assertFalse(list(graph.objects(node, P.componentProvides)))

    def test_changing_legacy_role_labels_has_no_effect_on_new_graph(self):
        scoped = deepcopy(self.result['scoped_report']['scoped_input'])
        first, _, _, _ = build_graph(scoped)
        for e in scoped['equipment']:
            for c in e['components']:
                c['legacy_metadata']['role'] = 'different_trace_label'
        second, _, _, _ = build_graph(scoped)
        self.assertEqual(to_isomorphic(first).graph_digest(), to_isomorphic(second).graph_digest())

    def test_independent_attribute_oracle_for_all_22_components(self):
        # Directly check the five declared sufficient conditions, independently
        # of RDF expression parsing, HermiT and the legacy role classification.
        source = self.payload['scope_request']['source']['scene']['artifacts']
        actual = {r['component_id']: r['proven_capabilities'] for r in self.result['components']}
        for row in source:
            a, expected = row['attributes'], []
            if a['supports_air'] and a['sensor_range']['value'] > 0: expected.append('AirObserve')
            if a['supports_surface'] and a['sensor_range']['value'] > 0: expected.append('SurfaceObserve')
            if a['supports_air'] and a['max_range']['value'] > 0: expected.append('AirAct')
            if a['supports_surface'] and a['max_range']['value'] > 0: expected.append('SurfaceAct')
            if a['is_controller'] and a['processing_limit']['value'] > 0: expected.append('Dispatch')
            self.assertEqual(actual[row['id']], sorted('urn:declared-work:demo-v1:' + name for name in expected))

    def test_positive_new_capability_depends_on_attributes_not_old_role(self):
        payload = deepcopy(self.payload)
        r33 = next(r for r in payload['scope_request']['source']['scene']['artifacts'] if r['id'] == 'R33')
        self.assertEqual(r33['role'], 'insight')
        r33['attributes']['is_controller'] = True
        r33['attributes']['processing_limit']['value'] = 40
        r = run(payload)
        new = next(c for c in r['components'] if c['component_id'] == 'R33')
        self.assertIn('urn:declared-work:demo-v1:Dispatch', new['added'])
        self.assertFalse(r['comparison']['same_component_capabilities'])

    def test_missing_required_attribute_does_not_fall_back_to_role(self):
        scoped = deepcopy(self.result['scoped_report']['scoped_input'])
        component = next(c for e in scoped['equipment'] for c in e['components'] if c['id'] == 'D101')
        component['attributes'].pop('is_controller')
        owl, _ = infer(scoped)
        self.assertNotIn('urn:declared-work:demo-v1:Dispatch', capabilities(owl, 'artifact', 'D101'))
        unknown = [r for r in owl['data_projection'] if r['owner'] == 'D101' and r['field'] == 'is_controller']
        self.assertEqual(unknown[0]['status'], 'unknown')

    def test_disabled_component_can_have_ability_without_becoming_eligible(self):
        payload = deepcopy(self.payload)
        c33 = next(r for r in payload['scope_request']['source']['scene']['artifacts'] if r['id'] == 'C33')
        c33['attributes']['supports_air'] = True
        c33['attributes']['sensor_range']['value'] = 10
        r = run(payload)
        c = next(r for r in r['components'] if r['component_id'] == 'C33')
        self.assertIn('urn:declared-work:demo-v1:AirObserve', c['proven_capabilities'])
        self.assertEqual(c['eligibility_status'], 'disabled_component')
        self.assertFalse(c['component_enabled'])

    def test_reasoner_failure_does_not_use_python_rule_fallback(self):
        with patch('task_flow.physical_scoped_owl.infer_owl', return_value=dict(status='not_run', reason='test engine unavailable')):
            with self.assertRaisesRegex(ValueError, '不回退'):
                infer(self.result['scoped_report']['scoped_input'])

    def test_rehashed_capability_tampering_is_detected_by_actual_replay(self):
        r = deepcopy(self.result)
        r['components'][0]['proven_capabilities'] = ['urn:invented']
        r['result_sha256'] = digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError, '实际OWL重放'):
            verify(r)


if __name__ == '__main__':
    unittest.main()

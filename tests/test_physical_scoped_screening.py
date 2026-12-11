from copy import deepcopy
import unittest

from fdna.structure import digest
from task_flow.physical_scoped_screening import example, run, verify, _project, validate_states


class ScopedScreeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = example()
        cls.result = run(cls.payload)

    def test_actual_screening_counts_and_domains(self):
        r = self.result
        self.assertEqual(r['summary']['role_views'], 19)
        self.assertEqual(r['summary']['stages'], 9)
        self.assertEqual(r['summary']['readiness_counts'], {'pass': 39, 'fail': 18})
        self.assertEqual(r['summary']['domain_differences'], 0)
        self.assertTrue(r['comparison']['business_domains_match'])
        self.assertEqual(r['comparison']['primary_standby_comparison'], 'not_run')
        self.assertFalse(r['executable'])

    def test_nontrivial_high_target_filters_and_context_are_preserved(self):
        rows = self.result['projection']['domain_comparison']
        high_act = next(r for r in rows if r['task'] == 'job-T36' and r['activity'] == 'act')
        self.assertEqual(high_act['new_component_domain'], ['A134', 'A23', 'A99'])
        air_observe = next(r for r in rows if r['task'] == 'job-T14' and r['activity'] == 'observe')
        self.assertEqual(air_observe['new_component_domain'], ['R178', 'R33', 'R87', 'R95'])
        self.assertNotIn('R111', air_observe['new_component_domain'])
        stage = next(s for s in self.result['projection']['stages'] if s['task'] == 'job-T36' and s['activity'] == 'act')
        a68 = next(r for r in stage['rows'] if r['component_id'] == 'A68')
        self.assertEqual(a68['business_status'], 'fail')
        self.assertTrue(a68['business_evidence']['rules'])

    def test_unknown_physical_state_never_defaults_to_healthy(self):
        states = deepcopy(self.payload['physical_states'])
        for s in states:
            s.update(available=None, origin='unassigned', source_refs=[], basis='')
        p = _project(self.result['owl_evidence'], states, 10000)
        rows = [r for s in p['stages'] for r in s['rows']]
        self.assertEqual(sum(r['readiness_status'] == 'unknown' for r in rows), 39)
        self.assertFalse(p['transitions'])
        self.assertTrue(all(not s['ready_candidates'] for s in p['stages']))

    def test_whole_equipment_outage_blocks_both_components(self):
        states = deepcopy(self.payload['physical_states'])
        next(s for s in states if s['physical_id'] == 'physical-201')['available'] = False
        p = _project(self.result['owl_evidence'], states, 10000)
        rows = [r for s in p['stages'] for r in s['rows'] if r['physical_id'] == 'physical-201']
        self.assertEqual({r['component_id'] for r in rows}, {'D101', 'A68'})
        self.assertTrue(all(r['readiness_status'] == 'fail' for r in rows))
        self.assertTrue(any(r['readiness_status'] == 'pass' for s in p['stages'] for r in s['rows'] if r['component_id'] == 'D132'))

    def test_physical_states_require_identity_and_sources(self):
        equipment = {s['physical_id'] for s in self.payload['physical_states']}
        states = deepcopy(self.payload['physical_states'])
        states[0]['source_refs'] = []
        with self.assertRaisesRegex(ValueError, '明确来源'):
            validate_states(states, equipment)
        with self.assertRaisesRegex(ValueError, '恰好覆盖'):
            validate_states(self.payload['physical_states'][:-1], equipment)

    def test_metrics_and_permissions_keep_original_component_scope(self):
        p = self.result['projection']
        self.assertEqual(len(p['adapted_member_metrics']), 19)
        self.assertEqual(len(p['link_trace']), 342)
        self.assertFalse(p['unassigned_links'])
        for m in p['adapted_member_metrics']:
            owner = p['candidate_identity'][m['artifact']]
            original = next(r for r in self.payload['owl_request']['scope_request']['source']['config']['execution']['member_metrics']
                            if r['artifact'] == owner['component_id'] and r['activity'] == m['activity'])
            self.assertEqual({k:v for k,v in m.items() if k!='artifact'}, {k:v for k,v in original.items() if k!='artifact'})
        self.assertEqual(p['direct_latency_basis']['direct_latency_s'], 0)
        self.assertEqual(self.result['summary']['transition_status_counts'], {'pass': 84, 'fail': 24})

    def test_same_equipment_does_not_override_denied_control(self):
        payload = deepcopy(self.payload)
        scene = payload['owl_request']['scope_request']['source']['scene']
        next(l for l in scene['links'] if l['from'] == 'D101' and l['to'] == 'A68')['controls'] = False
        r = run(payload)
        transitions = [t for t in r['projection']['transitions'] if t['component_from'] == 'D101' and t['component_to'] == 'A68']
        self.assertTrue(transitions)
        self.assertTrue(all(t['status'] == 'fail' for t in transitions))
        self.assertTrue(any(e['reason'] == 'NO_CONTROL' for t in transitions for e in t['evidence']))

    def test_missing_activity_metric_blocks_without_copying_another(self):
        payload = deepcopy(self.payload)
        execution = payload['owl_request']['scope_request']['source']['config']['execution']
        execution['member_metrics'] = [m for m in execution['member_metrics'] if m['artifact'] != 'D101']
        r = run(payload)
        rows = [row for s in r['projection']['stages'] for row in s['rows'] if row['component_id'] == 'D101']
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row['business_status'] == 'pass' and row['readiness_status'] == 'unknown' and row['metric_issue'] for row in rows))

    def test_relation_budget_is_reported_incomplete(self):
        p = _project(self.result['owl_evidence'], self.payload['physical_states'], 1)
        self.assertEqual(p['transition_checks'], 1)
        self.assertFalse(p['transition_checks_complete'])

    def test_original_snapshot_and_constraints_are_not_modified(self):
        before = digest(self.result['owl_evidence'])
        p = _project(self.result['owl_evidence'], self.payload['physical_states'], 10000)
        self.assertEqual(digest(self.result['owl_evidence']), before)
        self.assertEqual(p['preserved_constraints']['resource_groups'], self.payload['owl_request']['scope_request']['source']['scene']['resource_groups'])

    def test_new_role_gets_no_guessed_metrics_or_inherited_permissions(self):
        payload = deepcopy(self.payload)
        scene = payload['owl_request']['scope_request']['source']['scene']
        r33 = next(r for r in scene['artifacts'] if r['id'] == 'R33')
        r33['attributes']['is_controller'] = True
        r33['attributes']['processing_limit']['value'] = 100
        r = run(payload)
        p = r['projection']
        added = [row for stage in p['stages'] if stage['activity'] == 'decide' for row in stage['rows'] if row['component_id'] == 'R33']
        self.assertTrue(added)
        self.assertTrue(all(row['metric_issue'] and row['readiness_status'] == 'unknown' for row in added))
        cid = added[0]['candidate_id']
        self.assertFalse(any(cid in (link['candidate_from'], link['candidate_to']) for link in p['link_trace']))

    def test_rehashed_status_tampering_is_detected(self):
        r = deepcopy(self.result)
        r['summary']['domain_differences'] = 1
        r['result_sha256'] = digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError, '筛选器重放'):
            verify(r)


if __name__ == '__main__':
    unittest.main()

"""Observers preserve capacity outputs, exception paths and natural identities."""
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workflow_tools.diagnose_capacity_preparation import Observer, instrument
from task_flow import capacity_execution as capacity
from tests.test_capacity_execution import fixture_scene, message_chain


class CapacityDiagnosticsTests(unittest.TestCase):
    def test_separate_batches_unchanged_ledgers_and_real_scan_counts(self):
        scene = fixture_scene()
        chain = message_chain(scene, 'renamed-mission', 'D26', 'A173', ['C17'], 0, 1)
        expected = capacity.reference_attachment(chain['task'], [], chain['execution'], scene)
        original = deepcopy(scene)
        original_prepare = capacity.prepare
        obs = Observer()
        with ExitStack() as stack:
            obs.install(stack)
            with obs.context(side='generation', flow='other-flow'):
                producer = capacity.prepare_capacity_batch(scene)
                actual = producer.attach(chain['task'], [], chain['execution'])
            with obs.context(side='reference', flow='other-flow'):
                reference = capacity.prepare_capacity_batch(scene)
                checked = reference.reference_attachment(chain['task'], [], chain['execution'])
        self.assertEqual(actual, expected)
        self.assertEqual(checked, expected)
        self.assertEqual(scene, original)
        self.assertIsNot(producer, reference)
        self.assertEqual(obs.batches[0]['snapshot_sha256'], obs.batches[1]['snapshot_sha256'])
        count = lambda side, key: sum(e['counters'].get(key, 0) for e in obs.events if e['side'] == side)
        self.assertEqual(count('generation', 'resource_full_rows'), len(scene['policies']['multi_role_capacity']['resources']))
        self.assertEqual(count('reference', 'rule_full_rows'), len(scene['policies']['multi_role_capacity']['rules']))
        self.assertGreater(count('generation', 'applicability.tested'), count('generation', 'applicability.matched'))
        self.assertTrue(any(e.get('blocks', {}).get('fixed_rule_checks') for e in obs.events))
        self.assertTrue(all(e['status'] == 'returned' for e in obs.events))
        self.assertIs(capacity.prepare, original_prepare)

    def test_natural_candidate_identity_mapping_without_reordering(self):
        from tests.test_primary_standby import primary_source
        expected, _ = primary_source('diagnostic-renamed-')
        obs = Observer()
        with ExitStack() as stack, obs.context(side='generation'):
            obs.install(stack)
            from task_flow import team_feasibility
            stack.enter_context(patch('tests.test_primary_standby.generate_chains', team_feasibility.generate_chains))
            actual, _ = primary_source('diagnostic-renamed-')
        self.assertEqual(actual, expected)
        self.assertEqual([a['candidate_id'] for a in obs.attempts], list(actual['candidates']))
        self.assertTrue(all(a['status'] == 'returned' for a in obs.attempts))

    def test_exception_and_partial_visits_not_hidden(self):
        scene = fixture_scene()
        chain = message_chain(scene, 'bad-case', 'D26', 'A173', [], 0, 1)
        scene['policies']['multi_role_capacity']['resources'][0].pop('uid')
        obs = Observer()
        fn = instrument(capacity._subset, 'subset', obs)
        with obs.span('probe'):
            with self.assertRaises(KeyError) as observed:
                fn(scene, chain['execution']['capacity_ledger']['works'])
        with self.assertRaises(KeyError) as original:
            capacity._subset(scene, chain['execution']['capacity_ledger']['works'])
        self.assertEqual(str(observed.exception), str(original.exception))
        self.assertEqual(sum(e['counters'].get('resource_full_rows', 0) for e in obs.events), 1)
        self.assertTrue(any(e['status'] == 'raised' for e in obs.events))

    def test_iterator_observation_does_not_consume_twice(self):
        scene = fixture_scene()
        chain = message_chain(scene, 'iterator-case', 'D26', 'A173', [], 0, 1)
        works = chain['execution']['capacity_ledger']['works']
        expected = capacity._subset(scene, works)
        visited = []
        def resources():
            for row in scene['policies']['multi_role_capacity']['resources']:
                visited.append(row['resource_id'])
                yield row
        changed = deepcopy(scene)
        changed['policies']['multi_role_capacity']['resources'] = resources()
        obs = Observer()
        with obs.span('probe'):
            actual = instrument(capacity._subset, 'subset', obs)(changed, iter(works))
        self.assertEqual(actual, expected)
        self.assertEqual(visited, [r['resource_id'] for r in scene['policies']['multi_role_capacity']['resources']])

    def test_failed_process_is_retained_with_exit_and_timestamps(self):
        from workflow_tools.diagnose_capacity_preparation import main
        with tempfile.TemporaryDirectory() as directory:
            inputs = Path(directory) / 'inputs'
            inputs.mkdir()
            output = Path(directory) / 'new-output'
            argv = ['diagnose', '--inputs', str(inputs), '--output', str(output), '--baseline-repetitions', '1']
            with patch('sys.argv', argv), patch('workflow_tools.diagnose_capacity_preparation.bindings', return_value={}), \
                    patch('workflow_tools.diagnose_capacity_preparation.subprocess.call', return_value=7):
                with self.assertRaises(RuntimeError):
                    main()
            attempts = json.loads((output / 'attempts.json').read_text())
            self.assertEqual(len(attempts), 1)
            self.assertEqual(attempts[0]['exit_code'], 7)
            self.assertEqual(attempts[0]['state'], 'failed')
            self.assertIn('started_utc', attempts[0])
            self.assertIn('finished_utc', attempts[0])
            self.assertFalse((output / 'summary.json').exists())

    def test_changed_snapshot_is_classified_as_input_mismatch(self):
        scene = fixture_scene()
        obs = Observer()
        with ExitStack() as stack:
            obs.install(stack)
            with obs.context(side='generation', flow='same-flow'):
                capacity.prepare_capacity_batch(scene)
            scene['policies']['multi_role_capacity']['resources'][0]['limit'] += 1
            with obs.context(side='reference', flow='same-flow'):
                capacity.prepare_capacity_batch(scene)
        with self.assertRaisesRegex(ValueError, 'input/snapshot identity mismatch'):
            obs.check_correspondence([])

    def test_candidate_correspondence_requires_matching_ids(self):
        obs = Observer()
        obs.attempts = [dict(side='generation', candidate_id='one'), dict(side='reference', candidate_id='other')]
        with self.assertRaisesRegex(ValueError, 'candidate correspondence incomplete'):
            obs.check_correspondence(['one'])

    def test_empty_work_historical_validation_difference_is_preserved(self):
        from tests.test_capacity_ledger import resource
        from task_flow import capacity_ledger, capacity_reference
        r, rule = resource('slots', ['D'], 1)
        rule['group_by'] = 'invalid-group'
        self.assertEqual(capacity_reference.reconstruct([r], [], [rule]), [])
        with self.assertRaises(ValueError) as original:
            capacity_ledger.derive_demands([r], [], [rule])
        obs = Observer()
        with ExitStack() as stack:
            obs.install(stack)
            self.assertEqual(capacity_reference.reconstruct([r], [], [rule]), [])
            with self.assertRaises(ValueError) as observed:
                capacity_ledger.derive_demands([r], [], [rule])
        self.assertEqual(str(original.exception), str(observed.exception))

    def test_all_aggregation_modes_match_unobserved_path(self):
        from tests.test_capacity_ledger import resource, work
        from task_flow import capacity_ledger, capacity_reference
        for aggregation in ('count_distinct_work', 'sum_work_slot_demands', 'sum_demands', 'max_per_demand_group_then_sum'):
            r, rule = resource('renamed-slots', ['D', 'C'], 2, aggregation)
            if aggregation == 'sum_demands':
                rule['group_by'] = 'participant'
            works = [work('different-scope', ('D', 'C'))]
            expected = capacity_ledger.derive_demands([r], works, [rule])
            result = capacity_ledger.evaluate([r], works, expected)
            obs = Observer()
            with ExitStack() as stack:
                obs.install(stack)
                actual = capacity_ledger.derive_demands([r], works, [rule])
                reference = capacity_reference.reconstruct([r], works, [rule])
                self.assertEqual(capacity_ledger.evaluate([r], works, actual), result)
                self.assertEqual(capacity_reference.reference_evaluate([r], works, reference), result)
            self.assertEqual(actual, expected)
            self.assertEqual(reference, expected)


if __name__ == '__main__':
    unittest.main()

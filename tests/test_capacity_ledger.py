"""Artificial, hand-calculable model cases; no OWL/mock or real run claims."""
from copy import deepcopy
import json
import unittest

from task_flow.capacity_ledger import derive_demands, evaluate
from task_flow.capacity_reference import verify, reference_evaluate


def work(name, roles=('D',), start=0, end=2000):
    return dict(scope_id=name, task_id=name, action_id='message', work_id=name,
                work_type='relayed_message', start_ms=start, end_ms=end, source='fixture/'+name,
                participants=[dict(participant_id=f'{name}-{i}', uid='17', role=role,
                                   function='relay' if role == 'C' else 'send',
                                   start_ms=start, end_ms=end, source=f'fixture/{name}/{i}',
                                   consumption_ref=f'channel-{i}') for i, role in enumerate(roles)])


def resource(name, roles, limit, aggregation='count_distinct_work', group_by='work', amount=1):
    r = dict(resource_id=name, uid='17', kind='work_slots' if name == 'slots' else 'role',
             unit='slot', limit=limit, aggregation=aggregation, policy_version='fixture-v1')
    rule = dict(resource_id=name, roles=list(roles), functions=['send', 'receive', 'relay', 'execute'],
                group_by=group_by, amount=amount, cooldown_ms=0)
    return r, rule


class CapacityLedgerTests(unittest.TestCase):
    def run_case(self, works, specifications):
        resources, rules = map(list, zip(*specifications))
        demands = derive_demands(resources, works, rules)
        result = evaluate(resources, works, demands)
        check = verify(resources, works, rules, deepcopy(works), demands, result)
        self.assertEqual(check['status'], 'passed', check)
        self.assertEqual(check['result'], result)
        # Serialization must not change what the independent checker accepts.
        self.assertEqual(verify(resources, works, rules, works, demands,
                                json.loads(json.dumps(result)))['status'], 'passed')
        return resources, rules, demands, result

    def test_actual_overlap_times_two_c_work_items(self):
        works = [work('T11', ('C',), 5415, 8615), work('T23', ('D', 'C'), 5835, 9035)]
        *_, result = self.run_case(works, [resource('slots', 'DC', 3), resource('C', 'C', 1)])
        rows = {r['resource_id']: r for r in result['resources']}
        self.assertEqual(rows['slots']['peak'], '2')
        self.assertEqual(rows['C']['peak'], '2')
        self.assertEqual(rows['C']['conflicts'][0]['start_ms'], 5835)
        self.assertEqual(rows['C']['conflicts'][0]['end_ms'], 8615)
        self.assertFalse(result['feasible'])

    def test_two_d_allowed_at_capacity_two(self):
        *_, result = self.run_case([work('a'), work('b')], [resource('slots', 'D', 2), resource('D', 'D', 2)])
        self.assertTrue(result['feasible'])

    def test_d_rejected_at_capacity_one(self):
        *_, result = self.run_case([work('a'), work('b')], [resource('D', 'D', 1)])
        self.assertFalse(result['feasible'])

    def test_same_work_multiple_roles_one_slot_both_roles(self):
        *_, result = self.run_case([work('a', ('D', 'C'))],
                                  [resource('slots', 'DC', 1), resource('D', 'D', 1), resource('C', 'C', 1)])
        self.assertEqual([r['peak'] for r in result['resources']], ['1', '1', '1'])
        self.assertTrue(result['feasible'])

    def test_shared_r_c(self):
        *_, result = self.run_case([work('a', ('R',)), work('b', ('C',))], [resource('non-D', 'RAC', 1)])
        self.assertFalse(result['feasible'])

    def test_boundary_event_order_and_permutations(self):
        works = [work('a', start=0, end=1000), work('b', start=0, end=1000),
                 work('c', start=1000, end=2000), work('d', start=1000, end=2000)]
        _, _, _, result = self.run_case(works, [resource('D', 'D', 2)])
        _, _, _, reverse = self.run_case(list(reversed(works)), [resource('D', 'D', 2)])
        self.assertEqual(result, reverse)
        self.assertEqual(result['resources'][0]['peak'], '2')

    def test_zero_duration_no_cooldown_invented(self):
        r, rule = resource('D', 'D', 0); rule['cooldown_ms'] = 1000
        *_, result = self.run_case([work('zero', start=10, end=10)], [(r, rule)])
        self.assertTrue(result['feasible'])
        self.assertEqual(result['resources'][0]['peak'], '0')

    def test_cooldown_capacity_reuse(self):
        r, rule = resource('D', 'D', 1); rule['cooldown_ms'] = 500
        *_, result = self.run_case([work('a', start=0, end=1000), work('b', start=1000, end=2000)], [(r, rule)])
        self.assertEqual(result['resources'][0]['conflicts'][0]['end_ms'], 1500)

    def test_variable_slot_amounts(self):
        r, rule = resource('slots', 'D', 2, 'sum_work_slot_demands')
        rule['segments'] = {'a': [dict(start_ms=0, end_ms=1000, amount=2),
                                  dict(start_ms=1000, end_ms=2000, amount=1)]}
        *_, result = self.run_case([work('a'), work('b')], [(r, rule)])
        self.assertEqual(result['resources'][0]['peak'], '3')
        self.assertEqual(result['resources'][0]['conflicts'][0]['end_ms'], 1000)

    def test_zero_amount_keeps_work_facts(self):
        r, rule = resource('slots', 'D', 0, 'sum_work_slot_demands', amount=0)
        *_, result = self.run_case([work('a')], [(r, rule)])
        self.assertTrue(result['feasible'])

    def test_bad_partition_rejected(self):
        r, rule = resource('slots', 'D', 2, 'sum_work_slot_demands')
        rule['segments'] = {'a': [dict(start_ms=0, end_ms=1500, amount=1),
                                  dict(start_ms=1000, end_ms=2000, amount=1)]}
        with self.assertRaises(ValueError):
            derive_demands([r], [work('a')], [rule])

    def test_count_rejects_nonunit_amount(self):
        r, rule = resource('D', 'D', 2, amount=2)
        with self.assertRaisesRegex(ValueError, 'unit'):
            derive_demands([r], [work('a')], [rule])

    def test_consumption_groups_not_merged_by_work(self):
        r, rule = resource('channels', 'DC', 1, 'max_per_demand_group_then_sum', 'consumption')
        *_, result = self.run_case([work('a', ('D', 'C'))], [(r, rule)])
        self.assertEqual(result['resources'][0]['peak'], '2')

    def test_same_consumption_descriptions_deduplicated(self):
        w = work('a', ('D', 'C'))
        for p in w['participants']: p['consumption_ref'] = 'same-channel'
        *_, result = self.run_case([w], [resource('channels', 'DC', 1, 'max_per_demand_group_then_sum', 'consumption')])
        self.assertEqual(result['resources'][0]['peak'], '1')

    def test_omission_and_wrong_group_rejected(self):
        works = [work('a', ('D', 'C'))]
        resources, rules, demands, _ = self.run_case(works, [resource('C', 'C', 1)])
        self.assertEqual(verify(resources, works, rules, works, [])['status'], 'failed')
        bad_work = deepcopy(works); bad_work[0]['participants'].pop()
        self.assertEqual(verify(resources, works, rules, bad_work, demands)['status'], 'failed')
        tampered = deepcopy(demands); tampered[0]['demand_group_id'] = 'made-up'
        self.assertEqual(verify(resources, works, rules, works, tampered)['status'], 'failed')

    def test_duplicate_and_wrong_unit_rejected(self):
        resources, rules, ds, _ = self.run_case([work('a')], [resource('D', 'D', 1)])
        for altered in [ds + ds, [{**ds[0], 'unit': 'watts'}]]:
            with self.assertRaises(ValueError): evaluate(resources, [work('a')], altered)

    def test_distinct_candidate_scopes_do_not_collapse_work_ids(self):
        a, b = work('a'), work('b'); b['work_id'] = a['work_id']
        *_, result = self.run_case([a, b], [resource('D', 'D', 1)])
        self.assertEqual(result['resources'][0]['peak'], '2')

    def test_reference_does_not_call_production_calculators(self):
        from unittest.mock import patch
        resources, rules, demands, result = self.run_case([work('a')], [resource('D', 'D', 1)])
        with patch('task_flow.capacity_ledger.evaluate', side_effect=AssertionError), \
             patch('task_flow.capacity_ledger.derive_demands', side_effect=AssertionError):
            self.assertEqual(verify(resources, [work('a')], rules, [work('a')], demands, result)['status'], 'passed')


if __name__ == '__main__':
    unittest.main()

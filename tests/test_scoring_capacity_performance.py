"""Identity bytes and exact event sweeps retain their pre-optimization meaning."""
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal, localcontext
import random
import unittest
from unittest.mock import patch

from task_flow.team_evaluation import plan_key, plan_keys
from task_flow.capacity_execution import conflicts
from task_flow.capacity_ledger import quantity, exact_sum, decimal_text


def old_sweep(chains, scene):
    resources = {r['resource_id']: r for r in scene['policies']['multi_role_capacity']['resources']}
    events = defaultdict(list)
    for c in chains:
        for row in c['execution']['capacity_ledger']['resources']:
            for s in row['segments']:
                events[row['resource_id']].extend([(s['start_ms'], quantity(s['amount'])),
                                                  (s['end_ms'], -quantity(s['amount']))])
    result = []
    for rid, changes in events.items():
        r = resources[rid]
        active = Decimal(0)
        for t, delta in sorted(changes):
            active = exact_sum([active, delta])
            if active > quantity(r['limit']):
                result.append(dict(code='MULTI_ROLE_CAPACITY', resource=rid, uid=r['uid'], kind=r['kind'],
                    start_s=t / 1000, amount=decimal_text(active), limit=r['limit'], unit=r['unit']))
                break
    return result


class StageKeysTests(unittest.TestCase):
    def chain(self):
        return dict(task='renamed-mission', flow_id='different-flow',
            execution={'messages': [{'label': 'e\u0301/中文', 'x': 1.0}], 'nested': [None, True, 0.125]},
            plan={'steps': [dict(step_instance_id=f's{i}', activity='read', role='R', members=['z', 'a'],
                                capability_assignments={'a': ['C2', 'C1']}, hub='a') for i in range(5)]})

    def test_original_bytes_ids_order_and_non_dynamic_path(self):
        c = self.chain()
        for dynamic in (True, False):
            if not dynamic: c.pop('execution')
            self.assertEqual(plan_keys(c), [plan_key(c, s) for s in c['plan']['steps']])
        c['plan']['steps'] = []
        self.assertEqual(plan_keys(c), [])

    def test_no_stale_cross_call_or_cross_chain_identity(self):
        c = self.chain(); original = deepcopy(c); first = plan_keys(c)
        c['execution']['messages'][0]['x'] = 2
        second = plan_keys(c)
        self.assertNotEqual(first, second)
        c['plan']['steps'][1]['hub'] = 'z'
        self.assertNotEqual(second[1], plan_keys(c)[1])
        self.assertEqual(first, plan_keys(original))

    def test_varying_stage_counts_escaped_names_and_numeric_forms(self):
        for count in (1, 2, 5, 17):
            c = self.chain()
            c['plan']['steps'] = [deepcopy(c['plan']['steps'][0]) for _ in range(count)]
            for i, stage in enumerate(c['plan']['steps']):
                stage.update(step_instance_id=f'phase-{i}', activity='read\n"\\中文',
                    members=['e\u0301', 'path/"\\'], hub='e\u0301')
            c['execution']['values'] = [-0.0, 1.0, 1e-20, 10**60]
            self.assertEqual(plan_keys(c), [plan_key(c, s) for s in c['plan']['steps']])

    def test_rejects_original_invalid_values_and_nfc_collisions(self):
        for bad in (float('nan'), {'e\u0301': 1, '\u00e9': 2}, {1: 2}, object()):
            c = self.chain(); c['execution']['bad'] = bad
            with self.assertRaises(ValueError): plan_key(c, c['plan']['steps'][0])
            with self.assertRaises(ValueError): plan_keys(c)

    def test_full_execution_normalized_once_but_not_cached_between_calls(self):
        from task_flow.team_evaluation import canonical
        c = self.chain()
        with patch('task_flow.team_evaluation.canonical', wraps=canonical) as encode:
            plan_keys(c); plan_keys(c)
        self.assertEqual(sum(call.args[0] is c['execution'] for call in encode.call_args_list), 2)


class ExactCapacitySweepTests(unittest.TestCase):
    def compare(self, limits, segments, precision=28):
        scene = {'policies': {'multi_role_capacity': {'resources': [dict(resource_id=str(i), uid=f'owner-{i}',
            kind='work_slots', unit='slots', limit=limit) for i, limit in enumerate(limits)]}}}
        chains = [dict(execution={'capacity_ledger': {'works': [{'scope_id': str(i)}],
            'resources': [dict(resource_id=str(r), segments=rows) for r, rows in enumerate(group)]}})
            for i, group in enumerate(segments)]
        snapshot = deepcopy(chains)
        with localcontext() as context:
            context.prec = precision
            before = context.copy()
            self.assertEqual(conflicts(chains, scene), old_sweep(chains, scene))
            self.assertEqual(context.prec, before.prec)
        self.assertEqual(chains, snapshot)
        return scene, chains

    def test_changed_limits_invalid_quantities_and_duplicate_scopes(self):
        scene, chains = self.compare(['1'], [[[dict(start_ms=0, end_ms=1000, amount='1')]]])
        scene['policies']['multi_role_capacity']['resources'][0]['limit'] = '0'
        self.assertEqual(conflicts(chains, scene), old_sweep(chains, scene))
        self.assertTrue(conflicts(chains, scene))
        for invalid in ('NaN', '-1', 1.5):
            scene['policies']['multi_role_capacity']['resources'][0]['limit'] = invalid
            with self.assertRaises(ValueError) as old: old_sweep(chains, scene)
            with self.assertRaises(ValueError) as new: conflicts(chains, scene)
            self.assertEqual(str(new.exception), str(old.exception))
        with self.assertRaisesRegex(ValueError, 'scope combined more than once'):
            conflicts(chains + chains, scene)

    def test_empty_touching_equal_time_and_exact_thresholds(self):
        self.compare(['1'], [])
        segment = lambda start, end: dict(start_ms=start, end_ms=end, amount='1')
        self.compare(['1'], [[[segment(0, 1000)]], [[segment(1000, 2000)]]])
        self.compare(['1'], [[[segment(0, 1000)]], [[segment(999, 2000)]]])
        self.compare(['0'], [[[segment(0, 0)]]])

    def test_high_precision_cancellation_exponents_and_ambient_context(self):
        values = ['0.0000000000000000000000000000000001', '9999999999999999999999999999999',
                  '1.00000000000000000000000000001', '1E+50', '1E-80', '0']
        for precision in (6, 28, 70):
            for limit in ('0', '1', '1E+60'):
                self.compare([limit], [[[
                    dict(start_ms=i * 100, end_ms=1000 + i * 100, amount=v) for i, v in enumerate(values)
                ]]], precision)

    def test_random_resource_order_overlap_and_conflict_positions(self):
        rng = random.Random(412)
        for _ in range(80):
            limits = [str(rng.randrange(0, 8)) for _ in range(4)]
            segments = []
            for _ in range(rng.randrange(1, 7)):
                group = []
                for _ in limits:
                    group.append([dict(start_ms=(start := rng.randrange(0, 6)),
                        end_ms=start + rng.randrange(0, 6), amount=str(rng.randrange(0, 20) / 10))
                        for _ in range(rng.randrange(0, 6))])
                segments.append(group)
            self.compare(limits, segments)


if __name__ == '__main__': unittest.main()

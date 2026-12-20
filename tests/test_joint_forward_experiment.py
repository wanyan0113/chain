"""Exhaustive synthetic checks of the isolated forward-search experiment."""
from copy import deepcopy
from itertools import combinations, product
import unittest

from design.engine import network_conflicts
from design.search import branch_and_bound
from tests.test_incremental_resources import varied_capacity_inputs
from workflow_tools.joint_forward_experiment import ForwardDomains, experimental_search


class ForwardSearchTests(unittest.TestCase):
    def test_exhaustive_differential_and_every_prefix(self):
        experiment = experimental_search()
        conflicts = empty = 0
        for size in range(2, 33):
            scene, groups = varied_capacity_inputs(size)
            feasible = [row for row in product(*groups) if not network_conflicts(row, scene)]
            expected = min(((-sum(c['score'] for c in row) / len(groups),
                             tuple(c['id'] for c in row)) for row in feasible), default=None)
            domains = ForwardDomains(scene, groups, {})
            filtered_feasible = [
                row for row in product(*groups)
                if all(domains.allowed(tuple(map(domains.key, row[:i])), candidate)
                       for i, candidate in enumerate(row))
                and not network_conflicts(row, scene)
            ]
            self.assertEqual(feasible, filtered_feasible)
            if expected is not None:
                optimal_ids = lambda rows: {
                    tuple(c['id'] for c in row) for row in rows
                    if -sum(c['score'] for c in row) / len(groups) == expected[0]
                }
                self.assertEqual(optimal_ids(feasible), optimal_ids(filtered_feasible))
            for first, second in combinations(range(len(groups)), 2):
                for a, b in product(groups[first], groups[second]):
                    if not domains.conflicts(domains.key(a), domains.key(b)):
                        continue
                    conflicts += 1
                    self.assertTrue(network_conflicts((a, b), scene))
                    for row in product(*(g for i, g in enumerate(groups) if i not in (first, second))):
                        self.assertTrue(network_conflicts((a, b, *row), scene))
            for depth in range(len(groups)):
                for prefix in product(*groups[:depth]):
                    completions = [row for row in feasible if row[:depth] == prefix]
                    keys = tuple(map(domains.key, prefix))
                    # The production caller passes score-sorted domains.
                    ordered = [sorted(g, key=lambda c: (-c['score'], c['id'])) for g in groups[depth:]]
                    suffix = domains.bound_suffix(keys, ordered)
                    if suffix is None:
                        empty += 1
                        self.assertFalse(completions)
                    else:
                        self.assertTrue(all(sum([c['score'] for c in prefix] + suffix) >=
                                            sum(c['score'] for c in row) for row in completions))
            control, control_stats = branch_and_bound(groups, scene, network_conflicts)
            best, stats = experiment(groups, scene, network_conflicts, forward_metrics={})
            self.assertEqual(expected, best[0] if best else None)
            self.assertEqual(control, best)
            self.assertEqual(control_stats['optimality'], stats['optimality'])
        self.assertGreater(conflicts, 0)
        self.assertGreater(empty, 0)

    def test_ties_cumulative_scenario_scope_and_budget(self):
        document = {'artifacts': [], 'policies': {'max_network_search_nodes': 100}}
        groups = [[{'task': str(i), 'id': f'{i}/{j}', 'score': 1.0}
                   for j in (1, 0)] for i in range(3)]

        def cumulative(prefix, _):
            if len(prefix) == 3 and all(c['id'].endswith('/0') for c in prefix):
                return [{'code': 'CAPACITY', 'resource': 'shared'}]
            return []

        experiment = experimental_search()
        best, stats = experiment(groups, document, cumulative, forward_metrics={})
        self.assertEqual(best[0][1], ('0/0', '1/0', '2/1'))
        self.assertEqual(stats['optimality'], 'proven')
        self.assertEqual(stats['pruned_constraints'], 1)
        other = deepcopy(document)
        other['dependencies'] = [{'before': '0', 'after': '1', 'gap_s': 1}]
        for c in (c for group in groups for c in group):
            c.update(start_s=0, end_s=0)
        a, b = groups[0][0], groups[1][0]
        self.assertFalse(ForwardDomains(document, groups, {})._conflicts(('0', a['id']), ('1', b['id'])))
        self.assertTrue(ForwardDomains(other, groups, {})._conflicts(('0', a['id']), ('1', b['id'])))
        document['policies']['max_network_search_nodes'] = 2
        _, stats = experiment(groups, document, cumulative, allow_incomplete=True, forward_metrics={})
        self.assertEqual((stats['nodes'], stats['evaluated']), (3, 0))
        self.assertEqual((stats['termination_reason'], stats['optimality']), ('node_limit', 'not_proven'))

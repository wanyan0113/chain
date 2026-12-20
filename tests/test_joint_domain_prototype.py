"""Exhaustive differential tests for the isolated domain prototype."""
from itertools import product
from random import Random
import unittest

from design.engine import network_conflicts
from design.search import branch_and_bound
from task_flow.incremental_resources import PrefixResourceState
from tests.test_incremental_resources import varied_capacity_inputs
from workflow_tools.joint_domain_prototype import (
    AdditiveCapacityConflict, Domain, precedence_evidence, search_domains,
)


class DomainPrototypeTests(unittest.TestCase):
    def test_deep_lazy_chain_uses_explicit_read_stack(self):
        domain = Domain(range(2))
        metrics = dict(decisions=0, rejected=0)
        for depth in range(1500):
            domain = domain.restrict(depth, lambda *_: None, metrics)
        self.assertEqual(list(domain), [0, 1])
        self.assertEqual(metrics, dict(decisions=3000, rejected=0))

    def test_sibling_cursors_unknown_and_interruption(self):
        def evidence(selected, candidate):
            if selected == candidate:
                return AdditiveCapacityConflict((0, 1), (0, 1), 1, 1, 1)
            return None

        parent = Domain([1, 2, 3])
        metrics = dict(decisions=0, rejected=0)
        first = parent.restrict(1, evidence, metrics)
        second = parent.restrict(2, evidence, metrics)
        self.assertEqual(next(iter(first)), 2)
        self.assertEqual(first.status, 'active')
        self.assertEqual(list(second), [1, 3])
        self.assertEqual(list(first), [2, 3])
        self.assertEqual(list(parent), [1, 2, 3])
        self.assertEqual(first.status, 'complete')
        empty = Domain([1]).restrict(1, evidence, metrics)
        self.assertEqual(list(empty), [])
        self.assertEqual(empty.status, 'exhausted')
        pending = Domain([1, 2])
        self.assertEqual(next(iter(pending)), 1)
        pending.interrupt()
        self.assertEqual(pending.status, 'incomplete')
        with self.assertRaises(RuntimeError):
            list(pending)

    def test_propagation_cap_preserves_incumbent(self):
        groups = [[dict(task=i, id=str(j), score=1-j/10) for j in range(4)]
                  for i in range(4)]
        doc = {'policies': {'max_network_search_nodes': 10000}}
        exact = lambda *_: []
        result, stats, metrics = search_domains(groups, doc, exact, evidence=lambda *_: None,
                                                propagation_limit=20)
        self.assertIsNotNone(result)
        self.assertEqual(result[2], 1)
        self.assertEqual((stats['termination_reason'], stats['optimality']),
                         ('propagation_limit', 'not_proven'))
        self.assertEqual(metrics['domain_reads'], 20)
        self.assertGreater(metrics['incomplete_domains'], 0)
        self.assertEqual(metrics['empty_domains'], 0)

    def assert_exhaustive(self, groups, doc, checker, evidence, state_factory=None):
        feasible = [row for row in product(*groups) if not checker(row, doc)]
        root = tuple(Domain(group) for group in groups)
        metrics = dict(decisions=0, rejected=0)
        propagated = []

        def enumerate_domains(prefix, remaining):
            if not remaining:
                if not checker(prefix, doc):
                    propagated.append(prefix)
                return
            for candidate in remaining[0]:
                children = tuple(d.restrict(candidate, evidence, metrics) for d in remaining[1:])
                enumerate_domains(prefix + (candidate,), children)

        enumerate_domains((), root)
        self.assertEqual(feasible, propagated)

        def key(row):
            return -sum(c['score'] for c in row) / len(row), tuple(c['id'] for c in row)

        if feasible:
            optimal_score = min(map(key, feasible))[0]
            self.assertEqual({key(row) for row in feasible if key(row)[0] == optimal_score},
                             {key(row) for row in propagated if key(row)[0] == optimal_score})
        expected = min(feasible, key=key, default=None)
        baseline, control = branch_and_bound(groups, doc, checker, allow_incomplete=True)
        best, stats, _ = search_domains(groups, doc, checker, evidence=evidence, state_factory=state_factory)
        self.assertEqual(expected, baseline[1] if baseline else None)
        self.assertEqual(baseline, best)
        self.assertEqual(control['optimality'], stats['optimality'])

    def test_capacity_distributions_exhaustively(self):
        rng = Random(71143)
        for distribution in ('sparse', 'dense', 'cumulative', 'skewed'):
            for size in range(2, 6):
                for repeat in range(6):
                    with self.subTest(distribution=distribution, size=size, repeat=repeat):
                        limit = {'sparse': 4, 'dense': 2, 'cumulative': 2, 'skewed': 3}[distribution]
                        groups = []
                        for task in range(size):
                            width = 7 if distribution == 'skewed' and task == size-1 else rng.randrange(1, 5)
                            groups.append([
                                dict(id=f'{task}/{4-j}', task=task, score=rng.choice((.2, .6, 1.0)),
                                     at=0 if distribution == 'cumulative' else rng.randrange(3),
                                     load=1 if distribution == 'cumulative' else rng.randrange(1, 3))
                                for j in range(width)
                            ])
                        doc = {'policies': {'max_network_search_nodes': 10000}, 'limit': limit}

                        def checker(prefix, scene):
                            load = {}
                            for c in prefix:
                                load[c['at']] = load.get(c['at'], 0) + c['load']
                            return [{'code': 'CAPACITY'}] if max(load.values(), default=0) > scene['limit'] else []

                        def evidence(a, b):
                            return AdditiveCapacityConflict((a['at'], a['at']+1), (b['at'], b['at']+1),
                                                            a['load'], b['load'], limit)

                        self.assert_exhaustive(groups, doc, checker, evidence)

    def test_real_checker_with_precedence_adapter(self):
        for seed in range(2, 18):
            scene, groups = varied_capacity_inputs(seed)
            self.assert_exhaustive(groups, scene, network_conflicts, precedence_evidence(scene),
                                   state_factory=PrefixResourceState)

    def test_tie_after_filtering_and_budget_stop(self):
        groups = [
            [dict(task='A', id='Z', score=.6), dict(task='A', id='A', score=.5)],
            [dict(task='B', id='A', score=.5), dict(task='B', id='B', score=.4)],
            [dict(task='C', id='A', score=.5), dict(task='C', id='Z', score=.5)],
        ]

        def evidence(a, b):
            if (a['task'], a['id'], b['task'], b['id']) in (('A', 'Z', 'B', 'A'), ('A', 'A', 'C', 'A')):
                return AdditiveCapacityConflict((0, 1), (0, 1), 1, 1, 1)
            return None

        def checker(prefix, _doc):
            return [{'code': 'CAPACITY'}] if any(
                evidence(a, b) for i, a in enumerate(prefix) for b in prefix[i+1:]
            ) else []

        doc = {'policies': {'max_network_search_nodes': 100}}
        self.assert_exhaustive(groups, doc, checker, evidence)
        best, _, _ = search_domains(groups, doc, checker, evidence=evidence)
        self.assertEqual(best[0][1], ('A', 'A', 'Z'))
        doc['policies']['max_network_search_nodes'] = 2
        best, stats, metrics = search_domains(groups, doc, checker, evidence=evidence)
        self.assertIsNone(best)
        self.assertEqual((stats['nodes'], stats['evaluated'], stats['optimality']), (3, 0, 'not_proven'))
        self.assertGreater(metrics['incomplete_domains'], 0)
        self.assertGreater(metrics['rejected'], 0)
        baseline = branch_and_bound(groups, doc, checker, allow_incomplete=True)
        self.assertEqual(search_domains(groups, doc, checker)[:2], baseline)

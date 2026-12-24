"""Safety gates for the isolated first-cause reporting experiment."""
from collections import Counter
from decimal import Decimal, localcontext
from itertools import product
import unittest

from design.engine import network_conflicts
from task_flow.incremental_resources import PrefixResourceState
from workflow_tools.benchmark_joint_conflict_early_rejection import compare, early_state, inputs, run
from workflow_tools.diagnose_joint_conflict_reuse_incremental import capacity_evidence


class EarlyRejectionTests(unittest.TestCase):
    def test_exhaustive_feasibility_and_transactional_unwind(self):
        for cumulative, tasks, slots, seed in product((False, True), (3, 4, 5), (2, 4), (61, 62)):
            with self.subTest(cumulative=cumulative, tasks=tasks, slots=slots, seed=seed):
                scene, groups = inputs(tasks, 3, slots, seed, 10000, cumulative)
                counters = Counter()
                baseline = PrefixResourceState(scene)
                trial = early_state(PrefixResourceState, counters)(scene)
                identities = lambda selection: tuple(candidate['id'] for candidate in selection)
                feasible = {identities(selection) for selection in product(*groups)
                            if not network_conflicts(selection, scene)}
                observed = set()

                def visit(prefix):
                    if len(prefix) == len(groups):
                        observed.add(identities(prefix))
                        return
                    for candidate in groups[len(prefix)]:
                        left, right = baseline.checkpoint(), trial.checkpoint()
                        try:
                            baseline.push(candidate)
                            trial.push(candidate)
                            full, short = baseline.conflicts(), trial.conflicts()
                            self.assertEqual(bool(full), bool(short))
                            if short and short[0]['code'] == 'RESOURCE_EVIDENCE':
                                self.assertTrue(any(row['resource'] == short[0]['resource'] for row in full))
                            else:
                                self.assertEqual(full, short)
                            if not full:
                                visit(prefix + (candidate,))
                        finally:
                            baseline.rollback(left)
                            trial.rollback(right)
                        self.assertEqual(trial.prefix, list(prefix))
                        self.assertEqual(trial.keys, {(row['task'], row['id']) for row in prefix})

                try:
                    visit(())
                    self.assertEqual(feasible, observed)
                    self.assertEqual((trial.depth, trial.mark_depth), (0, 0))
                finally:
                    baseline.close()
                    trial.close()

    def test_budget_and_explicit_report_contract(self):
        scene, groups = inputs(5, 8, 3, 6113, 80, cumulative=False)
        baseline = run(groups, scene, PrefixResourceState, early=False)
        early = run(groups, scene, PrefixResourceState, early=True)
        compare(baseline, early)
        self.assertEqual((baseline['report_mode'], early['report_mode']),
                         ('full_conflict_report', 'first_cause_report'))
        self.assertEqual(early['stats']['termination_reason'], 'node_limit')
        self.assertEqual(early['stats']['optimality'], 'not_proven')
        self.assertGreater(early['counters']['evidence_rejected'], 0)

    def test_production_adapter_can_supply_diagnostics_sink(self):
        scene, _ = inputs(3, 3, 2, 61, 20, cumulative=False)
        diagnostics = {}
        state = early_state(PrefixResourceState, Counter())(scene, diagnostics=diagnostics)
        state.close()
        self.assertEqual(diagnostics['mode'], 'incremental_v1')

    def test_scene_isolation_and_fractional_fallback(self):
        low, groups = inputs(3, 3, 1, 61, 10000, cumulative=False)
        high, _ = inputs(3, 3, 1, 61, 10000, cumulative=True)
        cls = early_state(PrefixResourceState, Counter())
        states = (cls(low), cls(high))
        pair = (groups[0][0], groups[1][0])
        self.assertTrue(network_conflicts(pair, low))
        self.assertFalse(network_conflicts(pair, high))
        for state, scene in zip(states, (low, high)):
            for _ in range(2):
                mark = state.checkpoint()
                try:
                    for candidate in pair:
                        state.push(candidate)
                    self.assertEqual(bool(state.conflicts()), bool(network_conflicts(pair, scene)))
                finally:
                    state.rollback(mark)
            state.close()
        conflict = next(row for row in network_conflicts(pair, low) if row['code'] == 'MULTI_ROLE_CAPACITY')
        with localcontext() as context:
            context.prec = 32
            self.assertIsNone(capacity_evidence(pair, dict(conflict, limit=Decimal('1.5'))))

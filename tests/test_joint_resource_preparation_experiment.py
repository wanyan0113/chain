"""Differential checks for isolated preparation and limit caches."""
from itertools import product
import unittest

from design.engine import network_conflicts
from design.search import branch_and_bound
from tests.test_incremental_resources import varied_capacity_inputs
from workflow_tools.joint_resource_preparation_experiment import make_state


class ResourcePreparationTests(unittest.TestCase):
    def test_conflicts_rollback_and_search_match(self):
        baseline = make_state()
        for preparation, limits in ((True, False), (False, True), (True, True)):
            candidate = make_state(preparation=preparation, limits=limits)
            for case in range(2, 19):
                scene, groups = varied_capacity_inputs(case)
                reference, trial = baseline(scene), candidate(scene)
                try:
                    for selection in product(*groups):
                        marks = []
                        for chain in selection:
                            marks.append((reference.checkpoint(), trial.checkpoint()))
                            reference.push(chain)
                            trial.push(chain)
                            self.assertEqual(reference.conflicts(), trial.conflicts())
                        for left, right in reversed(marks):
                            reference.rollback(left)
                            trial.rollback(right)
                            self.assertEqual(reference.conflicts(), trial.conflicts())
                    self.assertEqual((trial.depth, trial.mark_depth), (0, 0))
                finally:
                    reference.close()
                    trial.close()
                result = branch_and_bound(groups, scene, network_conflicts, conflict_state_factory=baseline)
                self.assertEqual(result, branch_and_bound(groups, scene, network_conflicts,
                                                         conflict_state_factory=candidate))

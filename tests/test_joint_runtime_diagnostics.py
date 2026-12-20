"""The development stats-free clone preserves actual resource decisions."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from design.engine import network_conflicts
from task_flow import incremental_resources as resources
from task_flow.joint_network import optimize
from tests.test_incremental_resources import varied_capacity_inputs
from workflow_tools.diagnose_joint_runtime import without_statistics


class JointDiagnosticsTests(unittest.TestCase):
    def test_backtracking_and_invalid_input(self):
        cls,original,clone,removed=without_statistics()
        self.assertTrue(removed);self.assertNotIn('__metrics',clone)
        for size in (2,4,7):
            scene,groups=varied_capacity_inputs(size)
            a=resources.PrefixResourceState(scene);b=cls(scene)
            marks=[];prefix=[]
            for group in groups:
                marks.append((a.checkpoint(),b.checkpoint()))
                candidate=group[0]
                a.push(candidate);b.push(candidate);prefix.append(candidate)
                self.assertEqual(a.conflicts(),b.conflicts())
                self.assertEqual(b.conflicts(),network_conflicts(prefix,scene))
            bad=deepcopy(groups[0][0]);del bad['execution']['capacity_ledger']
            for state in (a,b):
                with self.assertRaises(ValueError) as error:state.push(bad)
                self.assertIn('multi-role capacity',str(error.exception))
                self.assertEqual(state.depth,len(prefix))
            while marks:
                ma,mb=marks.pop();a.rollback(ma);b.rollback(mb);prefix.pop()
                self.assertEqual(a.conflicts(),b.conflicts())
            self.assertEqual(b.depth,0);self.assertEqual(b.mark_depth,0)
            a.close();b.close()

    def test_full_search_results_and_ordinary_api_remain_unchanged(self):
        cls,*_=without_statistics()
        original=resources.PrefixResourceState
        for size in (2,4,7):
            scene,groups=varied_capacity_inputs(size)
            scene['policies'].update(network_search_method='branch_and_bound',max_network_combinations=1,max_network_search_nodes=100)
            expected=optimize(groups,scene,{'communication_model':'directed'},resource_check='incremental_v1')
            with patch.object(resources,'PrefixResourceState',cls):
                actual=optimize(groups,scene,{'communication_model':'directed'},resource_check='incremental_v1')
            self.assertEqual(actual,expected)
            self.assertIs(resources.PrefixResourceState,original)


if __name__=='__main__':unittest.main()

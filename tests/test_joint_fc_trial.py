"""FC experiment: differential checks against the original prefix checker."""
import unittest
from tests import test_incremental_resources as fixtures
from workflow_tools.experiment_joint_fc import CapacityDomains, forward_search


def item(resource, begin, end, amount):
    segment = dict(start_ms=begin, end_ms=end, amount=amount)
    return dict(execution=dict(capacity_ledger=dict(resources=[
        dict(resource_id=resource, segments=[segment])])))


class DomainTests(unittest.TestCase):
    def test_only_strict_overlaps_and_above_half(self):
        scene = dict(policies=dict(multi_role_capacity=dict(resources=[
            dict(resource_id='a', limit='1.20'), dict(resource_id='b', limit='1.20')])))
        values = [item('a', 0, 10, '0.61'), item('a', 9, 11, '0.6001'),
                  item('a', 10, 11, '1'), item('a', 3, 3, '1'),
                  item('a', 2, 8, '0.60'), item('b', 0, 10, '1')]
        domains = CapacityDomains(scene, [values[:1], values[1:]])
        self.assertEqual(domains.forbidden(0), 3)
        self.assertEqual(domains.forbidden(4), 0)

    def test_prefix_rollback_and_budget_match(self):
        scene, chains = fixtures.PrefixStateTests().fixture()
        groups = []
        for i, chain in enumerate(chains):
            groups.append([dict(chain, score=score, id=f'{i}-{j}')
                           for j, score in enumerate([1., .5])])
        from design.search import branch_and_bound
        from task_flow.incremental_resources import PrefixResourceState
        from design.engine import network_conflicts
        for limit in (1, 3, 100):
            scene['policies']['max_network_search_nodes'] = limit
            args = dict(allow_incomplete=True, conflict_state_factory=PrefixResourceState)
            expected, stats = branch_and_bound(groups, scene, network_conflicts, **args)
            actual, observed = forward_search(groups, scene, network_conflicts, **args)
            self.assertEqual(expected, actual)
            for key in stats.keys() - {'rejections'}:
                self.assertEqual(stats[key], observed[key])

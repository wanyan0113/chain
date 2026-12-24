import unittest

from workflow_tools.diagnose_joint_conflict_reuse import Observer, exact_conflict, explain, verifies


def candidate(name, load=1, slot=0):
    return dict(task=name, id=name, resource='shared', slot=slot, load=load)


class ConflictReuseDiagnosticsTests(unittest.TestCase):
    def test_three_way_evidence_excludes_other_slot_and_redundant_candidate(self):
        a, b, c, d = map(candidate, 'abcd')
        adjacent = candidate('adjacent', slot=1)
        prefix = (a, b, c, d, adjacent)
        evidence = explain(prefix, exact_conflict(prefix, 2), 2)
        self.assertTrue(verifies(evidence, prefix))
        self.assertEqual(len(evidence.members), 3)
        self.assertTrue(all(key[0] != 'adjacent' for key in evidence.members))
        self.assertIsNone(exact_conflict((a, b, adjacent), 2))

    def test_discovery_is_not_a_hit_and_partial_matches_do_not_count(self):
        a, b, c, d = map(candidate, 'abcd')
        observer = Observer([[row] for row in (a, b, c, d)], 2)
        self.assertTrue(observer((a, b, c), {}))
        self.assertEqual(observer.hit_nodes, 0)
        self.assertFalse(observer((a, c), {}))
        self.assertEqual(observer.hit_nodes, 0)
        self.assertTrue(observer((a, b, c, d), {}))
        self.assertEqual(observer.hit_nodes, 1)
        self.assertEqual(observer.groups['3']['matches'], 1)

    def test_multiple_explanations_count_once_per_node(self):
        a, b, c, d = map(candidate, 'abcd')
        observer = Observer([[row] for row in (a, b, c, d)], 2)
        observer((a, b, c), {})
        observer((a, b, d), {})
        observer((a, b, c, d), {})
        self.assertEqual(observer.hit_nodes, 1)
        self.assertEqual(observer.groups['3']['nodes'], 1)
        self.assertEqual(observer.groups['3']['matches'], 2)

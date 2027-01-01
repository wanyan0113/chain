from itertools import product
from unittest import TestCase

from workflow_tools.joint_frontier_trial import search


class State:
    def __init__(self, doc):
        self.items = []
        self.banned = doc['banned']

    def checkpoint(self):
        return len(self.items)

    def push(self, item):
        self.items.append(item['id'])

    def rollback(self, mark):
        del self.items[mark:]

    def conflicts(self):
        return [dict(code='overload', resource='r') for pair in self.banned if pair <= set(self.items)]

    def close(self):
        assert not self.items


class FrontierTests(TestCase):
    def test_every_cut_including_ties_and_resume(self):
        for n in (1, 2, 4):
            pools = [[dict(id=f'{task}-{k}',score=v) for k,v in enumerate((1., .6, .6))]
                     for task in range(n)]
            banned = [{'0-0', '1-0'}, {'0-0','1-1'}, {'2-0','3-1'}]
            optimum = min((-sum(x['score'] for x in choice)/n,tuple(x['id'] for x in choice))
                          for choice in product(*pools)
                          if not any(pair <= {c['id'] for c in choice} for pair in banned))
            for quantum in (None, 1, 5):
                for limit in range(1, 125):
                    doc = dict(policies=dict(max_network_search_nodes=limit), banned=banned)
                    best, stats = search(pools, doc, None, allow_incomplete=True,
                                         conflict_state_factory=State, quantum=quantum, width=2)
                    if stats['search_complete']:
                        self.assertEqual(best[0], optimum)
                        self.assertIsNone(stats['frontier']['remaining_upper'])
                        break
                    self.assertEqual(stats['nodes'],limit+1)
                    self.assertGreaterEqual(max(stats['frontier']['remaining_upper'],
                                                best[2] if best else -1),-optimum[0])
                else:
                    self.fail('unfinished small pool')

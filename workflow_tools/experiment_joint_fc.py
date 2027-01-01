"""Isolated forward checking for frozen, prevalidated joint candidate pools."""
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

if __name__ == '__main__':
    sys.path.insert(0, str(Path.cwd()))
from task_flow import joint_network
from task_flow.capacity_ledger import quantity


class CapacityDomains:
    """A bit marks a candidate, not a resource. Retain only sufficient conflicts."""

    def __init__(self, scene, groups):
        model = scene['policies']['multi_role_capacity']
        limits = {r['resource_id']: quantity(r['limit']).as_integer_ratio()
                  for r in model['resources']}
        self.intervals = {}
        self.positions = {}
        self.profiles = []
        self.masks = {}
        for group in groups:
            for candidate in group:
                position = len(self.profiles)
                self.positions[id(candidate)] = position
                rows = []
                for resource in candidate['execution']['capacity_ledger']['resources']:
                    rid = resource['resource_id']
                    numerator, denominator = limits[rid]
                    for segment in resource['segments']:
                        begin, end = segment['start_ms'], segment['end_ms']
                        amount, scale = quantity(segment['amount']).as_integer_ratio()
                        # Strictly more than half + strictly more than half is
                        # sufficient. Equal halves and empty intervals stay live.
                        if begin < end and 2 * amount * denominator > numerator * scale:
                            rows.append((rid, begin, end))
                            buckets = self.intervals.setdefault(rid, {})
                            key = begin, end
                            buckets[key] = buckets.get(key, 0) | (1 << position)
                self.profiles.append(rows)

    def forbidden(self, position):
        if position not in self.masks:
            mask = 0
            for rid, begin, end in self.profiles[position]:
                for (left, right), bits in self.intervals[rid].items():
                    if left < end and begin < right:
                        mask |= bits
            self.masks[position] = mask
        return self.masks[position]


def forward_search(groups, doc, conflict_check, *, cooperation_check=None,
                   allow_incomplete=False, conflict_state_factory=None):
    from design.search import branch_and_bound
    if cooperation_check or not conflict_state_factory or not doc['policies'].get('multi_role_capacity'):
        raise ValueError('experiment requires incremental multi-role capacity without Table 10')
    start = perf_counter()
    domains = CapacityDomains(doc, groups)
    prepared = perf_counter() - start
    blocked = [0]
    filtered = 0

    class ForwardState:
        def __init__(self, scene):
            self.state = conflict_state_factory(scene)

        def checkpoint(self):
            return len(blocked), self.state.checkpoint()

        def push(self, candidate):
            nonlocal filtered
            self.position = domains.positions[id(candidate)]
            self.rejected = (blocked[-1] >> self.position) & 1
            if self.rejected:
                filtered += 1
            else:
                self.state.push(candidate)

        def conflicts(self):
            if self.rejected:
                return [dict(code='FORWARD_CAPACITY_EVIDENCE', resource='overlapping_majority_segments')]
            conflicts = self.state.conflicts()
            if not conflicts and self.state.depth < len(groups):
                blocked.append(blocked[-1] | domains.forbidden(self.position))
            return conflicts

        def rollback(self, mark):
            length, checkpoint = mark
            del blocked[length:]
            self.state.rollback(checkpoint)

        def __getattr__(self, name):
            return getattr(self.state, name)

    best, stats = branch_and_bound(groups, doc, conflict_check, allow_incomplete=allow_incomplete,
                                   conflict_state_factory=ForwardState)
    stats['forward_check'] = dict(filtered=filtered, prepared_seconds=prepared,
                                  report_scope='one sufficient cause for filtered candidates')
    return best, stats


if __name__ == '__main__':
    from workflow_tools import run_formation_analysis
    with patch.object(joint_network, 'branch_and_bound', forward_search):
        raise SystemExit(run_formation_analysis.main())

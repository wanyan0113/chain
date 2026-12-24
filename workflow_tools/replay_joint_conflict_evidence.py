"""Synthetic shadow replay of exact resource scans under learned evidence."""
import argparse
from collections import Counter, OrderedDict
from itertools import product
import json
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from design.engine import network_conflicts
from design.search import branch_and_bound
from tests.test_capacity_execution import fixture_scene
from workflow_tools.benchmark_joint_crossover import synthetic
from workflow_tools.diagnose_joint_conflict_reuse import identity
from workflow_tools.diagnose_joint_conflict_reuse_incremental import capacity_evidence
from workflow_tools.joint_resource_preparation_experiment import make_state


def execute(base, scene, groups, *, shadow, trace=None, expected=None):
    counters = Counter()
    evidence_index = {}
    snapshots = OrderedDict()
    ordinal = 0

    class State(base):
        def __init__(self, doc):
            super().__init__(doc)
            self.prefix = []
            self.hits = {}
            self.scanned = {}
            self.skips = 0

        def push(self, candidate):
            super().push(candidate)
            self.prefix.append(candidate)

        def rollback(self, mark):
            super().rollback(mark)
            del self.prefix[self.depth:]

        def _scan(self, key):
            counters['scan_calls'] += 1
            if not shadow or key[0] != 'multi':
                return super()._scan(key)
            # Use the entire ordered event sequence. The state owns one fixed
            # resource declaration and this fixture supplies integer amounts.
            events = self._PrefixResourceState__multi[key[1]]
            snapshot = key[1], events
            self.scanned[key[1]] = snapshot
            if key[1] not in self.hits:
                return super()._scan(key)
            counters['eligible_resource_scans'] += 1
            if snapshot not in snapshots:
                return super()._scan(key)
            counters['skipped_scans'] += 1
            self.skips += 1
            snapshots.move_to_end(snapshot)
            for size in self.hits[key[1]]:
                counters[f'skipped_{size}'] += 1
            return snapshots[snapshot]

        def conflicts(self):
            nonlocal ordinal
            self.hits = {}
            self.scanned = {}
            self.skips = 0
            scans_before = counters['scan_calls']
            if shadow:
                keys = frozenset(map(identity, self.prefix))
                for key in keys:
                    for proof, members in evidence_index.get(key, {}).items():
                        if members <= keys:
                            count = len(members)
                            size = str(count) if count < 4 else '4+'
                            self.hits.setdefault(proof.resource, set()).add(size)
                if self.hits:
                    counters['hit_nodes'] += 1
                    for size in set().union(*self.hits.values()):
                        counters[f'hits_{size}'] += 1
            result = super().conflicts()
            if shadow and self.hits:
                considered = counters['scan_calls'] - scans_before
                if self.skips == 0:
                    counters['no_saving_nodes'] += 1
                elif self.skips == considered:
                    counters['all_scans_skipped_nodes'] += 1
                else:
                    counters['partial_nodes'] += 1
            if shadow and result:
                # Learn only after checking this node. Only publish a
                # snapshot with the original complete output for that unit.
                for conflict in result:
                    if conflict['code'] != 'MULTI_ROLE_CAPACITY':
                        continue
                    snapshot = self.scanned.get(conflict['resource'])
                    if snapshot is None or snapshot in snapshots:
                        continue
                    proof = capacity_evidence(self.prefix, conflict)
                    if proof is None:
                        continue
                    members = proof.members
                    anchor = next(key for key in map(identity, reversed(self.prefix)) if key in members)
                    evidence_index.setdefault(anchor, {})[proof] = members
                    snapshots[snapshot] = [conflict.copy()]
                    if len(snapshots) > 4096:
                        snapshots.popitem(last=False)
            if trace is not None or expected is not None:
                row = tuple(map(identity, self.prefix)), result
                if trace is not None:
                    trace.append(row)
                if expected is not None and (ordinal >= len(expected) or row != expected[ordinal]):
                    raise AssertionError(f'check output differs at node {ordinal+1}')
                ordinal += 1
            return result

    started = perf_counter_ns()
    result = branch_and_bound(groups, scene, network_conflicts, allow_incomplete=True,
                              conflict_state_factory=State)
    elapsed = perf_counter_ns()-started
    if expected is not None and ordinal != len(expected):
        raise AssertionError('not all original nodes were replayed')
    counters['retained_snapshots'] = len(snapshots)
    counters['retained_evidence'] = sum(map(len, evidence_index.values()))
    return result, elapsed, counters


def run_case(base, tasks, width, slots, seed, budget, cumulative):
    fixture = fixture_scene()
    if cumulative:
        for resource in fixture['policies']['multi_role_capacity']['resources']:
            resource['limit'] = max(2, int(resource['limit']))
    scene, groups = synthetic(tasks, width, slots, seed, budget, scene=fixture)
    outcomes = {}
    order = (False, True) if seed % 2 else (True, False)
    for shadow in order:
        outcomes[shadow] = execute(base, scene, groups, shadow=shadow)
    trace = []
    control = execute(base, scene, groups, shadow=False, trace=trace)[0]
    shadow = execute(base, scene, groups, shadow=True, expected=trace)[0]
    if not all(result == control for result in (shadow, outcomes[False][0], outcomes[True][0])):
        raise AssertionError('the search outcome or counters changed')
    if control[0] and network_conflicts(control[0][1], scene):
        raise AssertionError('selected network failed stateless verification')
    return dict(tasks=tasks, width=width, slots=slots, seed=seed, cumulative=cumulative,
                baseline_ns=outcomes[False][1], shadow_ns=outcomes[True][1],
                trace_nodes=len(trace), counters=outcomes[True][2], equal=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--node-limit', type=int, default=1500)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    base = make_state()
    rows = [run_case(base, *shape, seed, args.node_limit, cumulative)
            for cumulative, shape, seed in product(
                (False, True), ((5, 8, 3), (8, 20, 3), (8, 20, 12), (8, 20, 48)), (6113, 6114, 6115))]
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(rows, handle, indent=2)
    print(f'{len(rows)} fresh timing pairs and independent node traces matched')


if __name__ == '__main__':
    main()

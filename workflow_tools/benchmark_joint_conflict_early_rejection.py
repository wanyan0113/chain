"""Compare complete reports to isolated evidence-first rejection."""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path
import sys
from time import perf_counter_ns
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from design.engine import network_conflicts
from design.search import branch_and_bound
from tests.test_capacity_execution import fixture_scene
from workflow_tools.benchmark_joint_crossover import synthetic
from workflow_tools.diagnose_joint_conflict_reuse import identity
from workflow_tools.diagnose_joint_conflict_reuse_incremental import capacity_evidence
from workflow_tools.joint_resource_preparation_experiment import make_state


def early_state(base, counters):
    class EvidenceFirst(base):
        def __init__(self, scene, *, diagnostics=None):
            super().__init__(scene, diagnostics=diagnostics)
            self.prefix = []
            self.keys = set()
            self.index = {}

        def push(self, candidate):
            super().push(candidate)
            key = identity(candidate)
            self.prefix.append(candidate)
            self.keys.add(key)

        def rollback(self, mark):
            super().rollback(mark)
            while len(self.prefix) > self.depth:
                self.keys.remove(identity(self.prefix.pop()))

        def conflicts(self):
            # Each repeated prefix contains the latest candidate of the
            # learned set. Feasible parent prefixes have already been checked.
            anchor = identity(self.prefix[-1])
            for proof, members in self.index.get(anchor, {}).items():
                if members <= self.keys:
                    counters['evidence_rejected'] += 1
                    return [{'code': 'RESOURCE_EVIDENCE', 'resource': proof.resource}]
            result = super().conflicts()
            counters['full_checks'] += 1
            if result:
                counters['full_check_rejected'] += 1
                known = self.index.setdefault(anchor, {})
                for conflict in result:
                    if conflict['code'] != 'MULTI_ROLE_CAPACITY':
                        continue
                    proof = capacity_evidence(self.prefix, conflict)
                    if proof is None:
                        continue
                    members = proof.members
                    if anchor in members and len(known) < 64:
                        known[proof] = members
            return result

        def close(self):
            counters['retained_evidence'] = sum(map(len, self.index.values()))
            super().close()

    return EvidenceFirst


def run(groups, scene, base, *, early, memory=False):
    counters = Counter()
    factory = early_state(base, counters) if early else base
    if memory:
        tracemalloc.start()
    started = perf_counter_ns()
    try:
        best, stats = branch_and_bound(groups, scene, network_conflicts, allow_incomplete=True,
                                       conflict_state_factory=factory)
        elapsed = perf_counter_ns()-started
        peak = tracemalloc.get_traced_memory()[1] if memory else None
    finally:
        if memory:
            tracemalloc.stop()
    if best and network_conflicts(best[1], scene):
        raise AssertionError('selected network failed independent stateless validation')
    report_mode = 'first_cause_report' if early else 'full_conflict_report'
    return dict(best=best[0] if best else None, stats=stats, timing_ns=elapsed, report_mode=report_mode,
                counters=counters, peak_traced_bytes=peak)


def compare(control, early):
    left = {key: val for key, val in control['stats'].items() if key != 'rejections'}
    right = {key: val for key, val in early['stats'].items() if key != 'rejections'}
    if control['best'] != early['best'] or left != right:
        raise AssertionError('search result, node counts or proof status changed')
    evidence_rows = sum(row['count'] for row in early['stats']['rejections']
                        if row['code'] == 'RESOURCE_EVIDENCE')
    counts = early['counters']
    if (evidence_rows != counts['evidence_rejected'] or
            counts['evidence_rejected'] + counts['full_check_rejected'] != right['pruned_constraints']):
        raise AssertionError('rejection accounting differs')


def inputs(tasks, width, slots, seed, budget, cumulative):
    fixture = fixture_scene()
    if cumulative:
        for resource in fixture['policies']['multi_role_capacity']['resources']:
            resource['limit'] = max(2, int(resource['limit']))
    return synthetic(tasks, width, slots, seed, budget, scene=fixture)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--node-limit', type=int, default=1500)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    base = make_state()
    pairs = []
    for cumulative, shape, seed in product(
            (False, True), ((5, 8, 3), (8, 20, 3), (8, 20, 12), (8, 20, 48)), (6113, 6114, 6115)):
        scene, groups = inputs(*shape, seed, args.node_limit, cumulative)
        order = (False, True) if seed % 2 else (True, False)
        rows = {early: run(groups, scene, base, early=early) for early in order}
        compare(rows[False], rows[True])
        pairs.append(dict(cumulative=cumulative, shape=shape, seed=seed,
                          baseline=rows[False], early=rows[True]))
    memory = []
    for cumulative in (False, True):
        scene, groups = inputs(8, 20, 3, 6115, args.node_limit, cumulative)
        baseline, early = [run(groups, scene, base, early=mode, memory=True) for mode in (False, True)]
        compare(baseline, early)
        memory.append(dict(cumulative=cumulative, baseline=baseline['peak_traced_bytes'],
                           early=early['peak_traced_bytes']))
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(dict(pairs=pairs, memory=memory), handle, indent=2)
    print(f'{len(pairs)} matched timing pairs; {len(memory)} separate memory comparisons')


if __name__ == '__main__':
    main()

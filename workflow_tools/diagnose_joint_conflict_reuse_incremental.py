"""Paired observation-only replay using the real incremental capacity checker."""
import argparse
from collections import Counter, defaultdict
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
from workflow_tools.diagnose_joint_conflict_reuse import Evidence, explain, identity, verifies
from workflow_tools.joint_resource_preparation_experiment import make_state


class Observation:
    def __init__(self, groups):
        self.depth = {identity(candidate): i for i, group in enumerate(groups) for candidate in group}
        self.index = defaultdict(dict)
        self.counts = Counter()
        self.sizes = defaultdict(Counter)

    def query(self, prefix):
        start = perf_counter_ns()
        keys = frozenset(map(identity, prefix))
        hits = Counter()
        for key in keys:
            for evidence, members in self.index.get(key, {}).items():
                if members <= keys:
                    hits[self.size(evidence)] += 1
        self.counts['query_ns'] += perf_counter_ns() - start
        return hits

    def record(self, prefix, conflicts, hits, check_ns):
        self.counts.update(checks=1, check_ns=check_ns)
        if hits:
            if not conflicts:
                raise AssertionError('learned certificate matched a feasible prefix')
            self.counts.update(hit_nodes=1, hit_check_ns=check_ns)
            for size, count in hits.items():
                self.sizes[size].update(matches=count, nodes=1, check_ns=check_ns)
        if not conflicts:
            return
        self.counts['failed'] += 1
        start = perf_counter_ns()
        explained = False
        for conflict in conflicts:
            if conflict['code'] != 'MULTI_ROLE_CAPACITY':
                continue
            self.counts['capacity_reports'] += 1
            evidence = capacity_evidence(prefix, conflict)
            if evidence is None:
                continue
            explained = True
            members = evidence.members
            anchor = max(members, key=self.depth.__getitem__)
            if evidence not in self.index[anchor]:
                self.index[anchor][evidence] = members
                self.sizes[self.size(evidence)].update(generated=1)
        self.counts['explained_nodes'] += explained
        self.counts['explain_ns'] += perf_counter_ns()-start

    @staticmethod
    def size(evidence: Evidence):
        return str(len(evidence.contributions)) if len(evidence.contributions) < 4 else '4+'


def capacity_evidence(prefix, conflict):
    """Replay attached integer segments at the original sweep's violation time."""
    resource = conflict['resource']
    time = conflict['start_s']
    tick = round(time * 1000)
    if tick / 1000 != time:
        return None
    try:
        limit = int(conflict['limit'])
    except (ValueError, TypeError):
        return None
    # Fractional limits are outside this diagnostic adapter's scope.
    if str(limit) != str(conflict['limit']):
        return None
    rows = []
    for candidate in prefix:
        load = 0
        for row in candidate['execution']['capacity_ledger']['resources']:
            if row['resource_id'] != resource:
                continue
            for segment in row['segments']:
                if not segment['start_ms'] <= tick < segment['end_ms']:
                    continue
                raw = segment['amount']
                try:
                    amount = int(raw)
                except (ValueError, TypeError):
                    return None
                if amount < 0 or str(amount) != str(raw):
                    return None
                load += amount
        if load:
            rows.append(dict(task=candidate['task'], id=candidate['id'], load=load,
                             resource=resource, slot=tick))
    if sum(row['load'] for row in rows) <= limit:
        return None
    evidence = explain(rows, (resource, tick), limit)
    if evidence is None or not verifies(evidence, rows):
        raise AssertionError('invalid capacity explanation')
    return evidence


def observed_state(base, observer):
    class ObservedState(base):
        def __init__(self, scene):
            super().__init__(scene)
            self.prefix = []

        def push(self, candidate):
            super().push(candidate)
            self.prefix.append(candidate)

        def rollback(self, mark):
            super().rollback(mark)
            del self.prefix[self.depth:]

        def conflicts(self):
            hits = observer.query(self.prefix)
            started = perf_counter_ns()
            result = super().conflicts()
            elapsed = perf_counter_ns()-started
            observer.record(self.prefix, result, hits, elapsed)
            return result

    return ObservedState


def paired(base, tasks, width, slots, seed, budget, *, cumulative=False):
    fixture = None
    if cumulative:
        fixture = fixture_scene()
        for resource in fixture['policies']['multi_role_capacity']['resources']:
            resource['limit'] = max(2, int(resource['limit']))
    scene, groups = synthetic(tasks, width, slots, seed, budget, scene=fixture)
    observer = Observation(groups)
    observed = observed_state(base, observer)
    timings = {}
    outcomes = {}
    order = ('baseline', 'observed') if seed % 2 else ('observed', 'baseline')
    for label in order:
        started = perf_counter_ns()
        outcomes[label] = branch_and_bound(
            groups, scene, network_conflicts, allow_incomplete=True,
            conflict_state_factory=base if label == 'baseline' else observed)
        timings[label] = perf_counter_ns()-started
    if outcomes['baseline'] != outcomes['observed']:
        raise AssertionError('diagnosis changed selected result or search statistics')
    best, stats = outcomes['observed']
    if best and network_conflicts(best[1], scene):
        raise AssertionError('selected result failed the independent stateless check')
    return dict(tasks=tasks, width=width, slots=slots, seed=seed, cumulative=cumulative, timing_ns=timings,
                counters=observer.counts, sizes=observer.sizes, stats=stats, equal=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--node-limit', type=int, default=1500)
    parser.add_argument('--cumulative', action='store_true')
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    base = make_state()
    cases = product((5, 8), (8, 20), (3, 12, 48), (6113, 6114, 6115))
    rows = [paired(base, *case, args.node_limit, cumulative=args.cumulative) for case in cases]
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(rows, handle, indent=2)
    print(f'{len(rows)} matched fresh pairs')


if __name__ == '__main__':
    main()

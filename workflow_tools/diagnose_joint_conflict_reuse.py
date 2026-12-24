"""Record cumulative conflict evidence without changing synthetic search decisions."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import product
import json
from pathlib import Path
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from design.search import branch_and_bound
from workflow_tools.benchmark_joint_domains import make_input


def identity(candidate):
    return candidate['task'], candidate['id']


def exact_conflict(prefix, limit):
    occupied = {}
    for candidate in prefix:
        key = candidate['resource'], candidate['slot']
        occupied[key] = occupied.get(key, 0) + candidate['load']
        if occupied[key] > limit:
            return key
    return None


@dataclass(frozen=True)
class Evidence:
    resource: str
    slot: int
    limit: int
    contributions: tuple

    @property
    def members(self):
        return frozenset(key for key, _ in self.contributions)


def explain(prefix, violation, limit):
    """Explain an integer, additive, half-open unit-slot overload."""
    resource, slot = violation
    active = [(identity(c), c['load']) for c in prefix
              if (c['resource'], c['slot']) == violation]
    if any(type(amount) is not int or amount < 0 for _, amount in active):
        return None
    total = sum(amount for _, amount in active)
    kept = []
    for item in active:
        if total - item[1] > limit:
            total -= item[1]
        else:
            kept.append(item)
    return Evidence(resource, slot, limit, tuple(sorted(kept)))


def verifies(evidence, prefix):
    rows = {identity(c): c for c in prefix}
    amounts = []
    for key, amount in evidence.contributions:
        candidate = rows.get(key)
        if (candidate is None or candidate['load'] != amount or amount < 0 or
                (candidate['resource'], candidate['slot']) != (evidence.resource, evidence.slot)):
            return False
        amounts.append(amount)
    total = sum(amounts)
    return total > evidence.limit and all(total-amount <= evidence.limit for amount in amounts)


class Observer:
    def __init__(self, groups, limit):
        self.limit = limit
        self.order = {identity(c): index for index, group in enumerate(groups) for c in group}
        self.by_anchor = defaultdict(dict)
        self.checks = self.failed = self.explained = self.hit_nodes = 0
        self.query_ns = self.explain_ns = self.check_ns = self.hit_check_ns = 0
        self.groups = defaultdict(Counter)

    def __call__(self, prefix, _doc):
        self.checks += 1
        start = perf_counter_ns()
        keys = frozenset(map(identity, prefix))
        hits = Counter()
        for key in keys:
            for evidence, members in self.by_anchor.get(key, {}).items():
                if members <= keys:
                    hits[self.size(evidence)] += 1
        queried = perf_counter_ns()
        violation = exact_conflict(prefix, self.limit)
        checked = perf_counter_ns()
        self.query_ns += queried-start
        duration = checked-queried
        self.check_ns += duration
        if hits:
            if violation is None:
                raise AssertionError('prior evidence hit on feasible prefix')
            self.hit_nodes += 1
            self.hit_check_ns += duration
            for size, count in hits.items():
                self.groups[size].update(matches=count, nodes=1, check_ns=duration)
        if violation is not None:
            self.failed += 1
            start = perf_counter_ns()
            evidence = explain(prefix, violation, self.limit)
            if evidence is not None:
                if not verifies(evidence, prefix):
                    raise AssertionError('extraction failed independent check')
                self.explained += 1
                members = evidence.members
                anchor = max(members, key=self.order.__getitem__)
                if evidence not in self.by_anchor[anchor]:
                    self.by_anchor[anchor][evidence] = members
                    self.groups[self.size(evidence)].update(generated=1)
            self.explain_ns += perf_counter_ns()-start
            return [{'code': 'CAPACITY', 'resource': violation[0]}]
        return []

    @staticmethod
    def size(evidence):
        count = len(evidence.contributions)
        return str(count) if count < 4 else '4+'

    def result(self):
        return {key: getattr(self, key) for key in (
            'checks', 'failed', 'explained', 'hit_nodes', 'query_ns', 'explain_ns',
            'check_ns', 'hit_check_ns', 'groups')}


def trial(distribution, shape, seed, limit):
    groups, doc, capacity = make_input(distribution, shape, seed, limit)

    def baseline(prefix, _):
        conflict = exact_conflict(prefix, capacity)
        return [{'code': 'CAPACITY', 'resource': conflict[0]}] if conflict else []

    control = branch_and_bound(groups, doc, baseline, allow_incomplete=True)
    observer = Observer(groups, capacity)
    observed = branch_and_bound(groups, doc, observer, allow_incomplete=True)
    if control != observed:
        raise AssertionError('observation changed search results or statistics')
    return dict(distribution=distribution, shape=shape, seed=seed, observations=observer.result(),
                stats=observed[1], search_equal=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--node-limit', type=int, default=12000)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    runs = [trial(d, shape, seed, args.node_limit) for d, shape, seed in product(
        ('sparse', 'dense', 'cumulative', 'skewed'),
        ((5, 10, 8), (8, 24, 8), (11, 24, 6), (11, 40, 4)),
        (6113, 6114, 6115))]
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(runs, handle, indent=2)
    print(f'{len(runs)} matched synthetic searches')


if __name__ == '__main__':
    main()

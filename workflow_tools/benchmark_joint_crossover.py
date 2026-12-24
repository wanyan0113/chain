"""Synthetic crossover study using the actual incremental capacity checker."""
import argparse
from collections import defaultdict
from itertools import product
import json
from pathlib import Path
from random import Random
import statistics
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from design.engine import network_conflicts
from design.search import branch_and_bound
from tests.test_capacity_execution import fixture_scene, message_chain
from workflow_tools.diagnose_joint_runtime import without_statistics
from workflow_tools.joint_domain_prototype import AdditiveCapacityConflict, Domain, search_domains


def synthetic(tasks, width, slots, seed, node_limit, *, scene=None):
    if scene is None:
        scene = fixture_scene()
    scene['policies']['max_network_search_nodes'] = node_limit
    rng = Random(seed)
    groups = []
    for task in range(tasks):
        candidates = []
        for index in range(width):
            start = rng.randrange(slots) / 2
            end = start + .5
            candidate = message_chain(scene, str(task), rng.choice(('D17', 'D26')),
                                      rng.choice(('A173', 'A199')), ['C17'], start, end)
            candidate.update(id=f'{task}/{index}', score=rng.randrange(65, 101)/100,
                             start_s=start, end_s=end)
            candidates.append(candidate)
        groups.append(candidates)
    return scene, groups


def evidence_adapter(scene, groups):
    limits = {row['resource_id']: int(row['limit'])
              for row in scene['policies']['multi_role_capacity']['resources']}
    profiles = {}
    for group in groups:
        for candidate in group:
            profiles[candidate['id']] = {
                row['resource_id']: [(s['start_ms'], s['end_ms'], int(s['amount']))
                                     for s in row['segments']]
                for row in candidate['execution']['capacity_ledger']['resources']
            }

    def evidence(first, second):
        left, right = profiles[first['id']], profiles[second['id']]
        for resource, segments in left.items():
            limit = limits[resource]
            for a, b in product(segments, right.get(resource, ())):
                if max(a[0], b[0]) < min(a[1], b[1]) and a[2] + b[2] > limit:
                    return AdditiveCapacityConflict(a[:2], b[:2], a[2], b[2], limit)
        return None
    return evidence


def replay(scene, groups, state_factory, evidence, forward):
    started = perf_counter()
    if forward:
        best, stats, metrics = search_domains(groups, scene, network_conflicts, evidence=evidence,
                                               state_factory=state_factory)
    else:
        best, stats = branch_and_bound(groups, scene, network_conflicts, allow_incomplete=True,
                                       conflict_state_factory=state_factory)
        metrics = {}
    elapsed = perf_counter() - started
    if best and network_conflicts(best[1], scene):
        raise AssertionError('selected network did not pass independent stateless check')
    return dict(wall=elapsed, result=best[0] if best else None, stats=stats, metrics=metrics)


def checker_probe(scene, groups, state_factory, repeats):
    rows = []
    for depth in (1, len(groups)//2, len(groups)):
        for feasible_prefix in (True, False):
            state = state_factory(scene)
            marks = []
            try:
                for group in groups[:depth-1]:
                    candidate = next((c for c in group if not network_conflicts(
                        [*(m[1] for m in marks), c], scene)), None) if feasible_prefix else group[0]
                    if candidate is None:
                        break
                    marks.append((state.checkpoint(), candidate))
                    state.push(candidate)
                    state.conflicts()
                elapsed = defaultdict(float)
                operations = 0
                for _ in range(repeats):
                    for candidate in groups[depth-1]:
                        mark = state.checkpoint()
                        start = perf_counter()
                        state.push(candidate)
                        pushed = perf_counter()
                        state.conflicts()
                        checked = perf_counter()
                        state.rollback(mark)
                        elapsed['push'] += pushed-start
                        elapsed['conflicts'] += checked-pushed
                        elapsed['rollback'] += perf_counter()-checked
                        operations += 1
                rows.append(dict(depth=len(marks)+1, requested_depth=depth,
                                 prefix='feasible' if feasible_prefix else 'unfiltered',
                                 **{k: v/operations for k, v in elapsed.items()}))
            finally:
                for mark, _ in reversed(marks):
                    state.rollback(mark)
                state.close()
    return rows


def domain_probe(groups, evidence, repeats):
    rows = []
    for depth in (1, len(groups)//2, len(groups)-1):
        width = len(groups[-1])
        samples = defaultdict(list)
        for warmed in (False, True):
            for _ in range(repeats):
                metrics = dict(decisions=0, rejected=0)
                root = Domain(groups[-1])
                parent = root
                for group in groups[:depth-1]:
                    parent = parent.restrict(group[0], evidence, metrics)
                if warmed:
                    list(parent)
                cached = len(parent.accepted)
                before = metrics.copy()
                t0 = perf_counter()
                child = parent.restrict(groups[depth-1][0], evidence, metrics)
                t1 = perf_counter()
                list(child)
                t2 = perf_counter()
                list(child)
                t3 = perf_counter()
                samples[warmed].append(dict(
                    construct=t1-t0, first=t2-t1, cached=t3-t2,
                    parent_cached_before=cached, parent_size=len(parent.accepted),
                    child_size=len(child.accepted), root_size=len(root.accepted),
                    decisions=metrics['decisions']-before['decisions'],
                    rejected=metrics['rejected']-before['rejected']))
        for warmed, measurements in samples.items():
            rows.append(dict(depth=depth, width=width, warmed=warmed,
                             **{k: statistics.median(m[k] for m in measurements) for k in measurements[0]}))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    state_factory, *_ = without_statistics()
    runs = []
    for tasks, width, slots in product((5, 8), (8, 20), (3, 12, 48)):
        for seed in (5113, 5114, 5115):
            scene, groups = synthetic(tasks, width, slots, seed, 1500)
            started = perf_counter()
            evidence = evidence_adapter(scene, groups)
            preparation = perf_counter()-started
            pair = {}
            order = (False, True) if seed % 2 else (True, False)
            for forward in order:
                pair['prototype' if forward else 'baseline'] = replay(scene, groups, state_factory, evidence, forward)
            pair['prototype']['wall_with_adapter'] = pair['prototype']['wall'] + preparation
            runs.append(dict(tasks=tasks, width=width, slots=slots, seed=seed, **pair))
    # The following instrumented probes run only after all end-to-end timing.
    probes = []
    for tasks, width, slots in product((5, 8), (8, 20), (3, 12, 48)):
        scene, groups = synthetic(tasks, width, slots, 5113, 1500)
        evidence = evidence_adapter(scene, groups)
        root_samples = []
        for _ in range(40):
            started = perf_counter()
            list(Domain(groups[-1]))
            root_samples.append(perf_counter()-started)
        probes.append(dict(tasks=tasks, width=width, slots=slots, root=statistics.median(root_samples),
                           checker=checker_probe(scene, groups, state_factory, 20),
                           domain=domain_probe(groups, evidence, 40)))
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(dict(runs=runs, probes=probes), handle, indent=2)
    print(len(runs), 'pairs;', len(probes), 'probe sets')


if __name__ == '__main__':
    main()

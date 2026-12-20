"""Independent-process, synthetic-only benchmark of three joint searches."""
import argparse
import json
from pathlib import Path
from random import Random
import statistics
import subprocess
import sys
from time import perf_counter, process_time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from design.search import branch_and_bound
from workflow_tools.benchmark_formation_native import peak_memory
from workflow_tools.joint_domain_prototype import (
    AdditiveCapacityConflict, SearchInterrupted, search_domains,
)
from workflow_tools.joint_forward_experiment import ForwardDomains, experimental_search


DISTRIBUTIONS = ('sparse', 'dense', 'cumulative', 'skewed')
VERSIONS = ('baseline', 'experiment_a', 'prototype')
SHAPES = ((5, 10, 8), (8, 10, 8), (5, 24, 8), (5, 10, 3))


def make_input(distribution, shape, seed, node_limit):
    tasks, width, slots = shape
    rng = Random(seed)
    limit = {'sparse': 4, 'dense': 2, 'cumulative': 2, 'skewed': 3}[distribution]
    groups = []
    for task in range(tasks):
        size = width
        if distribution == 'skewed':
            size = width * 4 if task == tasks-1 else max(2, width // 2)
        group = []
        for index in range(size):
            resource = 'shared' if distribution in ('cumulative', 'dense') else f'r{rng.randrange(4)}'
            at = rng.randrange(slots)
            load = 1 if distribution == 'cumulative' else rng.randrange(1, 3)
            segment = dict(start_ms=at, end_ms=at+1, amount=load)
            group.append(dict(task=str(task), id=f'{task}/{index:04}', score=rng.randrange(60, 101)/100,
                              resource=resource, slot=at, load=load, start_s=at, end_s=at+1,
                              execution={'capacity_ledger': {'resources': [
                                  dict(resource_id=resource, segments=[segment])
                              ]}}))
        groups.append(group)
    doc = {'policies': {'max_network_search_nodes': node_limit,
                        'multi_role_capacity': {'resources': [
                            dict(resource_id=r, limit=limit) for r in ('shared', 'r0', 'r1', 'r2', 'r3')
                        ]}}}
    return groups, doc, limit


def trial(distribution, shape, seed, version, budget_mode, node_limit, seconds):
    groups, doc, limit = make_input(distribution, shape, seed, node_limit)
    outcome = None
    checks = complete_checks = 0
    forward_metrics = {}
    search = experimental_search() if version == 'experiment_a' else None
    cpu, start = process_time(), perf_counter()
    deadline = start + seconds if budget_mode == 'wall' else None

    def check_deadline():
        if deadline is not None and perf_counter() >= deadline:
            raise SearchInterrupted('wall_limit')

    def exact(prefix, _doc):
        nonlocal checks, complete_checks, outcome
        check_deadline()
        checks += 1
        complete = len(prefix) == len(groups)
        complete_checks += complete
        occupied = {}
        for candidate in prefix:
            key = candidate['resource'], candidate['slot']
            occupied[key] = occupied.get(key, 0) + candidate['load']
            if occupied[key] > limit:
                return [{'code': 'CAPACITY', 'resource': key[0]}]
        if complete:
            score = sum(c['score'] for c in prefix) / len(groups)
            key = -score, tuple(c['id'] for c in prefix)
            if outcome is None or key < outcome:
                outcome = key
        return []

    def evidence(a, b):
        if a['resource'] != b['resource'] or a['slot'] != b['slot'] or a['load'] + b['load'] <= limit:
            return None
        slot = a['slot']
        return AdditiveCapacityConflict((slot, slot+1), (slot, slot+1), a['load'], b['load'], limit)

    class TimedForward(ForwardDomains):
        def allowed(self, prefix_keys, candidate):
            check_deadline()
            return super().allowed(prefix_keys, candidate)

    try:
        if version == 'baseline':
            best, stats = branch_and_bound(groups, doc, exact, allow_incomplete=True)
        elif version == 'experiment_a':
            if deadline is not None:
                search.__globals__['ForwardDomains'] = TimedForward
            best, stats = search(groups, doc, exact, allow_incomplete=True, forward_metrics=forward_metrics)
        else:
            best, stats, forward_metrics = search_domains(groups, doc, exact, evidence=evidence,
                                                           deadline=deadline)
    except SearchInterrupted:
        best = None
        stats = dict(optimality='not_proven', termination_reason='wall_limit', nodes=None)
    wall, cpu = perf_counter()-start, process_time()-cpu
    if best is not None and best[0] != outcome:
        raise AssertionError('returned incumbent differs from observed feasible leaves')
    if outcome is not None:
        chosen = [next(c for c in group if c['id'] == identity)
                  for group, identity in zip(groups, outcome[1], strict=True)]
        maximum = max(sum(c['load'] for c in chosen if (c['resource'], c['slot']) == key)
                      for key in {(c['resource'], c['slot']) for c in chosen})
        if maximum > limit or -outcome[0] != sum(c['score'] for c in chosen)/len(groups):
            raise AssertionError('independent synthetic feasibility or score differs')
    return dict(distribution=distribution, shape=shape, seed=seed, version=version,
                budget_mode=budget_mode, wall=wall, cpu=cpu, best=outcome, stats=stats,
                exact_checks=checks, complete_checks=complete_checks, metrics=forward_metrics,
                peak=peak_memory())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--worker', help='JSON trial parameters')
    parser.add_argument('--node-limit', type=int, default=2200)
    parser.add_argument('--seconds', type=float, default=.04)
    parser.add_argument('--stress', action='store_true')
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(trial(*json.loads(args.worker))))
        return
    args.output.mkdir()
    shapes = ((11, 24, 6), (14, 24, 6), (11, 40, 6), (11, 24, 4)) if args.stress else SHAPES
    repeats = 1 if args.stress else 2
    grouped = {}
    for d_index, distribution in enumerate(DISTRIBUTIONS):
        for s_index, shape in enumerate(shapes):
            for repeat in range(repeats):
                for mode in ('nodes', 'wall'):
                    shift = (d_index + s_index + repeat + (mode == 'wall')) % len(VERSIONS)
                    order = VERSIONS[shift:] + VERSIONS[:shift]
                    for version in order:
                        params = [distribution, shape, 6113 + repeat, version, mode,
                                  args.node_limit if mode == 'nodes' else 10000000, args.seconds]
                        result = subprocess.run(
                            [sys.executable, '-B', str(Path(__file__).resolve()), '--worker', json.dumps(params)],
                            capture_output=True, text=True, check=True, cwd=ROOT)
                        row = json.loads(result.stdout)
                        with (args.output / 'trials.jsonl').open('a', encoding='utf-8') as handle:
                            handle.write(json.dumps(row) + '\n')
                        grouped.setdefault((distribution, mode, version), []).append(row)
        print(distribution, 'completed', flush=True)
    summary = []
    for (distribution, mode, version), rows in grouped.items():
        def measures(key):
            values = sorted(row[key] for row in rows)
            return dict(min=values[0], median=statistics.median(values), max=values[-1])
        summary.append(dict(distribution=distribution, mode=mode, version=version,
                            wall=measures('wall'), cpu=measures('cpu'),
                            exact_checks=measures('exact_checks'), complete_checks=measures('complete_checks'),
                            proven=sum(row['stats']['optimality'] != 'not_proven' for row in rows)))
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

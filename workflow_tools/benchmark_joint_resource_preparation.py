"""Interleaved synthetic benchmark of independent resource preparation changes."""
import argparse
from itertools import product
import json
from pathlib import Path
import sys
from time import perf_counter, process_time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from design.engine import network_conflicts
from design.search import branch_and_bound
from workflow_tools.benchmark_joint_crossover import synthetic
from workflow_tools.joint_resource_preparation_experiment import make_state


MODES = {
    'baseline': {},
    'candidate': {'preparation': True},
    'limit': {'limits': True},
    'both': {'preparation': True, 'limits': True},
}


def search(groups, scene, state_class):
    states = []

    def factory(doc):
        state = state_class(doc)
        states.append(state)
        return state

    start, cpu = perf_counter(), process_time()
    best, stats = branch_and_bound(groups, scene, network_conflicts, allow_incomplete=True,
                                   conflict_state_factory=factory)
    elapsed = dict(wall=perf_counter()-start, cpu=process_time()-cpu)
    caches = [getattr(state, '_preparation_cache', {}) for state in states]
    prepared = sum(map(len, caches))
    work = dict(prepared_candidates=prepared,
                prepared_events=sum(sum(map(len, data[1][1].values())) +
                                    sum(map(len, data[1][3].values()))
                                    for cache in caches for data in cache.values()),
                cached_limits=sum(len(getattr(state, '_limit_cache', {})) for state in states))
    if best and network_conflicts(best[1], scene):
        raise AssertionError('selected network failed stateless check')
    return dict(timing=elapsed, work=work, stats=stats, result=best[0] if best else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    classes = {name: make_state(**options) for name, options in MODES.items()}
    modes = tuple(classes)
    trials = []
    for index, (tasks, width, slots, seed) in enumerate(product((5, 8), (8, 20), (3, 12, 48), (6113, 6114, 6115))):
        scene, groups = synthetic(tasks, width, slots, seed, 1500)
        shift = index % len(modes)
        variants = {mode: search(groups, scene, classes[mode]) for mode in modes[shift:] + modes[:shift]}
        baseline = variants['baseline']
        for result in variants.values():
            if any(result[key] != baseline[key] for key in ('stats', 'result')):
                raise AssertionError(f'search diverged for {tasks, width, slots, seed}')
        trials.append(dict(tasks=tasks, width=width, slots=slots, seed=seed, variants=variants))
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(trials, handle, indent=2)
    print(len(trials), 'matched workloads,', len(trials)*len(modes), 'searches')


if __name__ == '__main__':
    main()

"""Paired development benchmark for the isolated joint forward experiment."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workflow_tools.diagnose_joint_runtime import binding, read, without_statistics


def snapshot(run):
    from fdna.formation_source import file_hash
    return dict(inputs=binding(run), experiment={
        name: file_hash(Path(__file__).with_name(name))
        for name in ('joint_forward_experiment.py', 'benchmark_joint_forward.py')
    })


def worker(run, output, mode):
    from design.engine import network_conflicts
    from task_flow import incremental_resources, joint_network
    from task_flow.capacity_execution import reference_attachment
    from task_flow.capacity_ledger import derive_demands, evaluate
    from task_flow.capacity_reference import reconstruct, reference_evaluate
    from workflow_tools.benchmark_formation_native import peak_memory
    from workflow_tools.joint_forward_experiment import experimental_search

    frozen = snapshot(run)
    commit = read(run / 'commit.json')
    stages = commit['stages']
    definition = commit['experiment_definition']
    joint = run / stages['joint_network']['revision'] / 'payload'
    config = read(joint / 'search_config.json')
    scene = read(joint / 'resource_scene.json')
    scene['policies']['max_network_search_nodes'] = config['max_network_search_nodes']
    tasks = definition['tasks']
    mapping = read(ROOT / definition['inputs'] / tasks[0] / 'mapping.json')
    groups = [read(run / stages[f'task/{task}/score']['revision'] / 'payload/candidates.json')
              for task in tasks]
    if config['resource_check'] != 'incremental_v1' or scene['policies'].get('article_table10'):
        raise ValueError('benchmark requires incremental resources and disabled Table 10')
    metrics = {'profile_queries': True} if mode == 'profile' else {}
    experiment = experimental_search()

    def forward(*args, **kwargs):
        return experiment(*args, **kwargs, forward_metrics=metrics)

    no_statistics, *_ = without_statistics()
    search = joint_network.branch_and_bound if mode == 'baseline' else forward
    with patch.object(incremental_resources, 'PrefixResourceState', no_statistics):
        with patch.object(joint_network, 'branch_and_bound', search):
            cpu, wall = time.process_time(), time.perf_counter()
            best, stats = joint_network.optimize(groups, scene, mapping, resource_check=config['resource_check'])
            elapsed = dict(wall=time.perf_counter()-wall, cpu=time.process_time()-cpu)
            memory = peak_memory()
    if best is None:
        raise ValueError('no selected network for independent verification')
    chosen = best[1]
    if network_conflicts(chosen, scene):
        raise ValueError('selected network conflicts')
    works = []
    for candidate in chosen:
        attachment = reference_attachment(candidate['task'], candidate['plan']['steps'],
                                          candidate['execution'], scene)
        if attachment != candidate['execution']['capacity_ledger']:
            raise ValueError('capacity attachment changed')
        works.extend(attachment['works'])
    capacity = scene['policies']['multi_role_capacity']
    resources, rules = capacity['resources'], capacity['rules']
    primary = evaluate(resources, works, derive_demands(resources, works, rules))
    independent = reference_evaluate(resources, works, reconstruct(resources, works, rules))
    if primary != independent or not independent['feasible']:
        raise ValueError('independent capacity verification failed')
    selected = joint_network.network(chosen, best[2], scene)
    historical = read(joint / 'selected_network.json')
    if mode == 'baseline' and (selected != historical['network'] or stats != historical['network_search']):
        raise ValueError('baseline differs from historical result')
    if snapshot(run) != frozen:
        raise ValueError('benchmark inputs changed')
    output.write_text(json.dumps(dict(mode=mode, search=elapsed, stats=stats, score=best[2],
        ids=best[0][1], metrics=metrics, memory=memory, independent_capacity='passed',
        snapshot=hashlib.sha256(json.dumps(frozen, sort_keys=True).encode()).hexdigest()),
        indent=2), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--pairs', type=int, default=3)
    parser.add_argument('--worker', choices=('baseline', 'forward', 'profile'))
    args = parser.parse_args()
    run, output = args.run.resolve(), args.output.resolve()
    if output.is_relative_to(run) or run.is_relative_to(output):
        raise ValueError('experiment output requires a separate directory')
    if args.worker:
        return worker(run, output, args.worker)
    output.mkdir()
    frozen = snapshot(run)
    (output / 'bindings.json').write_text(json.dumps(frozen, indent=2), encoding='utf-8')
    pairs = []
    for i in range(args.pairs):
        pair = {}
        order = ('baseline', 'forward') if i % 2 == 0 else ('forward', 'baseline')
        for mode in order:
            name = output / f'{i+1}-{mode}.json'
            subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--run', str(run),
                            '--output', str(name), '--worker', mode], cwd=ROOT, check=True)
            pair[mode] = row = read(name)
            print(f'{name.stem}: {row["search"]["wall"]:.3f}s, {row["stats"]["optimality"]}', flush=True)
        if pair['baseline']['snapshot'] != pair['forward']['snapshot'] or snapshot(run) != frozen:
            raise ValueError('inputs changed between trials')
        pairs.append(pair)
    deltas = [p['baseline']['search']['wall'] - p['forward']['search']['wall'] for p in pairs]
    summary = dict(pairs=len(pairs), wall_delta=deltas, median_delta=statistics.median(deltas))
    profile = output / 'profile.json'
    subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--run', str(run),
                    '--output', str(profile), '--worker', 'profile'], cwd=ROOT, check=True)
    profile_row = read(profile)
    forward_row = pairs[0]['forward']
    if any(profile_row[key] != forward_row[key] for key in ('snapshot', 'stats', 'ids', 'score')):
        raise ValueError('profiling changed the candidate search result')
    (output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()

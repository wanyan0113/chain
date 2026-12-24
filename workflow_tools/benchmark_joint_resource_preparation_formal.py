"""Replay a frozen formal joint search with preparation reuse."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter, process_time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from design.engine import network_conflicts
from task_flow.capacity_execution import reference_attachment
from task_flow.capacity_ledger import derive_demands, evaluate
from task_flow.capacity_reference import reconstruct, reference_evaluate
from task_flow.joint_network import network, optimize
from workflow_tools.benchmark_formation_native import digest, peak_memory
from workflow_tools.diagnose_joint_runtime import binding, read, without_statistics
from workflow_tools.joint_resource_preparation_experiment import make_state


def search_result(report):
    """Select the business fields reconstructed by the replay."""
    return {key: report[key] for key in ('network', 'network_search')}


def run_once(run, output, mode):
    from task_flow import incremental_resources
    before = binding(run)
    commit = read(run / 'commit.json')
    stages = commit['stages']
    definition = commit['experiment_definition']
    joint = run / stages['joint_network']['revision'] / 'payload'
    config = read(joint / 'search_config.json')
    if config['resource_check'] != 'incremental_v1':
        raise ValueError('replay requires a committed incremental_v1 run')
    scene = read(joint / 'resource_scene.json')
    scene['policies']['max_network_search_nodes'] = config['max_network_search_nodes']
    tasks = definition['tasks']
    mapping = read(ROOT / definition['inputs'] / tasks[0] / 'mapping.json')
    groups = [read(run / stages[f'task/{task}/score']['revision'] / 'payload/candidates.json')
              for task in tasks]
    cls, _, _, _ = without_statistics()
    if mode == 'reuse':
        cls = make_state(preparation=True, limits=True)
    start, cpu = perf_counter(), process_time()
    with patch.object(incremental_resources, 'PrefixResourceState', cls):
        best, stats = optimize(groups, scene, mapping, resource_check=config['resource_check'])
    elapsed = dict(wall_seconds=perf_counter()-start, cpu_seconds=process_time()-cpu)
    if best is None:
        raise ValueError('no selected network')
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
    model = scene['policies']['multi_role_capacity']
    audit = evaluate(model['resources'], works, derive_demands(model['resources'], works, model['rules']))
    reference = reference_evaluate(model['resources'], works, reconstruct(model['resources'], works, model['rules']))
    if audit != reference or not audit['feasible']:
        raise ValueError('independent capacity check failed')
    selected = dict(network=network(chosen, best[2], scene), network_search=stats)
    historical = search_result(read(joint / 'selected_network.json'))
    if binding(run) != before:
        raise ValueError('replay inputs or environment changed')
    result = dict(mode=mode, timing=elapsed, candidate_counts=list(map(len, groups)),
                  score=best[2], ids=best[0][1], stats=stats,
                  semantic_digest=digest(selected), historical_equal=selected == historical,
                  independent_capacity='passed', memory=peak_memory(), bindings=before)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        raise ValueError('output exists')
    output.mkdir(parents=True)
    run = args.run.resolve()
    rows = []
    for mode in ('baseline', 'reuse', 'baseline', 'reuse', 'baseline', 'reuse'):
        row = run_once(run, output / f'{len(rows)+1}-{mode}.json', mode)
        rows.append(row)
        print(mode, round(row['timing']['wall_seconds'], 3), row['stats']['optimality'], flush=True)
    summary = {
        'scope': 'formal frozen joint search replay',
        'stats_equal': all(rows[i]['stats'] == rows[0]['stats'] for i in range(len(rows))),
        'ids_equal': all(rows[i]['ids'] == rows[0]['ids'] for i in range(len(rows))),
        'historical_equal': all(row['historical_equal'] for row in rows),
        'semantic_equal': all(row['semantic_digest'] == rows[0]['semantic_digest'] for row in rows),
        'bindings_equal': all(row['bindings'] == rows[0]['bindings'] for row in rows),
        'independent_capacity': all(row['independent_capacity'] == 'passed' for row in rows),
        'baseline_wall_median': sorted(row['timing']['wall_seconds'] for row in rows if row['mode'] == 'baseline')[1],
        'reuse_wall_median': sorted(row['timing']['wall_seconds'] for row in rows if row['mode'] == 'reuse')[1],
        'rows': rows,
    }
    summary['status'] = 'passed' if all(summary[key] for key in (
        'stats_equal', 'ids_equal', 'historical_equal', 'semantic_equal',
        'bindings_equal', 'independent_capacity')) else 'failed'
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: summary[key] for key in ('status','stats_equal','ids_equal',
                                                     'historical_equal','baseline_wall_median',
                                                     'reuse_wall_median')}))
    return 0 if summary['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())

"""Replay production joint selection with a different node budget."""
import argparse
import json
from pathlib import Path
import sys
from time import perf_counter, process_time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from design.engine import network_conflicts
from task_flow.capacity_execution import reference_attachment
from task_flow.capacity_ledger import derive_demands, evaluate
from task_flow.capacity_reference import reconstruct, reference_evaluate
from task_flow.joint_network import network, optimize
from workflow_tools.diagnose_joint_runtime import binding, read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('node_limit', type=int)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    run, output = args.run.resolve(), args.output.resolve()
    if output.exists() or output.is_relative_to(run):
        raise ValueError('use a new output file outside the historical run')
    frozen = binding(run)
    commit = read(run / 'commit.json')
    stages = commit['stages']
    definition = commit['experiment_definition']
    payload = run / stages['joint_network']['revision'] / 'payload'
    config = read(payload / 'search_config.json')
    if args.node_limit <= config['max_network_search_nodes']:
        raise ValueError('node budget must exceed the historical budget')
    scene = read(payload / 'resource_scene.json')
    scene['policies']['max_network_search_nodes'] = args.node_limit
    tasks = definition['tasks']
    mapping = read(ROOT / definition['inputs'] / tasks[0] / 'mapping.json')
    groups = [read(run / stages[f'task/{task}/score']['revision'] / 'payload/candidates.json')
              for task in tasks]
    wall, cpu = perf_counter(), process_time()
    diagnostics = {}
    best, stats = optimize(groups, scene, mapping, resource_check=config['resource_check'],
                           resource_diagnostics=diagnostics)
    timing = dict(wall_seconds=perf_counter()-wall, cpu_seconds=process_time()-cpu)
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
            raise ValueError('capacity attachment differs')
        works.extend(attachment['works'])
    model = scene['policies']['multi_role_capacity']
    resources, rules = model['resources'], model['rules']
    ledger = evaluate(resources, works, derive_demands(resources, works, rules))
    independent = reference_evaluate(resources, works, reconstruct(resources, works, rules))
    if not ledger['feasible'] or ledger != independent:
        raise ValueError('independent capacity check failed')
    if binding(run) != frozen:
        raise ValueError('inputs changed')
    selected = network(chosen, best[2], scene)
    historical = read(payload / 'selected_network.json')
    experiment = read(Path(__file__).with_name('1-forward.json'))
    result = dict(run=str(run), prior_budget=config['max_network_search_nodes'],
                  node_budget=args.node_limit, timing=timing, score=best[2], ids=best[0][1],
                  same_historical_network=selected == historical['network'],
                  same_experiment_ids=list(best[0][1]) == experiment['ids'],
                  stats=stats, diagnostics=diagnostics, independent_capacity='passed',
                  network=selected)
    with output.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print(json.dumps({key: result[key] for key in ('timing', 'score', 'same_historical_network',
                                                  'same_experiment_ids', 'independent_capacity')}))


if __name__ == '__main__':
    main()

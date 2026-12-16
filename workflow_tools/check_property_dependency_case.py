"""Compare downstream synthetic FDNA after a role-free property experiment.

Source selection is verified again. Numerical assumptions are carried only
after physical/capability identities and task scope have been compared.
"""
import argparse
from copy import deepcopy
from pathlib import Path

from fdna.capability_state_bridge import draft, compile_states, model_template
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs, outputs
from fdna.edge_analysis_verify import verify
from fdna.physical_migration import remap
from fdna.team_selected_bridge import selected_team_report
from fdna.workflow_common import dumps, write_bundle
from task_flow.contracts import require
from .property_case_common import read, load_source


def run(experiment, source_dir, reference_input, reference_config):
    experiment = Path(experiment)
    output = experiment / 'dependency-comparison'
    require(not output.exists(), '依赖对照输出必须使用全新目录')
    comparison = read(experiment / 'comparison/comparison.json')
    require(comparison['same_capabilities'] and comparison['chain_comparison']['same_chain_set']
            and comparison['score_comparison']['same_selected_component_chains'], '上游不等价，不能自动搬运依赖分析假设')
    normal = read(experiment / 'new/team_optimization.json')
    selected = selected_team_report(normal, capability_evidence=True, physical_identity=True)
    bundle, config = read(reference_input), read(reference_config)
    review = draft(selected, bundle['mapping']['scenario'], physical_identity=True)
    write_bundle(output / 'draft', {'source_report.json': dumps(selected), 'mapping_pending.json': dumps(review)})
    source = load_source(source_dir)
    original_owners = {a['id']: a['attributes']['physical_id'] for a in source['scene']['artifacts']}
    old_states = bundle['mapping']['capability_instances']
    by_identity = {}
    for node, state in old_states.items():
        key = original_owners[state['subject']], state['capability']
        require(key not in by_identity, '参考模型存在重复物理能力身份，须单独审查合并')
        by_identity[key] = node
    names = {}
    def references(state):
        return sorted((r['task'], r['slot_id'], r['activity']) for r in state['task_references'])
    for state in review['states']:
        key = state['subject'], state['capability']
        require(key in by_identity, '新能力身份不在参考参数范围内')
        old_node = by_identity[key]
        require(references(state) == references(old_states[old_node]), '任务作用域变化，不沿用旧参数')
        names[old_node] = state['id']
        # Explicit synthetic comparison approval only, not inherited empirical
        # approval or a newly established real capability dependency.
        state.update(review_status='approved_assumption',
            review_note='Explicit synthetic equivalence experiment: same physical capability and task scope.',
            metric=deepcopy(old_states[old_node]['metric']))
    require(set(names) == set(old_states), '参考能力范围没有完整对应')
    review['review_gate'].update(status='approved_assumption', reviewed_by='role-free-component synthetic comparison',
        note='Explicit numerical comparison under unchanged reference assumptions; not empirical validation.')
    for edge in review['reviews']:
        edge.update(status='approved_assumption', rationale='Synthetic adjacent capability support; explicitly compare with the frozen original dependency topology.')
    network, side = compile_states(selected, review)
    expected_edges = {(names[e['feeder']], names[e['receiver']]) for e in bundle['model']['edges']}
    require(expected_edges == {(e['feeder'], e['receiver']) for e in network['edges']}, '供需边范围变化，不搬运参数')
    model = model_template(network, side)
    model['edges'] = [remap(e, names) for e in bundle['model']['edges']]
    for key in ('case_extension', 'reported_fit'):
        model[key] = remap(bundle['model'][key], names)
    indicators = {names[n['id']]: deepcopy(n['indicator']) for n in bundle['model']['nodes']}
    for node in model['nodes']:
        node['indicator'] = indicators[node['id']]
    converted = deepcopy(bundle)
    converted.update(id=bundle['id'] + '-property-comparison', model=model, mapping=side)
    for key in ('scenarios', 'training_ranges', 'extension'):
        if key in converted:
            converted[key] = remap(converted[key], names)
    converted_config = remap(config, names)
    new = analyze(direct_jobs(converted), converted_config)
    new_check = verify(new)
    old = analyze(direct_jobs(bundle), config)
    old_check = verify(old)
    require(new_check['status'] == old_check['status'] == 'passed', '依赖分析核验失败')
    # Compare all numeric node-ranking fields, not ordering/tie-breaking IDs.
    lookup = {(r['id'], r['fraction']): r for r in new['jobs'][0]['nodes_analysis']['rankings']}
    differences = []
    for row in old['jobs'][0]['nodes_analysis']['rankings']:
        target = lookup[names[row['id']], row['fraction']]
        for key, value in row.items():
            if key not in ('rank',) and type(value) in (int, float):
                require(type(target.get(key)) in (int, float), '依赖分析数值字段缺失：' + key)
                differences.append(abs(value - target[key]))
    maximum = max(differences, default=0)
    require(maximum <= config['tolerance'], '节点依赖响应与原假设不一致')
    write_bundle(output / 'inputs', {'source_report.json': dumps(selected), 'mapping.json': dumps(review),
        'input.json': dumps(converted), 'config.json': dumps(converted_config), 'old_to_new_nodes.json': dumps(names)})
    write_bundle(output / 'new-analysis', outputs(new, new_check))
    write_bundle(output / 'original-analysis', outputs(old, old_check))
    summary = dict(status='passed', capability_states=len(network['nodes']), dependencies=len(network['edges']),
        same_physical_capability_scope=True, same_task_scope=True, same_reviewed_topology=True,
        numeric_node_ranking_fields_compared=len(differences), max_numeric_node_ranking_difference=maximum,
        new_verification=new_check, original_verification=old_check,
        scope='same frozen synthetic FDNA equations and numerical settings; no refit, no fault probability or recovery scheduling',
        approval='new explicit synthetic equivalence review; pending draft retained separately')
    write_bundle(output / 'summary', {'comparison.json': dumps(summary)})
    print(dumps(summary), flush=True)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment-dir', type=Path, required=True)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--reference-input', type=Path, required=True)
    parser.add_argument('--reference-config', type=Path, required=True)
    args = parser.parse_args()
    run(args.experiment_dir, args.source_dir, args.reference_input, args.reference_config)

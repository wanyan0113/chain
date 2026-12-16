"""Build qualified flat facts from a frozen member reference and compare.

Reference roles/capabilities are used to prepare the experimental facts and
withheld answer key. The new runtime sees physical equipment attributes only.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
import hashlib
from pathlib import Path
import shutil

from design.capability_identity import capability_binding, load_capability_ontology
from design.knowledge import knowledge_context
from design.owl_scene import reason_scene, scene_uri
from design.vocabulary import ARTIFACT_TYPES, KW
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from task_flow.contracts import require
from task_flow.physical_candidates import candidate_id
from task_flow.flat_native_input import VERSION
from task_flow.planning_input import run, verify
from task_flow.physical_scoped_migration import compare_chains, compare_scores
from .property_case_common import read, load_source, compare_communication, reference_named_team

ROOT = Path(__file__).resolve().parents[1]
PREFIXES = dict(insight='sensor', coordination='processor', manifestation='effector')


def flat_field(prefix, field):
    return field if field.startswith(prefix + '_') else prefix + '_' + field


def prepare_case(source, policy, *, max_network_nodes, max_reference_combinations):
    scene = source['scene']; groups = defaultdict(list)
    for row in scene['artifacts']: groups[row['attributes']['physical_id']].append(row)
    functional, original_caps = {}, {}
    with knowledge_context(scene) as (prepared, _):
        ontology = load_capability_ontology(); old_owl = reason_scene(prepared, ontology)
        for row in scene['artifacts']:
            caps = sorted({o for s, p, o in old_owl['facts'] if s == str(scene_uri('artifact', row['id'])) and p == str(KW.hasCapability)})
            original_caps[row['id']] = caps
            roles = {r for cap in caps for r in ARTIFACT_TYPES if capability_binding(r, cap, ontology=ontology)['status'] == 'mapped'}
            require(len(roles) <= 1, '参考条目跨多个功能类别，需另行设计事实转换')
            for role in roles:
                key = row['attributes']['physical_id'], role
                require(key not in functional, '一台装备存在多个同类功能条目，当前单值扁平协议不合并')
                functional[key] = row
    projections = {role: dict(fields={field: flat_field(prefix, field) for field in policy['component_fields']},
                              enabled_field=prefix + '_enabled') for role, prefix in PREFIXES.items()}
    equipment, answers = [], {}
    for pid, members in groups.items():
        public = {}
        for field in policy['public_fields']:
            values = [m['attributes'].get(field) for m in members]
            require(len({digest(v) for v in values}) == 1, '公共属性冲突：' + pid + '/' + field)
            public[field] = deepcopy(values[0])
        attrs = dict(public)
        for role, projection in projections.items():
            member = functional.get((pid, role))
            attrs[projection['enabled_field']] = member['available'] if member else None
            for normal, qualified in projection['fields'].items():
                attrs[qualified] = deepcopy(member['attributes'].get(normal)) if member else None
            if member:
                answers[candidate_id(pid, role)] = dict(original_id=member['id'], physical_id=pid, role=role,
                    capabilities=original_caps[member['id']])
        resource_fields = ('capacity', 'consumable', 'inventory', 'cooldown_s')
        require(len({digest({k: m[k] for k in resource_fields}) for m in members}) == 1, '物理资源声明冲突')
        equipment.append(dict(id=pid, attributes=attrs, available=True, source_refs=sorted({r for m in members for r in m['source_refs']}),
            blocking_issue_ids=[], **{k: deepcopy(members[0][k]) for k in resource_fields}))
    knowledge = deepcopy(scene['knowledge'])
    knowledge['ontology_files'].append('flat-declared-work-v1.ttl')
    knowledge['fact_mappings_file'] = 'flat-declared-work-v1.facts.json'
    physical = dict(format_version='physical-candidate-input-1.0', knowledge=knowledge, equipment=equipment,
        tasks=[{k: deepcopy(v) for k, v in t.items() if k != 'start_s'} for t in scene['tasks']], source_refs=['qualified-flat-property-experiment'])
    template = {k: deepcopy(v) for k, v in scene.items() if k not in ('artifacts', 'ontology_relations', 'knowledge', 'tasks')}
    by_old = {v['original_id']: dict(v, alias=a) for a, v in answers.items()}
    links = []
    for link in scene['links']:
        if link['from'] not in by_old or link['to'] not in by_old: continue
        left, right = by_old[link['from']], by_old[link['to']]
        links.append(dict(deepcopy(link), **{'from': left['physical_id'], 'to': right['physical_id'], 'from_role': left['role'], 'to_role': right['role']}))
    template['links'] = links
    contexts = {}
    for context in scene['contexts']:
        pid = next(m['attributes']['physical_id'] for m in scene['artifacts'] if m['id'] == context['artifact'])
        key = context['task'], pid
        value = dict(deepcopy(context), artifact=pid)
        require(key not in contexts or contexts[key] == value, '同装备任务上下文有差异，不能无损合并')
        contexts[key] = value
    template['contexts'] = list(contexts.values())
    for group in template['resource_groups']:
        physical_members = {next(m['attributes']['physical_id'] for m in scene['artifacts'] if m['id'] == name) for name in group['artifacts']}
        require(set(group['artifacts']) == {m['id'] for p in physical_members for m in groups[p]}, '资源组仅覆盖部分功能，不自动扩大范围')
        group['artifacts'] = sorted(physical_members)
    config = deepcopy(source['config']); metrics = []
    for row in config['execution']['member_metrics']:
        if row['artifact'] in by_old: metrics.append(dict(deepcopy(row), artifact=by_old[row['artifact']]['physical_id']))
    require(len({(r['artifact'], r['activity'], r.get('task'), r.get('step_instance_id')) for r in metrics}) == len(metrics), '同装备同活动指标重复，不能静默合并')
    config['execution']['member_metrics'] = metrics
    data = dict(format_version=VERSION, physical_input=physical, attribute_projections=projections, scene=template,
        jobs=deepcopy(source['jobs']), mapping=deepcopy(source['mapping']), config=config,
        task_starts={t['id']: t['start_s'] for t in scene['tasks']}, max_network_nodes=max_network_nodes,
        max_reference_combinations=max_reference_combinations, metrics=None)
    return data, answers, original_caps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--scope-policy', type=Path, required=True)
    parser.add_argument('--component-reference', type=Path, required=True)
    parser.add_argument('--max-network-nodes', type=int, required=True)
    parser.add_argument('--max-reference-combinations', type=int, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args(); out = args.output_dir
    require(not out.exists(), '请使用全新目录，保留原案例和成功对照')
    source = load_source(args.source_dir)
    data, answers, old_caps = prepare_case(source, read(args.scope_policy), max_network_nodes=args.max_network_nodes,
        max_reference_combinations=args.max_reference_combinations)
    snapshots = [p for p in args.source_dir.rglob('*') if p.is_file()]
    hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in snapshots}
    shutil.copytree(args.source_dir, out / 'original-backup')
    wrapper = dict(format_version='planning-input-1.0', input_mode='equipment_only', operation='optimization', data=data)
    write_bundle(out / 'input', {'input.json': dumps(wrapper), 'web_data.json': dumps(data)})
    write_bundle(out / 'reference-only', {'expected_members.json': dumps(answers), 'original_input_hashes.json': dumps(hashes)})
    print('Running qualified flat OWL, native chains and scoring', flush=True)
    result = run(wrapper); audit = verify(result); engine = result['engine_report']
    write_bundle(out / 'new', {'report.json': dumps(result), 'verification.json': dumps(audit),
        'team_report.json': dumps(engine['team_report']), 'team_optimization.json': dumps(engine['optimization_report'])})
    flat_team = reference_named_team(engine['team_report'], answers)
    flat_opt = deepcopy(engine['optimization_report']); flat_opt['source_report'] = flat_team
    baseline = read(args.component_reference / 'original-reference/team_report.json')
    baseline_opt = read(args.component_reference / 'original-reference/team_optimization.json')
    component = read(args.component_reference / 'new/team_report.json')
    component_truth = read(args.component_reference / 'reference-only/expected_members.json')
    for a in component['input_snapshot']['scene']['artifacts']:
        a['attributes']['source_component_id'] = component_truth[a['attributes']['source_component_id']]['original_id']
    component_opt = read(args.component_reference / 'new/team_optimization.json'); component_opt['source_report'] = component
    chains, scores = compare_chains(flat_team, baseline), compare_scores(flat_opt, baseline_opt)
    comm = compare_communication(flat_team, baseline)
    component_chains = compare_chains(flat_team, component); component_scores = compare_scores(flat_opt, component_opt)
    new_facts = engine['candidate_report']['owl_reasoning']['facts']
    expected_union = defaultdict(set)
    for row in source['scene']['artifacts']: expected_union[row['attributes']['physical_id']].update(old_caps[row['id']])
    capabilities = []
    for pid, caps in expected_union.items():
        actual = sorted({o for s, p, o in new_facts if s == str(scene_uri('artifact', pid)) and p == str(KW.hasCapability)})
        capabilities.append(dict(physical_id=pid, expected=sorted(caps), actual=actual, same=actual == sorted(caps)))
    unchanged = all(hashlib.sha256(Path(p).read_bytes()).hexdigest() == sha for p, sha in hashes.items())
    summary = dict(status='compared', same_capabilities=all(r['same'] for r in capabilities), capability_comparison=capabilities,
        equipment=len(data['physical_input']['equipment']), generated_role_candidates=len(engine['role_entries']), source_unchanged=unchanged,
        chain_comparison=chains, score_comparison=scores, communication_comparison=comm,
        component_chain_comparison=component_chains, component_score_comparison=component_scores,
        reference_kind='frozen previous real original-member and component runs; not new reference executions',
        scope='three-task fifteen-equipment qualified flat input; not formal 15-task acceptance')
    write_bundle(out / 'comparison', {'comparison.json': dumps(summary)})
    require(unchanged, '原输入发生变化')
    print(dumps(dict(same_capabilities=summary['same_capabilities'], same_chains=chains['same_chain_set'],
        same_networks=chains['same_feasible_network_set'], max_score_difference=scores['max_chain_score_difference'],
        same_selected=scores['same_selected_component_chains'], same_communication=comm['same_communication'],
        same_component_chains=component_chains['same_chain_set'], max_component_score_difference=component_scores['max_chain_score_difference'])), flush=True)


if __name__ == '__main__': main()

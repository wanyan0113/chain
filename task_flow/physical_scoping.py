"""Lossless scoped equipment draft; legacy roles never become capability proof."""
import argparse
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from design.knowledge import read_knowledge_json
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from .contracts import require
from .physical_intake_audit import example as intake_example, run as intake

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'physical-scoping-request-1.0'
RESOURCES = ('capacity', 'consumable', 'inventory', 'cooldown_s')


def example():
    return dict(format_version=VERSION, source=intake_example(),
                policy=read_knowledge_json((ROOT/'data/physical_candidates/fifteen_scope/policy.json').read_text(encoding='utf8')))


def validate_policy(policy):
    require(isinstance(policy, dict) and set(policy) == {
        'format_version', 'policy_id', 'public_fields', 'component_fields', 'resource_fields',
        'physical_availability', 'legacy_availability', 'capability_policy', 'source_refs', 'basis'}
        and policy['format_version'] == 'physical-scope-policy-1.0', '作用域策略字段或版本错误')
    for key in ('public_fields', 'component_fields', 'resource_fields', 'source_refs'):
        values = policy[key]
        require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)
                and len(values) == len(set(values)), '作用域字段或来源必须为不重复的文本数组')
    require(policy['source_refs'] and isinstance(policy['basis'], str) and policy['basis'].strip()
            and isinstance(policy['policy_id'], str) and policy['policy_id'].strip(), '作用域策略缺少依据')
    require(set(policy['resource_fields']) == set(RESOURCES), '物理资源字段须完整且明确')
    public, local = set(policy['public_fields']), set(policy['component_fields'])
    require(not public & local and 'physical_id' not in public | local, '字段不能同时属于多个作用域；物理身份由专用映射提供')
    require(policy['physical_availability'] == 'unassigned' and policy['legacy_availability'] == 'component_enabled_only'
            and policy['capability_policy'] == 'legacy_role_is_trace_only_not_capability_evidence', '本步不得从旧角色推定物理健康或能力')


def validate_document(document):
    require(isinstance(document, dict) and set(document) == {
        'format_version', 'source_sha256', 'scoping_policy', 'equipment', 'role_to_physical',
        'legacy_order', 'component_links', 'activity_metrics', 'preserved_scene', 'preserved_config', 'jobs', 'mapping'}
        and document.get('format_version') == 'physical-scoped-input-draft-1.0', '未知作用域输入字段或版本')
    digest(document)
    validate_policy(document['scoping_policy'])
    public = set(document['scoping_policy']['public_fields'])
    local = set(document['scoping_policy']['component_fields'])
    equipment_ids, components = set(), set()
    for equipment in document['equipment']:
        require(isinstance(equipment, dict) and set(equipment) == {
            'id', 'attributes', 'physical_available', 'physical_state_source_refs', 'resources', 'components', 'source_refs'}, '未知装备作用域字段')
        pid = equipment['id']
        require(isinstance(pid, str) and pid.strip() and pid not in equipment_ids, '物理装备身份重复或无效')
        equipment_ids.add(pid)
        require(set(equipment['attributes']) <= public, '装备公共层包含未经登记的字段')
        require(equipment['physical_available'] is None, '本步物理可用状态必须待登记，不接受隐式批准')
        resources = equipment['resources']
        require(set(resources) == set(RESOURCES) and type(resources['capacity']) is int and resources['capacity'] >= 1
                and type(resources['inventory']) is int and resources['inventory'] >= 0
                and type(resources['consumable']) is bool
                and type(resources['cooldown_s']) in (int, float) and resources['cooldown_s'] >= 0, '物理资源无效')
        require(isinstance(equipment['components'], list) and equipment['components'], '装备缺少组件')
        for component in equipment['components']:
            require(isinstance(component, dict) and set(component) == {
                'id', 'source_entry', 'enabled', 'attributes', 'capability_evidence_status', 'legacy_metadata'}, '未知组件字段，能力须经后续推理证明')
            cid = component['id']
            require(isinstance(cid, str) and cid.strip() and cid not in components, '组件身份重复或无效')
            components.add(cid)
            require(set(component['attributes']) <= local, '组件层包含未经登记或公共作用域字段')
            require(type(component['enabled']) is bool, '组件启用状态须明确')
            require(component['capability_evidence_status'] == 'not_reinferred', '旧角色不是新能力证据')
            require(component['source_entry'] == cid and component['legacy_metadata']['id'] == cid, '组件来源身份不一致')
    require(set(document['role_to_physical']) == components, '角色来源映射必须恰好覆盖组件')
    for equipment in document['equipment']:
        require(all(document['role_to_physical'][c['id']] == equipment['id'] for c in equipment['components']), '组件物理归属不一致')
    for link in document['component_links']:
        require(link['from'] in components and link['to'] in components, '组件关系存在悬空端点')
    for metric in document['activity_metrics']:
        require(metric['artifact'] in components, '活动指标引用未知组件')
    return document


def component_view(document, component_id):
    """For inspection, not a role generator or executable planner adapter."""
    validate_document(document)
    for equipment in document['equipment']:
        for component in equipment['components']:
            if component['id'] != component_id:
                continue
            return dict(physical_id=equipment['id'], component_id=component_id,
                        attributes={**deepcopy(equipment['attributes']), **deepcopy(component['attributes']), 'physical_id': equipment['id']},
                        component_enabled=component['enabled'], physical_available=equipment['physical_available'],
                        availability_status='disabled_component' if not component['enabled'] else 'unknown_physical_state',
                        capability_evidence_status=component['capability_evidence_status'])
    require(False, '未知组件：' + component_id)


def reconstruct_legacy(document):
    """Reconstruct input values only; this is NOT a migrated executable scene."""
    validate_document(document)
    records = {}
    for equipment in document['equipment']:
        for component in equipment['components']:
            row = deepcopy(component['legacy_metadata'])
            row.update(attributes={**deepcopy(equipment['attributes']), **deepcopy(component['attributes']), 'physical_id': equipment['id']},
                       available=component['enabled'], **deepcopy(equipment['resources']))
            records[component['id']] = row
    require(set(document['legacy_order']) == set(records) and len(document['legacy_order']) == len(records), '来源条目顺序重复或不完整')
    scene = deepcopy(document['preserved_scene'])
    scene.update(artifacts=[records[cid] for cid in document['legacy_order']],
                 links=deepcopy(document['component_links']))
    config = deepcopy(document['preserved_config'])
    config['execution']['member_metrics'] = deepcopy(document['activity_metrics'])
    return dict(format_version='physical-migration-intake-1.0', scene=scene,
                config=config, jobs=deepcopy(document['jobs']), mapping=deepcopy(document['mapping']))


def run(payload):
    require(isinstance(payload, dict) and set(payload) == {'format_version', 'source', 'policy'}
            and payload['format_version'] == VERSION, '作用域请求字段或版本错误')
    digest(payload)
    policy = payload['policy']
    validate_policy(policy)
    source = payload['source']
    audit = intake(source)
    require(not audit['unresolved_role_entries'], '存在未声明物理身份，不能生成唯一装备草稿')
    require(not audit['resource_differences'] or all(d['field'] in ('available', 'blocking_issue_ids') for d in audit['resource_differences']),
            '物理资源取值不一致，须先审查，不能自动取最大值或相加')
    scene = source['scene']
    observed = set().union(*(r['attributes'] for r in scene['artifacts'])) - {'physical_id'}
    declared = set(policy['public_fields']) | set(policy['component_fields'])
    require(observed == declared, '字段作用域必须恰好覆盖原属性；新增或未登记字段须显式审查')
    groups = defaultdict(list)
    for row in scene['artifacts']:
        groups[row['attributes']['physical_id']].append(row)
    equipment = []
    for pid, rows in sorted(groups.items()):
        shared = {}
        for field in policy['public_fields']:
            presence = [field in row['attributes'] for row in rows]
            require(all(presence) or not any(presence), '公共属性缺失不一致：'+pid+'/'+field)
            if not any(presence):
                continue
            values = [row['attributes'][field] for row in rows]
            require(len({digest(v) for v in values}) == 1, '公共属性不一致：'+pid+'/'+field)
            shared[field] = deepcopy(values[0])
        components = []
        for row in rows:
            components.append(dict(id=row['id'], source_entry=row['id'], enabled=row['available'],
                                   attributes={k: deepcopy(v) for k, v in row['attributes'].items() if k in policy['component_fields']},
                                   capability_evidence_status='not_reinferred',
                                   legacy_metadata={k: deepcopy(v) for k, v in row.items() if k not in ('attributes', 'available', *RESOURCES)}))
        equipment.append(dict(id=pid, attributes=shared, physical_available=None,
                              physical_state_source_refs=[], resources={k: deepcopy(rows[0][k]) for k in RESOURCES},
                              components=components,
                              source_refs=sorted({ref for row in rows for ref in row['source_refs']})))
    preserved_config = deepcopy(source['config'])
    metrics = preserved_config['execution'].pop('member_metrics')
    document = dict(format_version='physical-scoped-input-draft-1.0', source_sha256=digest(source),
                    scoping_policy=deepcopy(policy), equipment=equipment,
                    role_to_physical=deepcopy(audit['role_to_physical']), legacy_order=[r['id'] for r in scene['artifacts']],
                    component_links=deepcopy(scene['links']), activity_metrics=metrics,
                    preserved_scene={k: deepcopy(v) for k, v in scene.items() if k not in ('artifacts', 'links')},
                    preserved_config=preserved_config, jobs=deepcopy(source['jobs']), mapping=deepcopy(source['mapping']))
    restored = reconstruct_legacy(document)
    require(restored == source, '作用域拆分未能完整还原原始输入')
    result = dict(format_version='physical-scoping-report-1.0', status='scoped_draft', executable=False,
                  input_snapshot=deepcopy(payload), scoped_input=document,
                  summary=dict(equipment=len(equipment), components=len(scene['artifacts']),
                               public_fields=len(policy['public_fields']), component_fields=len(policy['component_fields']),
                               disabled_components=sum(not r['available'] for r in scene['artifacts']),
                               unassigned_physical_states=len(equipment), links_preserved=len(scene['links']),
                               metrics_preserved=len(metrics)),
                  comparison=dict(input_values_roundtrip='passed', candidate_comparison='not_run', optimization_comparison='not_run'),
                  blockers=['physical_availability_unassigned', 'component_OWL_evidence_not_reinferred',
                            'scoped_business_and_relation_adapter_pending', 'primary_standby_migration_pending'])
    result['result_sha256'] = digest(result)
    return result


def verify(result):
    require(digest({k:v for k,v in result.items() if k!='result_sha256'}) == result['result_sha256'], '作用域报告摘要不一致')
    original = result['input_snapshot']['source']
    require(reconstruct_legacy(result['scoped_input']) == original, '重建输入与原输入不一致')
    require(run(result['input_snapshot']) == result, '作用域策略与输出不一致')
    return dict(status='passed', input_roundtrip=True, semantic_approval=False,
                owl_reinference='not_run', executable_migration=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output_dir.exists(), '请使用新的输出目录')
    payload = example() if args.input is None else read_knowledge_json(args.input.read_text(encoding='utf8'))
    result = run(payload)
    check = verify(result)
    write_bundle(args.output_dir, {'request.json': dumps(payload), 'report.json': dumps(result),
                                 'scoped_input.json': dumps(result['scoped_input']), 'verification.json': dumps(check)})
    print(dumps(dict(status=result['status'], summary=result['summary'], verification=check)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

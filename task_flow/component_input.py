"""Role-free component input, adapted before native planning starts.

Components are separate OWL subjects. Resource ownership stays with equipment.
The original flat-equipment and declared-member APIs remain unchanged.
"""
from collections import defaultdict
from copy import deepcopy

from jsonschema import Draft202012Validator

from design.engine import validate_document
from design.vocabulary import ARTIFACT_TYPES
from fdna.structure import digest
from .contracts import require
from .physical_candidates import SCHEMA as FLAT_SCHEMA, infer, verify as verify_candidates
from .physical_chains import compile_input, resource_audit
from .physical_optimization import validate as validate_quality, quality_registry, selected_resource_audit
from .team_execution import prepare_execution
from .team_feasibility import run_teams
from .team_verify import verify_teams
from .team_optimization import run_team_optimization
from .team_optimization_verify import verify_team_optimization

VERSION = 'component-planning-input-1.0'
PHYSICAL_VERSION = 'component-equipment-input-1.0'
SCHEMA = deepcopy(FLAT_SCHEMA)
SCHEMA['properties']['format_version'] = dict(const=PHYSICAL_VERSION)
_equipment = SCHEMA['properties']['equipment']['items']
_component = dict(type='object', additionalProperties=False,
    required=['id', 'attributes', 'available', 'source_refs', 'blocking_issue_ids'],
    properties={k: deepcopy(_equipment['properties'][k]) for k in
                ('id', 'attributes', 'available', 'source_refs', 'blocking_issue_ids', 'ontology_types')})
_equipment['required'].append('components')
_equipment['properties']['components'] = dict(type='array', minItems=1, maxItems=100, items=_component)
# Types apply to components explicitly, never implicitly through their platform.
_equipment['properties'].pop('ontology_types')


def expand(data):
    """Normalize OWL subjects without merging facts from sibling components."""
    require(isinstance(data, dict) and data.get('format_version') == VERSION, '组件入口格式或版本错误')
    normalized = deepcopy(data)
    normalized['format_version'] = 'physical-optimization-input-1.0'
    validate_quality(normalized)
    chain = normalized['chain_input']
    fields = {'format_version', 'physical_input', 'jobs', 'mapping', 'config', 'artifact_rules',
              'task_starts', 'physical_links', 'policies', 'weights', 'source_refs'}
    require(isinstance(chain, dict) and set(chain) == fields and chain['format_version'] == 'physical-chain-input-1.0',
        '组件成链配置字段或版本错误')
    raw = chain['physical_input']
    errors = sorted(Draft202012Validator(SCHEMA).iter_errors(raw), key=lambda e: str(list(e.path)))
    require(not errors, '组件装备输入无效：' + '；'.join(e.message for e in errors[:3]))
    digest(data)
    owners, devices, units = {}, {}, []
    reserved = {'role', 'ontology_types', 'physical_id', 'source_component_id', 'physical_proven_capabilities'}
    for equipment in raw['equipment']:
        pid = equipment['id']
        require(pid not in devices, '物理装备ID重复：' + pid)
        devices[pid] = equipment
        require(not reserved.intersection(equipment['attributes']), '装备公共属性包含保留字段')
        for component in equipment['components']:
            cid = component['id']
            require(cid not in owners, '组件ID须在本次输入中唯一：' + cid)
            require(not reserved.intersection(component['attributes']), '组件属性包含保留字段')
            require(not set(component.get('ontology_types', [])).intersection(map(str, ARTIFACT_TYPES.values())),
                '组件不得预先断言规划角色类型')
            require(not set(equipment['attributes']).intersection(component['attributes']), '公共属性与组件属性不能覆盖同名字段')
            owners[cid] = pid
            unit = {k: deepcopy(equipment[k]) for k in ('capacity', 'consumable', 'inventory', 'cooldown_s')}
            unit.update(id=cid, attributes={**deepcopy(equipment['attributes']), **deepcopy(component['attributes'])},
                available=equipment['available'] and component['available'],
                source_refs=list(dict.fromkeys(equipment['source_refs'] + component['source_refs'])),
                blocking_issue_ids=list(dict.fromkeys(equipment['blocking_issue_ids'] + component['blocking_issue_ids'])))
            if 'ontology_types' in component:
                unit['ontology_types'] = deepcopy(component['ontology_types'])
            units.append(unit)
    flat = deepcopy(raw)
    flat.update(format_version='physical-candidate-input-1.0', equipment=units)
    chain['physical_input'] = flat
    # Input communication is declared at platform scope. Expand only these
    # explicit declarations, including explicit internal handoffs.
    children = defaultdict(list)
    for cid, pid in owners.items():
        children[pid].append(cid)
    links = []
    seen = set()
    for row in chain['physical_links']:
        a, b = row['from'], row['to']
        require(a in devices and b in devices and (a, b) not in seen, '物理通信端点未知或重复')
        seen.add((a, b))
        for left in children[a]:
            for right in children[b]:
                links.append(dict(deepcopy(row), **{'from': left, 'to': right}))
    chain['physical_links'] = links
    for row in chain['config']['execution']['member_metrics']:
        require(row['artifact'] in owners, '活动指标必须引用组件ID，不按装备或角色名称猜测')
    # Quality profiles already name actual physical equipment and need no
    # expansion; the quality registry runs only after physical IDs are restored.
    return normalized, owners


def compile_components(data, *, candidate_report=None):
    normalized, owners = expand(data)
    compiled, trace, evidence = compile_input(normalized['chain_input'], candidate_report=candidate_report)
    scene = compiled['scene']
    bindings = {}
    for artifact in scene['artifacts']:
        cid = artifact['attributes']['physical_id']
        artifact['attributes'].update(physical_id=owners[cid], source_component_id=cid)
        bindings[artifact['id']] = dict(component_id=cid, physical_id=owners[cid])
    # All native resource checks see the real physical IDs from their first call.
    validate_document(scene)
    prepare_execution(scene, compiled['config'])
    trace['role_to_physical'] = {n: v['physical_id'] for n, v in bindings.items()}
    trace['role_to_component'] = {n: v['component_id'] for n, v in bindings.items()}
    for row in trace['link_sources']:
        for side in ('from', 'to'):
            cid = row['physical_' + side]
            row['component_' + side] = cid
            row['physical_' + side] = owners[cid]
    for row in trace['diagnostics']:
        cid = row['physical_id']
        row.update(component_id=cid, physical_id=owners[cid])
    return compiled, trace, evidence


def preview(data, evidence):
    _, owners = expand(data)
    rows = deepcopy(evidence['role_entries'])
    for row in rows:
        cid = row['physical_id']
        row.update(component_id=cid, physical_id=owners[cid])
        row['attributes'].update(physical_id=owners[cid], source_component_id=cid)
    return rows


def run(data, operation):
    require(operation in ('preview', 'chains', 'optimization'), '未知组件入口操作')
    normalized, owners = expand(data)
    evidence = infer(normalized['chain_input']['physical_input'])
    result = dict(format_version='component-planning-report-1.0', input_snapshot=deepcopy(data),
        operation=operation, candidate_report=evidence, role_entries=preview(data, evidence),
        component_to_physical=owners, evidence_scope='normalized_component_subjects_not_separate_physical_equipment',
        status='draft', compiled_input=None, identity_trace=None, team_report=None,
        optimization_report=None, registry=None, quality_diagnostics=[])
    if operation != 'preview':
        compiled, trace, _ = compile_components(data, candidate_report=evidence)
        result.update(compiled_input=compiled, identity_trace=trace)
        if trace['diagnostics']:
            result['status'] = 'blocked_missing_execution_inputs'
        else:
            team = run_teams(**compiled)
            require(verify_teams(team)['status'] == 'passed', '组件成链独立核验失败')
            resource_audit(team)
            result.update(team_report=team, status=team['status'])
            if operation == 'optimization':
                registry, diagnostics = quality_registry(team, data['quality_policy'])
                optimized = run_team_optimization(team, registry, weights=data['weights'], max_network_nodes=data['max_network_nodes'])
                audit = verify_team_optimization(optimized, max_reference_combinations=data['max_reference_combinations'])
                require(audit['status'] == 'passed', '组件评分与选网独立核验失败')
                selected_resource_audit(optimized)
                result.update(optimization_report=optimized, registry=registry, quality_diagnostics=diagnostics, status=optimized['status'])
    result['result_sha256'] = digest(result)
    return result


def verify(result):
    require(result.get('format_version') == 'component-planning-report-1.0' and
        result.get('result_sha256') == digest({k: v for k, v in result.items() if k != 'result_sha256'}), '组件报告版本或摘要错误')
    data, op = result['input_snapshot'], result['operation']
    require(op in ('preview', 'chains', 'optimization'), '未知组件入口操作')
    normalized, owners = expand(data)
    require(result['component_to_physical'] == owners and
        result['evidence_scope'] == 'normalized_component_subjects_not_separate_physical_equipment', '组件推理主体映射不一致')
    evidence = result['candidate_report']
    require(evidence['input_snapshot'] == normalized['chain_input']['physical_input'], '组件推理输入不一致')
    require(result['role_entries'] == preview(data, evidence), '组件候选归属不一致')
    team, optimized = result['team_report'], result['optimization_report']
    if op == 'preview':
        verify_candidates(evidence)  # Fresh HermiT replay, never a historical passed flag.
        require(result['status'] == 'draft' and all(result[k] is None for k in
            ('compiled_input', 'identity_trace', 'team_report', 'optimization_report', 'registry'))
            and not result['quality_diagnostics'], '预览不得包含规划或评分结果')
        return dict(status='passed', scope='fresh_component_OWL_replay')
    # compile_input independently replays this evidence before using it.
    compiled, trace, _ = compile_components(data, candidate_report=evidence)
    require(result['compiled_input'] == compiled and result['identity_trace'] == trace, '组件映射、指标或物理归属不一致')
    if trace['diagnostics']:
        require(team is None and optimized is None and result['registry'] is None and not result['quality_diagnostics']
            and result['status'] == 'blocked_missing_execution_inputs', '缺失组件指标时不得发布规划结果')
        return dict(status='passed', scope='blocked_component_execution_inputs')
    require(team is not None and team['input_snapshot'] == compiled, '原生规划输入与组件编译结果不一致')
    audit = verify_teams(team)
    require(audit['status'] == 'passed', '组件成链核验失败')
    resource_audit(team)
    if op == 'optimization':
        registry, diagnostics = quality_registry(team, data['quality_policy'])
        require(result['registry'] == registry and result['quality_diagnostics'] == diagnostics and optimized is not None
            and optimized['source_report'] == team and optimized['registry'] == registry
            and optimized['weights'] == data['weights']
            and optimized['search_scene']['policies']['max_network_search_nodes'] == data['max_network_nodes'], '组件评分来源或配置不一致')
        audit = verify_team_optimization(optimized, max_reference_combinations=data['max_reference_combinations'])
        require(audit['status'] == 'passed' and result['status'] == optimized['status'], '组件选网核验失败')
        selected_resource_audit(optimized)
    else:
        require(optimized is None and result['registry'] is None and not result['quality_diagnostics'] and result['status'] == team['status'], '成链操作不得包含评分结果')
    return dict(status='passed', scope='component_binding_native_checks_and_physical_resources', engine=audit)


def example():
    """Development example only; real runs always consume caller configuration."""
    from workflow_tools.physical_optimization_demo import inputs
    data = inputs()
    data['format_version'] = VERSION
    raw = data['chain_input']['physical_input']
    raw['format_version'] = PHYSICAL_VERSION
    owners = {}
    for equipment in raw['equipment']:
        attributes = equipment.pop('attributes')
        equipment['attributes'] = {k: v for k, v in attributes.items()
            if not k.startswith('can_') and not k.startswith('level_')}
        equipment['components'] = []
        for flag, role in (('can_observe', 'observe'), ('can_decide', 'decide'), ('can_act', 'act')):
            if not attributes.get(flag):
                continue
            cid = equipment['id'] + '-' + role
            owners[equipment['id'], role] = cid
            local = {flag: True}
            if 'level_' + role in attributes:
                local['level_' + role] = deepcopy(attributes['level_' + role])
            equipment['components'].append(dict(id=cid, attributes=local, available=True,
                source_refs=deepcopy(equipment['source_refs']), blocking_issue_ids=[]))
        if not equipment['components']:
            equipment['components'].append(dict(id=equipment['id'] + '-unknown', attributes={}, available=True,
                source_refs=deepcopy(equipment['source_refs']), blocking_issue_ids=[]))
    for metric in data['chain_input']['config']['execution']['member_metrics']:
        metric['artifact'] = owners[metric['artifact'], metric['activity']]
    return data

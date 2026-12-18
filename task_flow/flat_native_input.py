"""Qualified flat facts -> OWL capabilities -> functional planning views.

Attribute projections select facts for already inferred roles, never grant roles.
There are no input components or predeclared equipment/member assignments.
"""
from collections import defaultdict
from copy import deepcopy

from design.capability_identity import capability_binding, load_capability_ontology
from design.engine import validate_document
from design.knowledge import knowledge_context
from design.owl_scene import scene_uri
from design.plans import PHYSICAL_RESOURCE_MODE
from design.sequences import ACTIVITY_ROLES
from design.vocabulary import ARTIFACT_TYPES, CAPABILITY_TYPES, KW
from fdna.structure import digest
from .contracts import require
from .physical_candidates import infer, verify as verify_candidates, validate_input, candidate_id, physical_scene
from .physical_chains import resource_audit
from .physical_scoped_migration import retain_rejection_sample
from .team_contracts import prepare
from .team_execution import prepare_execution
from .team_feasibility import run_teams
from .team_verify import verify_teams
from .team_optimization import run_team_optimization
from .team_optimization_verify import verify_team_optimization

VERSION = 'flat-native-input-1.0'
REPORT = 'flat-native-report-1.0'
RESERVED = {'physical_id', 'source_component_id', 'physical_proven_capabilities', 'ontology_capabilities', 'role', 'ontology_types'}


def validate(data):
    fields = {'format_version', 'physical_input', 'attribute_projections', 'scene', 'jobs', 'mapping', 'config',
              'task_starts', 'max_network_nodes', 'max_reference_combinations', 'metrics'}
    require(isinstance(data, dict) and set(data) == fields and data['format_version'] == VERSION, '扁平原生输入字段或版本错误')
    digest(data)
    raw = validate_input(data['physical_input'])
    for row in raw['equipment']:
        require(not RESERVED.intersection(row['attributes']), '扁平装备属性包含保留身份或角色字段')
        require(not set(row.get('ontology_types', [])).intersection(map(str, ARTIFACT_TYPES.values())), '扁平装备不得预先断言规划角色')
    for key, limit in [('max_network_nodes', 1000000), ('max_reference_combinations', 100000)]:
        require(type(data[key]) is int and 1 <= data[key] <= limit, '扁平搜索预算无效：' + key)
    require(isinstance(data['task_starts'], dict) and set(data['task_starts']) == {t['id'] for t in raw['tasks']}
            and all(type(v) in (int, float) and v >= 0 for v in data['task_starts'].values()), '须显式登记全部任务起始时间')
    projections = data['attribute_projections']
    require(isinstance(projections, dict) and projections and set(projections) <= set(ARTIFACT_TYPES), '属性投影须使用已支持的规范功能类别')
    for view in projections.values():
        require(isinstance(view, dict) and set(view) == {'fields', 'enabled_field'} and isinstance(view['fields'], dict), '属性投影格式错误')
        require(isinstance(view['enabled_field'], str) and view['enabled_field'] and
                all(isinstance(a, str) and a and isinstance(b, str) and b for a, b in view['fields'].items()), '属性投影字段无效')
        require(not RESERVED.intersection(view['fields']), '属性投影不得覆盖身份或能力证据')
    scene = data['scene']
    require(isinstance(scene, dict) and not {'artifacts', 'ontology_relations', 'knowledge', 'tasks'}.intersection(scene), '场景不得预填成员或覆盖推理知识')
    require(all(k in scene for k in ('links', 'contexts', 'resource_groups', 'policies', 'weights')), '原生场景缺少显式关系或策略')
    require(data['metrics'] is None or isinstance(data['metrics'], dict), '评分登记须为对象或null')
    prepare(data['mapping'], data['config'])
    execution = data['config'].get('execution')
    require(execution is not None and not execution['relay_metrics'] and not execution['routing']['routes']
            and not execution.get('local_handoffs'), '扁平原生首版仅支持显式直连与既定直接时延')
    devices = {e['id'] for e in raw['equipment']}
    for row in scene['links']:
        require(row['from'] in devices and row['to'] in devices, '通信引用未知物理装备')
        require(row.get('from_role') in ARTIFACT_TYPES and row.get('to_role') in ARTIFACT_TYPES, '通信须显式限定两端功能类别')
    for row in execution['member_metrics']:
        require(row['artifact'] in devices, '活动指标须引用物理装备')
    return raw


def inferred_role_views(raw, evidence):
    """Only derive role identities/capabilities; no metric or resource allocation."""
    result = []
    with knowledge_context(physical_scene(raw)):
        graph = load_capability_ontology()
        for unit in raw['equipment']:
            pid = unit['id']
            capabilities = sorted({o for s, p, o in evidence['owl_reasoning']['facts']
                if s == str(scene_uri('artifact', pid)) and p == str(KW.hasCapability)})
            by_role = defaultdict(list)
            for cap in capabilities:
                roles = [r for r in CAPABILITY_TYPES if capability_binding(r, cap, ontology=graph)['status'] == 'mapped']
                require(len(roles) == 1, '能力须有唯一规范角色映射：' + cap)
                by_role[roles[0]].append(cap)
            for role, caps in sorted(by_role.items()):
                result.append((unit, role, caps))
    return result


def compile_input(data, evidence):
    return _compile_input(data,evidence)


def _compile_input(data,evidence,*,capability_check=None):
    raw = validate(data)
    require(evidence['input_snapshot'] == raw, '扁平能力证据未绑定当前输入')
    (verify_candidates if capability_check is None else capability_check)(evidence)
    aliases, bindings = defaultdict(list), {}
    artifacts, relations = [], []
    for unit, role, caps in inferred_role_views(raw, evidence):
        pid = unit['id']
        require(role in data['attribute_projections'], '已推得能力缺少属性投影：' + role)
        projection = data['attribute_projections'][role]
        enabled = unit['attributes'].get(projection['enabled_field'])
        require(type(enabled) is bool, '已推得功能缺少启用设置：' + pid + '/' + role)
        require(all(field in unit['attributes'] for field in projection['fields'].values()), '功能业务属性缺失，不自动补值')
        alias = candidate_id(pid, role)
        aliases[pid].append(alias); bindings[alias] = dict(physical_id=pid, role=role)
        artifact = deepcopy(unit)
        artifact.update(id=alias, role=role, ontology_types=[str(ARTIFACT_TYPES[role])], metrics=None, available=unit['available'] and enabled)
        artifact['attributes'].update({a: deepcopy(unit['attributes'][b]) for a, b in projection['fields'].items()})
        # Compatibility identity of a generated functional view, not input hardware.
        artifact['attributes'].update(physical_id=pid, source_component_id=alias, physical_proven_capabilities=caps)
        artifacts.append(artifact)
        relations.extend(dict(subject=dict(kind='artifact', id=alias), predicate=str(KW.hasCapability),
            object=dict(kind='capability', id=cap), source_refs=['flat-equipment-HermiT:' + evidence['result_sha256']],
            blocking_issue_ids=[]) for cap in caps)
    require(artifacts, '没有可证明能力的装备，不能进入原生规划')
    scene = deepcopy(data['scene']); devices = {e['id'] for e in raw['equipment']}
    require(all(row['artifact'] in devices for row in scene['contexts']), '上下文引用未知装备')
    scene['contexts'] = [dict(deepcopy(row), artifact=a) for row in scene['contexts'] for a in aliases[row['artifact']]]
    links = []
    for row in scene['links']:
        a, b = candidate_id(row['from'], row['from_role']), candidate_id(row['to'], row['to_role'])
        if a in bindings and b in bindings:
            link = {k: deepcopy(v) for k, v in row.items() if k not in ('from_role', 'to_role')}
            link.update({'from': a, 'to': b}); links.append(link)
    scene['links'] = links
    groups = []
    for group in scene['resource_groups']:
        require(all(p in devices for p in group['artifacts']), '资源组引用未知装备')
        members = [a for p in group['artifacts'] for a in aliases[p]]
        if members: groups.append(dict(deepcopy(group), artifacts=members))
    scene.update(artifacts=artifacts, ontology_relations=relations, resource_groups=groups,
        knowledge=deepcopy(raw['knowledge']), tasks=[dict(deepcopy(t), start_s=data['task_starts'][t['id']]) for t in raw['tasks']])
    require(scene['policies'].get('physical_resource_mode', PHYSICAL_RESOURCE_MODE) == PHYSICAL_RESOURCE_MODE, '物理资源策略冲突')
    scene['policies'].update(physical_resource_mode=PHYSICAL_RESOURCE_MODE, role_capability_projection='physical_evidence_v1', reuse_identity_scope='component')
    config = deepcopy(data['config'])
    from .equipment_activity_metrics import map_legacy_rows
    config['execution']['member_metrics'] = map_legacy_rows(config['execution']['member_metrics'], bindings)
    validate_document(scene); prepare_execution(scene, config)
    return dict(jobs=deepcopy(data['jobs']), scene=scene, mapping=deepcopy(data['mapping']), config=config), bindings


def presentation(compiled, bindings):
    rows = [dict(id=a['id'], role=a['role'], physical_id=a['attributes']['physical_id'], available=a['available']) for a in compiled['scene']['artifacts']]
    trace = dict(role_to_physical={a: b['physical_id'] for a, b in bindings.items()}, diagnostics=[])
    return rows, trace


def run(data, operation):
    require(operation in ('preview', 'chains', 'optimization'), '未知扁平原生操作')
    evidence = infer(validate(data)); compiled, bindings = compile_input(data, evidence)
    rows, trace = presentation(compiled, bindings)
    result = dict(format_version=REPORT, input_snapshot=deepcopy(data), operation=operation, candidate_report=evidence,
        role_entries=rows, compiled_input=compiled, identity_trace=trace, team_report=None, optimization_report=None, status='draft', quality_diagnostics=[])
    if operation != 'preview':
        team = run_teams(**compiled); retain_rejection_sample(team)
        require(verify_teams(team)['status'] == 'passed', '扁平构链核验失败'); resource_audit(team)
        result.update(team_report=team, status=team['status'])
        if operation == 'optimization':
            require(compiled['config'].get('organization_mode') == 'primary_standby' or data['metrics'] is not None, '互补组队需显式评分登记')
            optimized = run_team_optimization(team, data['metrics'], max_network_nodes=data['max_network_nodes'])
            require(verify_team_optimization(optimized, max_reference_combinations=data['max_reference_combinations'])['status'] == 'passed', '扁平选网核验失败')
            result.update(optimization_report=optimized, status=optimized['status'])
    result['result_sha256'] = digest(result)
    return result


def verify(result):
    require(result.get('format_version') == REPORT and result['result_sha256'] == digest({k: v for k, v in result.items() if k != 'result_sha256'}), '扁平报告版本或摘要错误')
    data = result['input_snapshot']; compiled, bindings = compile_input(data, result['candidate_report'])
    rows, trace = presentation(compiled, bindings)
    require(result['compiled_input'] == compiled and result['role_entries'] == rows and result['identity_trace'] == trace
            and not result['quality_diagnostics'], '扁平属性投影或物理归属不一致')
    from .equipment_activity_metrics_verify import verify_flat_business_data
    verify_flat_business_data(data, result['candidate_report'], compiled, bindings)
    team, optimized, op = result['team_report'], result['optimization_report'], result['operation']
    require(op in ('preview', 'chains', 'optimization'), '未知扁平操作')
    if op == 'preview':
        require(team is None and optimized is None and result['status'] == 'draft', '预览不能包含规划结果')
        return dict(status='passed', scope='flat_fresh_OWL_and_qualified_attribute_projection')
    require(team is not None and team['input_snapshot'] == compiled, '扁平原生规划输入不一致')
    audit = verify_teams(team); require(audit['status'] == 'passed', '扁平构链独立核验失败'); resource_audit(team)
    if op == 'optimization':
        require(optimized is not None and optimized['source_report'] == team and optimized['weights'] == compiled['scene']['weights']
                and optimized['search_scene']['policies']['max_network_search_nodes'] == data['max_network_nodes'], '扁平评分来源或配置不一致')
        if data['metrics'] is not None: require(optimized['registry'] == data['metrics'], '扁平评分登记不一致')
        audit = verify_team_optimization(optimized, max_reference_combinations=data['max_reference_combinations'])
        require(audit['status'] == 'passed' and result['status'] == optimized['status'], '扁平选网独立核验失败')
    else: require(optimized is None and result['status'] == team['status'], '仅构链不能包含选网结果')
    return dict(status='passed', scope='flat_OWL_native_planning_scoring_resources', engine=audit)

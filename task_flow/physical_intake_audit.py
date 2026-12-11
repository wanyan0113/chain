"""Read-only legacy-to-physical migration intake; never guesses merged facts.

This records review work, not an executable migrated scene or OWL proof.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

from rdflib import BNode, OWL, RDFS
from design.capability_identity import load_capability_ontology
from design.engine import validate_document
from design.knowledge import knowledge_context, read_knowledge_json
from design.vocabulary import ARTIFACT_TYPES, KW
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from .contracts import require

VERSION = 'physical-migration-intake-1.0'
ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'formation_generator/selected_small_case/declared_work_inputs'


def example():
    payload = dict(format_version=VERSION, **{
        name: read_knowledge_json((BASE / (name + '.json')).read_text(encoding='utf8'))
        for name in ('scene', 'jobs', 'mapping', 'config')})
    payload['jobs'] = [dict(task_id=j['task_id'],
                            catalog=read_knowledge_json((BASE / j['catalog_file']).read_text(encoding='utf8')),
                            request=read_knowledge_json((BASE / j['request_file']).read_text(encoding='utf8')))
                       for j in payload['jobs']['jobs']]
    return payload


def observations(rows, key, *, attributes=False):
    result = []
    for row in sorted(rows, key=lambda r: r['id']):
        source = row['attributes'] if attributes else row
        value = dict(role_entry=row['id'], present=key in source)
        if key in source:
            value['value'] = deepcopy(source[key])
        result.append(value)
    return result


def agrees(values):
    return len({digest({k: v for k, v in row.items() if k != 'role_entry'}) for row in values}) == 1


def role_gates(graph):
    """Find explicit role-class terms in capability-granting class expressions.

    Descriptive RDF inspection, not a completeness claim about OWL entailment.
    """
    roles = set(ARTIFACT_TYPES.values())
    result = []
    for cls, restriction in graph.subject_objects(RDFS.subClassOf):
        if graph.value(restriction, OWL.onProperty) != KW.hasCapability:
            continue
        capability = graph.value(restriction, OWL.hasValue)
        if capability is None:
            continue
        pending = list(graph.objects(cls, OWL.equivalentClass))
        seen, found = set(), set()
        while pending:
            term = pending.pop()
            if term in seen:
                continue
            seen.add(term)
            if term in roles:
                found.add(str(term))
            if isinstance(term, BNode):
                pending.extend(graph.objects(term))
        if found:
            result.append(dict(class_uri=str(cls), capability_uri=str(capability),
                               role_classes=sorted(found)))
    return sorted(result, key=lambda r: (r['class_uri'], r['capability_uri']))


def run(payload):
    require(isinstance(payload, dict) and set(payload) == {'format_version', 'scene', 'jobs', 'mapping', 'config'}
            and payload['format_version'] == VERSION, '迁移检查输入字段或版本错误')
    digest(payload)
    scene = deepcopy(payload['scene'])
    validate_document(scene)
    require(isinstance(payload['config'], dict) and isinstance(payload['mapping'], dict)
            and isinstance(payload['jobs'], list), '配置、环节映射或任务规划输入无效')
    rows = scene['artifacts']
    require(len({r['id'] for r in rows}) == len(rows), '角色条目ID重复，不能建立来源映射')
    groups, unresolved, owners = defaultdict(list), [], {}
    for row in rows:
        pid = row['attributes'].get('physical_id')
        if pid is None or pid == '':
            unresolved.append(row['id'])
            continue
        require(isinstance(pid, str) and bool(pid.strip()), '物理身份必须是明确的非空文本')
        groups[pid].append(row)
        owners[row['id']] = pid
    equipment, differences, resource_differences = [], [], []
    for pid, aliases in sorted(groups.items()):
        common = {}
        keys = sorted(set().union(*(r['attributes'] for r in aliases)) - {'physical_id'})
        for key in keys:
            values = observations(aliases, key, attributes=True)
            if agrees(values):
                common[key] = deepcopy(values[0]['value'])
            else:
                differences.append(dict(physical_id=pid, field=key, observations=values,
                                        resolution='pending_scope_review'))
        for key in ('available', 'capacity', 'consumable', 'inventory', 'cooldown_s', 'blocking_issue_ids'):
            values = observations(aliases, key)
            if not agrees(values):
                resource_differences.append(dict(physical_id=pid, field=key, observations=values))
        equipment.append(dict(physical_id=pid, role_entries=sorted(r['id'] for r in aliases),
                              matching_attributes_unapproved=common))
    link_groups, unresolved_links = defaultdict(list), []
    for link in scene.get('links', []):
        if link['from'] not in owners or link['to'] not in owners:
            unresolved_links.append(deepcopy(link))
        else:
            link_groups[(owners[link['from']], owners[link['to']])].append(deepcopy(link))
    links = []
    for (a, b), values in sorted(link_groups.items()):
        signatures = {digest({k: v for k, v in r.items() if k not in ('from', 'to', 'source_refs')}) for r in values}
        links.append(dict(physical_from=a, physical_to=b, role_links=values,
                          values_differ=len(signatures) > 1, resolution='pending_relation_and_latency_review'))
    execution = payload['config'].get('execution', {})
    metric_rows = []
    for metric in execution.get('member_metrics', []):
        metric_rows.append(dict(physical_id=owners.get(metric['artifact']), role_metric=deepcopy(metric),
                                resolution='preserve_activity_scope_pending_review'))
    with knowledge_context(scene) as (_, knowledge):
        gates = role_gates(load_capability_ontology())
    topics = [
        dict(code='ATTRIBUTE_SCOPE_REVIEW', count=len(differences),
             reason='差异可能属于角色／能力作用域；不取最大值、不任选一条、不将真/假或目标类型直接合并。'),
        dict(code='RESOURCE_SCOPE_REVIEW', count=len(resource_differences),
             reason='明确物理容量、库存、冷却和可用状态；共同身份不等于旧资源组可直接替换。'),
        dict(code='ONTOLOGY_ROLE_GATE_REVIEW', count=len(gates),
             reason='发现能力赋予公理显式引用角色类；需审查物理主体与能力组件建模并重新运行OWL推理。'),
        dict(code='LINK_SCOPE_REVIEW', count=len(links),
             reason='角色间通信/控制不自动扩大到同装备的所有角色；内部和外部交接时延须明确登记。'),
        dict(code='EXECUTION_AND_QUALITY_REVIEW', count=len(metric_rows),
             reason='保留逐活动指标及来源，不把能力等级或SE当作精度；需显式登记质量比较口径。'),
        dict(code='PLANNER_POLICY_REVIEW',
             organization_mode=payload['config'].get('organization_mode', 'capability_complementary'),
             article_table10=scene.get('policies', {}).get('article_table10', False),
             reason='新入口当前仅适配能力互补与显式直连；主备用、表10、上下文与其他约束须逐项对照。')]
    result = dict(format_version='physical-migration-intake-report-1.0', status='review_required',
                  executable=False, migrated_input=None, comparison_status='not_run',
                  input_snapshot=deepcopy(payload), input_sha256=digest(payload), knowledge=knowledge,
                  summary=dict(role_entries=len(rows), physical_equipment=len(groups),
                               unresolved_identity=len(unresolved), attribute_differences=len(differences),
                               resource_differences=len(resource_differences),
                               physical_link_pairs=len(links), differing_link_pairs=sum(r['values_differ'] for r in links),
                               role_gated_capability_axioms=len(gates)),
                  role_to_physical=owners, unresolved_role_entries=unresolved,
                  equipment=equipment, attribute_differences=differences, resource_differences=resource_differences,
                  links=links, unresolved_links=unresolved_links, activity_metrics=metric_rows,
                  role_gated_axioms=gates, review_topics=topics,
                  preserved_scene_sections={key: deepcopy(scene.get(key)) for key in
                                            ('contexts', 'resource_groups', 'dependencies', 'ontology_relations')},
                  limitations='仅做静态迁移检查；未推理新能力、未生成新候选、未重算分数或主备用方案。相同字段值也尚未批准为物理属性。')
    result['result_sha256'] = digest(result)
    return result


def verify(result):
    # Replay consistency only, not an independent semantic approval or reasoner.
    require(digest({k: v for k, v in result.items() if k != 'result_sha256'}) == result['result_sha256'], '迁移检查摘要不一致')
    require(run(result['input_snapshot']) == result, '输入重放与迁移检查记录不一致')
    return dict(status='passed', method='static_intake_replay', semantic_approval=False,
                candidate_comparison='not_run', optimization_comparison='not_run')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output_dir.exists(), '输出目录已存在，请使用新目录')
    payload = example() if args.input is None else read_knowledge_json(args.input.read_text(encoding='utf8'))
    result = run(payload)
    audit = verify(result)
    review = dict(status='pending', source_report_sha256=result['result_sha256'],
                  topics=[dict(topic=t, decision=None, reviewer=None, source_refs=[]) for t in result['review_topics']],
                  attribute_decisions=[dict(physical_id=d['physical_id'], field=d['field'],
                                            observations=d['observations'], proposed_scope=None,
                                            decision=None, reviewer=None, source_refs=[])
                                       for d in result['attribute_differences']],
                  resource_decisions=[dict(observation=d, decision=None, reviewer=None, source_refs=[])
                                      for d in result['resource_differences']],
                  link_decisions=[dict(physical_from=d['physical_from'], physical_to=d['physical_to'],
                                       decision=None, reviewer=None, source_refs=[]) for d in result['links']])
    write_bundle(args.output_dir, {'input.json': dumps(payload), 'report.json': dumps(result),
                                 'verification.json': dumps(audit), 'review_template.json': dumps(review)})
    print(dumps(dict(status=result['status'], summary=result['summary'], verification=audit)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

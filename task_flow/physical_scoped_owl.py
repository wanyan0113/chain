"""Actual scoped HermiT capability evidence; no executable migration claim."""
import argparse
from copy import deepcopy
from pathlib import Path

from rdflib import Graph, Namespace, RDF, RDFS, URIRef, Literal, OWL
from rdflib.compare import to_isomorphic
from adapters.owl_infer import infer_owl
from design.capability_identity import load_capability_ontology
from design.knowledge import knowledge_context, read_knowledge_json
from design.owl_scene import build_scene_graph, reason_scene, scene_uri
from design.vocabulary import KW, ARTIFACT_TYPES
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from .contracts import require
from .physical_scoping import example as scope_example, run as scope_run, validate_document

P = Namespace('urn:physical-scope:owl-v1:')
CAPABILITIES = sorted('urn:declared-work:demo-v1:' + name for name in
                      ('AirObserve', 'SurfaceObserve', 'Dispatch', 'AirAct', 'SurfaceAct'))
VERSION = 'physical-scoped-owl-request-1.0'


def example():
    return dict(format_version=VERSION, scope_request=scope_example())


def build_graph(scoped):
    validate_document(scoped)
    source = scoped['preserved_scene']
    require(not source.get('ontology_relations'), '本步不适配旧显式对象关系，避免将旧角色能力断言当成新属性推理')
    knowledge = deepcopy(source['knowledge'])
    require(knowledge['ontology_files'] == ['declared-work-demo-v1.ttl']
            and knowledge['fact_mappings_file'] == 'declared-work-demo-v1.facts.json', '本步仅适配十五案例已声明的原属性知识')
    knowledge['ontology_files'].append('physical-scoped-capabilities-v1.ttl')
    components = []
    for equipment in scoped['equipment']:
        for component in equipment['components']:
            components.append(dict(id=component['id'],
                attributes={**deepcopy(equipment['attributes']), **deepcopy(component['attributes'])},
                ontology_types=[str(P.CapabilityComponent)],
                source_refs=deepcopy(component['legacy_metadata']['source_refs']),
                blocking_issue_ids=deepcopy(component['legacy_metadata']['blocking_issue_ids'])))
    document = dict(knowledge=knowledge, tasks=deepcopy(source['tasks']), artifacts=components)
    with knowledge_context(document) as (prepared, metadata):
        projection = []
        graph, subjects = build_scene_graph(prepared, load_capability_ontology(), projection_evidence=projection)
    for equipment in scoped['equipment']:
        node = scene_uri('physical', equipment['id'])
        graph.add((node, RDF.type, OWL.NamedIndividual))
        graph.add((node, RDF.type, KW.Artifact))
        graph.add((node, RDFS.label, Literal(equipment['id'])))
        subjects[str(node)] = dict(kind='physical', id=equipment['id'])
        for component in equipment['components']:
            graph.add((node, P.hasComponent, scene_uri('artifact', component['id'])))
    # A trace label must never act as a type assertion or direct capability fact.
    for subject, info in subjects.items():
        if info['kind'] not in ('artifact', 'physical'):
            continue
        require(not any((URIRef(subject), RDF.type, role) in graph for role in ARTIFACT_TYPES.values()), '新输入不得预设角色类型')
        require(not any(graph.objects(URIRef(subject), KW.hasCapability))
                and not any(graph.objects(URIRef(subject), P.componentProvides)), '新能力必须由推理产生，不接受预先断言')
    return graph, subjects, projection, metadata


def infer(scoped):
    graph, subjects, projection, metadata = build_graph(scoped)
    queries = sorted(set(subjects) | {str(n) for n in graph.subjects(RDF.type, OWL.NamedIndividual)})
    owl = infer_owl(graph, queries, list(map(str, (KW.hasCapability, KW.requiresCapability,
                                                 P.componentProvides, P.exposesCapability))))
    require(owl['status'] == 'passed', '组件OWL推理未通过，不回退为普通规则：' + str(owl.get('reason', owl['status'])))
    owl.update(input_graph_digest=str(to_isomorphic(graph).graph_digest()), data_projection=projection, subjects=subjects)
    return owl, metadata


def capabilities(owl, kind, identifier):
    subject = str(scene_uri(kind, identifier))
    # Query the actual materialized chain property on physical subjects. The
    # adapter need not duplicate every entailed superproperty as an RDF triple.
    predicate = P.exposesCapability if kind == 'physical' else KW.hasCapability
    return sorted({o for s, p, o in owl['facts'] if s == subject and p == str(predicate) and o in CAPABILITIES})


def task_requirements(owl, tasks):
    return {t['id']: sorted({o for s,p,o in owl['facts']
                            if s == str(scene_uri('task', t['id'])) and p == str(KW.requiresCapability)}) for t in tasks}


def run(payload):
    require(isinstance(payload, dict) and set(payload) == {'format_version', 'scope_request'}
            and payload['format_version'] == VERSION, '组件OWL请求字段或版本错误')
    scoped_report = scope_run(payload['scope_request'])
    scoped = scoped_report['scoped_input']
    owl, knowledge = infer(scoped)
    original = payload['scope_request']['source']['scene']
    with knowledge_context(original) as (prepared, old_knowledge):
        legacy = reason_scene(prepared, load_capability_ontology())
    components, equipment_rows, differences = [], [], []
    facts = set(map(tuple, owl['facts']))
    for equipment in scoped['equipment']:
        support = {cap: [] for cap in CAPABILITIES}
        for component in equipment['components']:
            cid = component['id']
            proven = capabilities(owl, 'artifact', cid)
            old = capabilities(legacy, 'artifact', cid)
            unknown = [r['mapping'] for r in owl['data_projection'] if r['owner'] == cid and r['kind'] == 'artifact'
                       and r['required'] and r['status'] == 'unknown']
            for cap in proven:
                support[cap].append(cid)
                require((str(scene_uri('artifact', cid)), str(P.componentProvides), cap) in facts, '组件能力缺少本轮组件公理证据')
            row = dict(component_id=cid, physical_id=equipment['id'], proven_capabilities=proven,
                       unproven_capabilities=sorted(set(CAPABILITIES)-set(proven)),
                       legacy_proven_capabilities=old, added=sorted(set(proven)-set(old)), removed=sorted(set(old)-set(proven)),
                       component_enabled=component['enabled'], physical_available=equipment['physical_available'],
                       unknown_required_inputs=unknown,
                       eligibility_status='disabled_component' if not component['enabled'] else 'physical_state_unassigned')
            components.append(row)
            if row['added'] or row['removed']:
                differences.append(dict(component_id=cid, added=row['added'], removed=row['removed']))
        support = {cap: sorted(ids) for cap, ids in support.items() if ids}
        physical_proven = capabilities(owl, 'physical', equipment['id'])
        require(physical_proven == sorted(support), '物理装备能力与组件支撑证据不一致')
        for cap in physical_proven:
            require((str(scene_uri('physical', equipment['id'])), str(P.exposesCapability), cap) in facts, '装备能力未通过组件关系链推得')
        equipment_rows.append(dict(physical_id=equipment['id'], proven_capabilities=physical_proven,
                                   supporting_components=support, physical_available=equipment['physical_available'],
                                   availability_status='unassigned'))
    new_tasks = task_requirements(owl, original['tasks'])
    old_tasks = task_requirements(legacy, original['tasks'])
    result = dict(format_version='physical-scoped-owl-report-1.0', status='evidence_computed', executable=False,
                  input_snapshot=deepcopy(payload), scoped_report=scoped_report,
                  knowledge=knowledge, owl_reasoning=owl, legacy_knowledge=old_knowledge, legacy_owl_reasoning=legacy,
                  comparison_scope=CAPABILITIES, components=components, equipment=equipment_rows,
                  task_requirements=new_tasks,
                  comparison=dict(component_differences=differences, same_component_capabilities=not differences,
                                  same_task_requirements=new_tasks == old_tasks, legacy_task_requirements=old_tasks,
                                  candidate_comparison='not_run', optimization_comparison='not_run'),
                  summary=dict(equipment=len(equipment_rows), components=len(components),
                               component_capability_pairs=sum(len(r['proven_capabilities']) for r in components),
                               equipment_capability_pairs=sum(len(r['proven_capabilities']) for r in equipment_rows),
                               component_differences=len(differences),
                               unknown_component_inputs=sum(bool(r['unknown_required_inputs']) for r in components),
                               disabled_components=sum(not r['component_enabled'] for r in components)),
                  semantics=dict(roles_used_as_input=False, direct_capability_assertions=False,
                                 ability_not_availability=True, unproven_is_not_absent=True,
                                 formula_origin='explicit synthetic component rules; not empirical validation'),
                  blockers=['physical_availability_unassigned', 'scoped_screening_and_relations_pending', 'primary_standby_adapter_pending'])
    result['result_sha256'] = digest(result)
    return result


def verify(result):
    require(digest({k:v for k,v in result.items() if k!='result_sha256'}) == result['result_sha256'], '组件OWL报告摘要不一致')
    require(run(result['input_snapshot']) == result, '实际OWL重放与能力记录不一致')
    return dict(status='passed', method='fresh_scoped_and_legacy_HermiT_replay',
                semantic_approval=False, candidate_comparison='not_run', optimization_comparison='not_run')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output_dir.exists(), '请使用新输出目录')
    payload = example() if args.input is None else read_knowledge_json(args.input.read_text(encoding='utf8'))
    result = run(payload)
    check = verify(result)
    graph, _, _, _ = build_graph(result['scoped_report']['scoped_input'])
    write_bundle(args.output_dir, {'report.json': dumps(result), 'verification.json': dumps(check),
                                 'request.json': dumps(payload), 'reasoning_input.ttl': graph.serialize(format='turtle')})
    print(dumps(dict(summary=result['summary'], comparison=result['comparison'], verification=check)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

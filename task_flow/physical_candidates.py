"""Stage 4 / step 1: unique equipment -> OWL evidence -> role candidate DRAFT.

This is intentionally not an executable scene adapter. Business screening,
communication, execution metrics and the optimizer stay behind their old gates.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from rdflib import RDF, RDFS, URIRef
from rdflib.namespace import OWL

from design.capability_identity import load_capability_ontology, capability_binding
from design.knowledge import knowledge_context
from design.owl_scene import reason_scene, scene_uri, task_requirements
from design.vocabulary import KW, ARTIFACT_TYPES, CAPABILITY_TYPES
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle, csv_text
from .contracts import require

VERSION='physical-candidate-input-1.0'
TEXT=dict(type='string',minLength=1,pattern=r'^\S(?:.*\S)?$')
REFS=dict(type='array',minItems=1,uniqueItems=True,items=TEXT)
URI=dict(type='string',pattern=r'^[A-Za-z][A-Za-z0-9+.-]*:')
SCHEMA=dict(type='object',additionalProperties=False,
    required=['format_version','knowledge','tasks','equipment','source_refs'],properties=dict(
    format_version=dict(const=VERSION),source_refs=REFS,
    knowledge=dict(type='object',additionalProperties=False,required=['ontology_files','source_refs'],properties=dict(
        ontology_files=dict(type='array',uniqueItems=True,items=TEXT),fact_mappings_file=TEXT,source_refs=REFS)),
    tasks=dict(type='array',minItems=1,maxItems=50,items=dict(type='object',additionalProperties=False,
        required=['id','target','attributes','source_refs','blocking_issue_ids'],properties=dict(
        id=TEXT,target=TEXT,attributes=dict(type='object'),source_refs=REFS,
        ontology_types=dict(type='array',uniqueItems=True,items=URI),target_ontology_types=dict(type='array',uniqueItems=True,items=URI),
        blocking_issue_ids=dict(type='array',uniqueItems=True,items=TEXT)))),
    equipment=dict(type='array',minItems=1,maxItems=100,items=dict(type='object',additionalProperties=False,
        required=['id','attributes','available','capacity','consumable','inventory','cooldown_s','source_refs','blocking_issue_ids'],properties=dict(
        id=TEXT,attributes=dict(type='object'),available=dict(type='boolean'),capacity=dict(type='integer',minimum=1),
        consumable=dict(type='boolean'),inventory=dict(type='integer',minimum=0),cooldown_s=dict(type='number',minimum=0),source_refs=REFS,
        ontology_types=dict(type='array',uniqueItems=True,items=URI),blocking_issue_ids=dict(type='array',uniqueItems=True,items=TEXT))))))


def validate_input(document):
    errors=sorted(Draft202012Validator(SCHEMA).iter_errors(document),key=lambda e:str(list(e.path)))
    require(not errors,'唯一物理装备输入无效：'+'；'.join(e.message for e in errors[:3]))
    digest(document)  # Reject nonfinite JSON values, including nested attributes.
    for collection in ('tasks','equipment'):
        ids=[r['id'] for r in document[collection]]
        require(len(ids)==len(set(ids)),collection+'中的身份重复')
    for e in document['equipment']:
        attrs=e['attributes']
        require('role' not in attrs and 'ontology_types' not in attrs,'角色和本体类型不能藏在attributes中')
        require('physical_id' not in attrs or attrs['physical_id']==e['id'],'物理装备id与attributes.physical_id冲突')
    return deepcopy(document)


def candidate_id(physical,role):
    return 'role-candidate-'+digest([physical,role])[:24]


def ontology_audit(graph):
    """Descriptive audit only; actual consistency is always checked by HermiT."""
    disjoint=[]
    for a,b in graph.subject_objects(OWL.disjointWith):disjoint.append([str(a),str(b)])
    for item in graph.subjects(RDF.type,OWL.AllDisjointClasses):
        members=graph.value(item,OWL.members)
        if members is not None:disjoint.append(sorted(str(c) for c in graph.items(members)))
    return dict(role_classes={r:str(c) for r,c in ARTIFACT_TYPES.items()},
        named_role_parents={r:sorted(str(c) for c in graph.objects(cls,RDFS.subClassOf) if isinstance(c,URIRef)) for r,cls in ARTIFACT_TYPES.items()},
        declared_disjoint_groups=sorted(disjoint),
        hasCapability_domain=sorted(map(str,graph.objects(KW.hasCapability,RDFS.domain))),
        hasCapability_range=sorted(map(str,graph.objects(KW.hasCapability,RDFS.range))),
        role_assignment_policy='role belongs to generated assignment; physical subjects receive no guessed role assertions')


def infer(document):
    raw=validate_input(document)
    scene=physical_scene(raw)
    with knowledge_context(scene) as (prepared,knowledge):
        graph=load_capability_ontology();audit=ontology_audit(graph)
        owl=reason_scene(prepared,graph)  # Never falls back to ordinary rules.
        return _project(raw,prepared,knowledge,graph,owl,audit)


def physical_scene(raw):
    # Physical individuals enter HermiT as generic equipment, not three role probes.
    scene=dict(knowledge=raw['knowledge'],tasks=deepcopy(raw['tasks']),artifacts=[])
    for equipment in raw['equipment']:
        item=deepcopy(equipment)
        item['ontology_types']=sorted(set(item.get('ontology_types',[]))|{str(KW.Artifact)})
        item['attributes']['physical_id']=item['id']
        scene['artifacts'].append(item)
    return scene


def _project(raw,scene,knowledge,graph,owl,audit):
    requirements={};diagnostics=[];entries={};assignments=[];coverage=[]
    evidence_hash=digest(owl)
    facts={tuple(f) for f in owl['facts']}
    projected=owl.get('data_projection',[])
    for task in raw['tasks']:
        req=task_requirements(task,owl);requirements[task['id']]=req
        if not any(req['required_capabilities'].values()):
            diagnostics.append(dict(code='NO_PROVEN_TASK_REQUIREMENTS',task=task['id']))
    for equipment in raw['equipment']:
        p=equipment['id'];subject=str(scene_uri('artifact',p))
        capabilities=sorted(o for s,predicate,o in facts if s==subject and predicate==str(KW.hasCapability))
        required_missing=[r['mapping'] for r in projected if r['kind']=='artifact' and r['owner']==p and r['required'] and r['status']=='unknown']
        for task in raw['tasks']:
            req=requirements[task['id']]
            for role,caps in req['required_capabilities'].items():
                if not caps:continue
                matched=sorted(set(caps)&set(capabilities))
                missing=sorted(set(caps)-set(capabilities))
                blocks=list(equipment['blocking_issue_ids'])+list(task['blocking_issue_ids'])
                if not equipment['available']:blocks.append('equipment_unavailable')
                if required_missing:blocks.append('required_ontology_input_unknown')
                if req['projection_issues']:blocks.append('required_task_ontology_input_unknown')
                status='blocked' if blocks else 'capability_evidence_only' if matched else 'unproven'
                coverage.append(dict(task=task['id'],physical_id=p,role=role,required_capabilities=caps,
                    proven_capabilities=matched,unproven_capabilities=missing,status=status,blocking_reasons=blocks))
                if not matched or blocks:continue
                for cap in matched:
                    roles=[r for r in CAPABILITY_TYPES if capability_binding(r,cap,ontology=graph)['status']=='mapped']
                    require(roles==[role],'能力类别不能确定唯一角色，禁止按名称决定角色：'+cap)
                cid=candidate_id(p,role)
                entry=entries.setdefault(cid,dict(id=cid,role=role,physical_id=p,attributes={**deepcopy(equipment['attributes']),'physical_id':p},
                    available=equipment['available'],capacity=equipment['capacity'],consumable=equipment['consumable'],
                    inventory=equipment['inventory'],cooldown_s=equipment['cooldown_s'],
                    ontology_types=[str(ARTIFACT_TYPES[role])],proven_capabilities=[],task_references=[],source_refs=equipment['source_refs'],
                    input_physical_subject=subject,status='draft_requires_business_screening'))
                entry['proven_capabilities']=sorted(set(entry['proven_capabilities'])|set(matched))
                ref=dict(task=task['id'],required_capabilities=caps,matched_capabilities=matched,unproven_capabilities=missing)
                entry['task_references'].append(ref)
                assignments.append(dict(task=task['id'],candidate_id=cid,physical_id=p,role=role,
                    matched_capabilities=matched,covers_all_role_requirements=not missing,
                    evidence_facts=[[subject,str(KW.hasCapability),c] for c in matched],
                    owl_evidence_sha256=evidence_hash,status='capability_evidence_only',business_checks='not_run'))
    for entry in entries.values():entry['task_references'].sort(key=lambda r:r['task'])
    resources=[]
    for equipment in raw['equipment']:
        ids=sorted(n for n,e in entries.items() if e['physical_id']==equipment['id'])
        if ids:resources.append(dict(id='physical-capacity-'+digest(equipment['id'])[:24],physical_id=equipment['id'],artifacts=ids,
            capacity=equipment['capacity'],consumable=equipment['consumable'],inventory=equipment['inventory'],
            semantics='shared physical capacity, not one extra capacity per role',
            execution_adapter_status='pending; consumable/cooldown accounting must also use physical identity'))
    result=dict(format_version='physical-role-candidate-draft-1.0',status='draft',planner_ready=False,
        input_snapshot=raw,input_sha256=digest(raw),knowledge=knowledge,ontology_audit=audit,owl_reasoning=owl,
        requirements=requirements,role_entries=sorted(entries.values(),key=lambda r:r['id']),assignments=assignments,
        capability_coverage=coverage,physical_resource_proposals=resources,diagnostics=diagnostics,
        policies=dict(automatic_role_seeding=False,capability_from_actual_owl_facts=True,
            missing_capability='unproven, not proof of absence',business_screening='not_run',
            chain_generation='not_run',optimization='not_run',legacy_input_unchanged=True))
    result['result_sha256']=digest(result)
    return result


def _independent_reasoning(snapshot):
    """Compute the replay from raw inputs alone, before the candidate report exists."""
    raw = validate_input(snapshot)
    with knowledge_context(physical_scene(raw)) as (document, knowledge):
        graph = load_capability_ontology()
        audit = ontology_audit(graph)
        return digest(raw), knowledge, audit, reason_scene(document, graph)


def verify(result):
    """Independent input-graph rebuild and HermiT replay; never trusts report facts."""
    return _verify(result)


def _verify(result, *, replay=None):
    require(result.get('format_version')=='physical-role-candidate-draft-1.0','未知角色候选草稿版本')
    require(digest({k:v for k,v in result.items() if k!='result_sha256'})==result['result_sha256'],'候选报告摘要不一致')
    raw=validate_input(result['input_snapshot'])
    require(result['input_sha256']==digest(raw),'物理输入摘要不一致')
    with knowledge_context(physical_scene(raw)) as (document,knowledge):
        graph=load_capability_ontology();audit=ontology_audit(graph)
        if replay is None:
            fresh=reason_scene(document,graph)
        else:
            input_hash, replay_knowledge, replay_audit, fresh = replay.result()
            require(input_hash == digest(raw), 'independent reasoning input changed')
            require(replay_knowledge == knowledge and replay_audit == audit,
                    'independent knowledge or ontology changed during inference')
        require(result['knowledge']==knowledge and result['ontology_audit']==audit,'知识快照或角色公理核验不一致')
        require(result['owl_reasoning']==fresh,'报告中的OWL证据与新一轮推理不一致')
        requirements={t['id']:task_requirements(t,fresh) for t in raw['tasks']}
        require(result['requirements']==requirements,'任务需求证据不一致')
        facts=set(map(tuple,fresh['facts']));expected={};coverage=[];expected_assignments=[]
        for task in raw['tasks']:
            for device in raw['equipment']:
                subject=str(scene_uri('artifact',device['id']))
                supplied={o for s,p,o in facts if s==subject and p==str(KW.hasCapability)}
                blocks=list(device['blocking_issue_ids'])+list(task['blocking_issue_ids'])
                if not device['available']:blocks.append('equipment_unavailable')
                if any(p['kind']=='artifact' and p['owner']==device['id'] and p['required'] and p['status']=='unknown' for p in fresh.get('data_projection',[])):blocks.append('required_ontology_input_unknown')
                if requirements[task['id']]['projection_issues']:blocks.append('required_task_ontology_input_unknown')
                for role,required in requirements[task['id']]['required_capabilities'].items():
                    if not required:continue
                    supported=sorted(supplied.intersection(required));unproven=sorted(set(required)-supplied)
                    coverage.append(dict(task=task['id'],physical_id=device['id'],role=role,required_capabilities=required,
                        proven_capabilities=supported,unproven_capabilities=unproven,
                        status='blocked' if blocks else 'capability_evidence_only' if supported else 'unproven',blocking_reasons=blocks))
                    if blocks or not supported:continue
                    for cap in supported:
                        require([r for r in CAPABILITY_TYPES if capability_binding(r,cap,ontology=graph)['status']=='mapped']==[role],'候选能力角色不唯一')
                    cid=candidate_id(device['id'],role)
                    expected.setdefault(cid,dict(device=device,role=role,caps=set(),refs=[]))
                    expected[cid]['caps'].update(supported)
                    expected[cid]['refs'].append(dict(task=task['id'],required_capabilities=required,matched_capabilities=supported,unproven_capabilities=unproven))
                    expected_assignments.append(dict(task=task['id'],candidate_id=cid,physical_id=device['id'],role=role,
                        matched_capabilities=supported,covers_all_role_requirements=not unproven,
                        evidence_facts=[[subject,str(KW.hasCapability),c] for c in supported],owl_evidence_sha256=digest(fresh),
                        status='capability_evidence_only',business_checks='not_run'))
    def keyed(rows,keys):
        return sorted(rows,key=lambda r:tuple(r[k] for k in keys))
    require(keyed(result['capability_coverage'],('task','physical_id','role'))==keyed(coverage,('task','physical_id','role')),'能力覆盖或未知状态核验不一致')
    require(keyed(result['assignments'],('task','candidate_id'))==keyed(expected_assignments,('task','candidate_id')),'候选任务匹配或能力证据核验不一致')
    require(len(result['role_entries'])==len(expected) and {r['id'] for r in result['role_entries']}==set(expected),'角色候选缺失、重复或无证据生成')
    for entry in result['role_entries']:
        e=expected[entry['id']];device=e['device'];role=e['role']
        require(entry['physical_id']==device['id'] and entry['role']==role and entry['ontology_types']==[str(ARTIFACT_TYPES[role])],'候选物理身份或角色混淆')
        require(entry['attributes']=={**device['attributes'],'physical_id':device['id']},'候选属性被补造或篡改')
        for field in ('available','capacity','consumable','inventory','cooldown_s','source_refs'):require(entry[field]==device[field],'候选资源或来源字段不一致：'+field)
        require(entry['proven_capabilities']==sorted(e['caps']) and entry['task_references']==sorted(e['refs'],key=lambda r:r['task']),'候选能力或任务来源不一致')
        require(entry['input_physical_subject']==str(scene_uri('artifact',device['id'])) and entry['status']=='draft_requires_business_screening','候选不是可追溯待筛选草稿')
    by_owner={}
    for row in result['role_entries']:by_owner.setdefault(row['physical_id'],[]).append(row['id'])
    resources=result['physical_resource_proposals']
    require(len(resources)==len(by_owner) and {r['physical_id'] for r in resources}==set(by_owner),'共享物理资源提案覆盖不一致')
    devices={e['id']:e for e in raw['equipment']}
    for row in resources:
        owner=row['physical_id'];require(row['artifacts']==sorted(by_owner[owner]),'共享资源未包含同装备全部角色候选')
        require(row['id']=='physical-capacity-'+digest(owner)[:24],'共享资源ID不一致')
        for field in ('capacity','consumable','inventory'):require(row[field]==devices[owner][field],'物理资源被按角色复制或更改')
    expected_diagnostics=[dict(code='NO_PROVEN_TASK_REQUIREMENTS',task=t['id']) for t in raw['tasks'] if not any(requirements[t['id']]['required_capabilities'].values())]
    require(result['diagnostics']==expected_diagnostics,'任务需求未证实状态不一致')
    require(result['policies']==dict(automatic_role_seeding=False,capability_from_actual_owl_facts=True,
        missing_capability='unproven, not proof of absence',business_screening='not_run',chain_generation='not_run',optimization='not_run',legacy_input_unchanged=True),'候选阶段边界被更改')
    require(result['planner_ready'] is False and result['status']=='draft','不能将能力证据草稿标为已完成筛选/选网')
    return dict(status='passed',method='fresh input graph and HermiT replay; exact candidate/source/resource comparison',
        candidate_count=len(result['role_entries']),assignment_count=len(result['assignments']),result_sha256=result['result_sha256'])


def outputs(result,audit):
    return {'candidate_draft.json':dumps(result),'verification.json':dumps(audit),
        '角色候选.csv':csv_text(result['role_entries']),'任务能力匹配.csv':csv_text(result['capability_coverage']),
        '物理资源待接入.json':dumps(result['physical_resource_proposals']),
        '范围说明.md':'# 第四阶段第一步\n\n唯一物理装备输入、实际OWL能力证据和角色候选草稿。未接入业务筛选、通信、成链、执行指标或联合选网；不能将候选草稿作为已确认可用成员。资源提案只记录同装备共享约束，后续执行适配还须核对消耗品与冷却占用。\n'}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True)
    a=p.parse_args(argv)
    from design.knowledge import read_knowledge_json
    raw=read_knowledge_json(a.input.read_text(encoding='utf8'));result=infer(raw);audit=verify(result)
    write_bundle(a.output_dir,outputs(result,audit))
    print(dumps(dict(status='draft_verified',candidates=len(result['role_entries']),planner_ready=False,output_dir=str(a.output_dir))))
    return 0


if __name__=='__main__':raise SystemExit(main())

"""Prepare isolated, role-free comparison fixtures; never run formal planning.

Run using the project virtual environment from the repository root.
Original member labels are used only while constructing synthetic fixtures and
the withheld comparison key. Runtime inference reads input/ and knowledge/ only.
"""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import json,hashlib,shutil,csv
from copy import deepcopy
from collections import defaultdict
from unittest.mock import patch
from contextlib import contextmanager
from rdflib import URIRef
from design.knowledge import knowledge_context,knowledge_outputs
from design.capability_identity import load_capability_ontology
from design.owl_scene import reason_scene,scene_uri
from design.vocabulary import KW
from task_flow.physical_candidates import infer,verify,physical_scene,candidate_id
from fdna.structure import digest
from workflow_tools.property_case_common import load_source
from workflow_tools.compare_flat_property_case import prepare_case
from task_flow.flat_native_input import compile_input

BASE=Path(__file__).resolve().parent/'案例准备_20261216'
P='urn:partial-equipment-attributes:v1:'

def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def text(p,t):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(t,encoding='utf-8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def caps(owl,id):return sorted({o for s,p,o in owl['facts'] if s==str(scene_uri('artifact',id)) and p==str(KW.hasCapability)})
@contextmanager
def local_knowledge(case):
    with patch('design.knowledge.ROOT',case),patch('design.knowledge.KNOWLEDGE_ROOT',case/'knowledge'):
        yield
def backup(case,source):
    dest=case/'reference-only/original-inputs';shutil.copytree(source,dest)
    hashes={str(f.relative_to(source)):sha(f) for f in source.rglob('*') if f.is_file()}
    write(case/'reference-only/original_hashes.json',{'root':str(source.relative_to(ROOT)),'files':hashes})
    return hashes
def knowledge(case,names):
    (case/'knowledge').mkdir(parents=True,exist_ok=True)
    shutil.copy2(ROOT/'arcane_ontology.ttl',case/'arcane_ontology.ttl')
    for n in set(names):
        dest=case/'knowledge'/n;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/'knowledge'/n,dest)
def original_owl(scene):
    with knowledge_context(scene) as (prepared,_):return reason_scene(prepared,load_capability_ontology())
def infer_replay(case,raw):
    print(case.name+': HermiT inference and independent replay',flush=True)
    with local_knowledge(case):
        result=infer(raw);audit=verify(result)
        assert audit['status']=='passed'
        output=knowledge_outputs(physical_scene(raw),result)
    write(case/'evidence/inference.json',result);write(case/'evidence/verification.json',audit)
    for n,v in output.items():
        if isinstance(v,str):text(case/'evidence'/n,v)
    return result
def comparisons(case,rows,extras=None):
    assert all(r['same'] for r in rows),[r for r in rows if not r['same']]
    write(case/'comparison/member_comparison.json',rows)
    path=case/'comparison/member_comparison.csv'
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        keys=list(rows[0]);w=csv.DictWriter(f,fieldnames=keys);w.writeheader()
        for r in rows:w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()})
    write(case/'comparison/summary.json',dict(status='passed',compared=len(rows),**(extras or {})))
def negative(case,raw,field,pid,cap=None,type_uri=None):
    probe=deepcopy(raw);e=next(e for e in probe['equipment'] if e['id']==pid)
    value=e['attributes'][field];e['attributes'][field]=dict(value,value=0)
    with local_knowledge(case):r=infer(probe);v=verify(r)
    assert v['status']=='passed'
    assert cap is None or cap not in caps(r['owl_reasoning'],pid)
    assert type_uri is None or type_uri not in r['owl_reasoning']['types'].get(str(scene_uri('artifact',pid)),[])
    write(case/'negative-controls'/field/'input.json',probe);write(case/'negative-controls'/field/'inference.json',r);write(case/'negative-controls'/field/'verification.json',v)
    return dict(physical_id=pid,field=field,replacement=0,capability_not_entailed=cap,type_not_entailed=type_uri,status='passed',meaning='not entailed, not OWL proof of absence')

def small():
    case=BASE/'三任务十五装备';case.mkdir(parents=True)
    source_dir=ROOT/'formation_generator/selected_small_case/declared_work_inputs'
    hashes=backup(case,source_dir);source=load_source(source_dir)
    policy=read(ROOT/'data/physical_candidates/fifteen_scope/policy.json')
    print('Preparing three-task qualified facts using the existing converter',flush=True)
    data,answers,oldcaps=prepare_case(source,policy,max_network_nodes=1000000,max_reference_combinations=100000)
    knowledge(case,[*data['physical_input']['knowledge']['ontology_files'],data['physical_input']['knowledge']['fact_mappings_file']])
    raw=data['physical_input'];write(case/'input/equipment_input.json',raw)
    write(case/'input/planning_request.json',dict(format_version='planning-input-1.0',input_mode='equipment_only',operation='optimization',data=data))
    write(case/'reference-only/expected_members.json',answers)
    excluded=[dict(original_id=a['id'],physical_id=a['attributes']['physical_id'],available=a['available'],entailed_capabilities=oldcaps[a['id']],reason='disabled original placeholder with no proven activity capability; not regenerated as usable member') for a in source['scene']['artifacts'] if a['id'] not in {r['original_id'] for r in answers.values()}]
    assert len(excluded)==3 and all(not x['available'] and not x['entailed_capabilities'] for x in excluded)
    write(case/'reference-only/inactive_placeholders.json',excluded)
    result=infer_replay(case,raw)
    with local_knowledge(case):compiled,bindings=compile_input(data,result)
    write(case/'generated/compiled_member_input.json',compiled);write(case/'generated/bindings.json',bindings)
    generated={e['id']:e for e in result['role_entries']};assert set(generated)==set(answers)
    rows=[]
    for cid,a in answers.items():
        g=generated[cid];rows.append(dict(original_member=a['original_id'],generated_member=cid,physical_id=a['physical_id'],role=a['role'],expected_capabilities=a['capabilities'],actual_capabilities=g['proven_capabilities'],same=g['physical_id']==a['physical_id'] and g['role']==a['role'] and g['proven_capabilities']==a['capabilities']))
    for x in excluded:rows.append(dict(original_member=x['original_id'],generated_member=None,physical_id=x['physical_id'],role=None,expected_capabilities=[],actual_capabilities=[],same=True))
    for f,h in hashes.items():assert sha(source_dir/f)==h
    assert not any(e.get('role') or e.get('components') for e in raw['equipment'])
    neg=negative(case,raw,'sensor_range','physical-367',cap='urn:declared-work:demo-v1:SurfaceObserve')
    comparisons(case,rows,dict(physical_equipment=15,original_entries=22,generated_activity_members=19,inactive_unproven_placeholders=3,member_input_compiled=True,full_planning='not_run',negative_control=neg,original_unchanged=True))
    return case

def large():
    case=BASE/'十五任务六十装备';case.mkdir(parents=True)
    source_dir=ROOT/'formation_generator/selected_60_aircraft/workflow_inputs_15_multicap'
    hashes=backup(case,source_dir)
    scenes={p.name:read(p/'scene.json') for p in source_dir.iterdir() if p.is_dir() and (p/'scene.json').exists()}
    assert len(scenes)==15
    scene=scenes['T1'];members=scene['artifacts']
    assert len(members)==88 and all(s['artifacts']==members for s in scenes.values())
    groups=defaultdict(list)
    for a in members:groups[a['attributes']['physical_id']].append(a)
    assert len(groups)==60
    old=original_owl(scene)
    knowledge(case,['formation-moonwell-v1.ttl','experiments/partial-equipment-attributes-task-target-v1.ttl','experiments/partial-equipment-attributes-task-target-v1.facts.json'])
    # Isolated extension: infer a transport service type, never Decide or a new FDNA output.
    relay='''@prefix p: <urn:partial-equipment-attributes:v1:> .
@prefix kw: <http://example.org/arcaneweb#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
p:forwardingPresent a owl:DatatypeProperty .
p:forwardingCapacity a owl:DatatypeProperty .
p:ForwardingDevice a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (
 kw:Artifact [ a owl:Restriction ; owl:onProperty p:forwardingPresent ; owl:hasValue true ]
 [ a owl:Restriction ; owl:onProperty p:forwardingCapacity ; owl:someValuesFrom [ a rdfs:Datatype ; owl:onDatatype xsd:decimal ; owl:withRestrictions ([ xsd:minExclusive "0"^^xsd:decimal ]) ] ]) ] .
'''
    text(case/'knowledge/fixture-forwarding-v1.ttl',relay)
    mappings=read(case/'knowledge/experiments/partial-equipment-attributes-task-target-v1.facts.json')
    mappings['mappings'].extend([
        dict(id='forwarding-present',kind='artifact',field='forwarding_present',property=P+'forwardingPresent',datatype='boolean',required=False,source_refs=['synthetic-fixture-forwarding-v1']),
        dict(id='forwarding-capacity',kind='artifact',field='forwarding_capacity',property=P+'forwardingCapacity',datatype='decimal',unit='sim-forwarding',required=False,source_refs=['synthetic-fixture-forwarding-v1'])])
    write(case/'knowledge/fixture-facts.json',mappings)
    config=dict(ontology_files=['formation-moonwell-v1.ttl','experiments/partial-equipment-attributes-task-target-v1.ttl','fixture-forwarding-v1.ttl'],fact_mappings_file='fixture-facts.json',source_refs=['synthetic-role-free-fixture-v1'])
    expected=[];equipment=[];origins=[]
    prefixes={'R':'sensor','D':'processor','A':'effector','C':'forwarding'}
    resource_fields=('available','capacity','consumable','inventory','cooldown_s','blocking_issue_ids')
    for pid,items in groups.items():
        assert len({digest({k:r[k] for k in resource_fields}) for r in items})==1
        attrs={}
        for a in items:
            kind=a['attributes']['source_role'];prefix=prefixes[kind]
            for k,v in a['attributes'].items():
                if k in ('physical_id','source_role'):continue
                attrs[prefix+'_'+k]=deepcopy(v)
            strength=a['attributes']['source_capability']['value']
            if kind=='R': attrs.update(sensor_supports_moonwell=True,sensor_range=dict(value=round(100+100*strength,6),unit='sim-distance'))
            elif kind=='D':attrs.update(processor_present=True,processor_processing_limit=dict(value=round(10+100*strength,6),unit='sim-work'))
            elif kind=='A':attrs.update(effector_supports_moonwell=True,effector_range=dict(value=round(100+100*strength,6),unit='sim-distance'))
            else:attrs.update(forwarding_present=True,forwarding_capacity=dict(value=round(10+100*strength,6),unit='sim-forwarding'))
            expected.append(dict(original_member=a['id'],physical_id=pid,source_kind=kind,original_role=a['role'],expected_capabilities=caps(old,a['id'])))
            origins.append(dict(physical_id=pid,functional_scope=prefix,source_member=a['id'],source_capability=strength,attribute_status='synthetic supplemental presence and positive numerical performance; reverse-constructed fixture, not measured specs',generation_formula='R/A:100+100*source_capability; D/C:10+100*source_capability'))
        equipment.append(dict(id=pid,attributes=attrs,source_refs=['synthetic-role-free-fixture-v1'],**{k:deepcopy(items[0][k]) for k in resource_fields}))
    raw=dict(format_version='physical-candidate-input-1.0',knowledge=config,tasks=[{k:deepcopy(v) for k,v in s['tasks'][0].items() if k!='start_s'} for s in scenes.values()],equipment=equipment,source_refs=['synthetic-role-free-fixture-v1'])
    write(case/'input/equipment_input.json',raw)
    write(case/'reference-only/expected_members.json',expected);write(case/'reference-only/supplemental_attribute_origins.json',origins)
    # Preserve current facts without member numbers for later adapter development.
    activity=[];connections=[];aliases={a['id']:(a['attributes']['physical_id'],prefixes[a['attributes']['source_role']]) for a in members}
    def endpoint(name):
        pid,scope=aliases[name];return dict(physical_uid=pid,functional_scope=scope)
    for task in scenes:
        cfg=read(source_dir/task/'config.json')['execution']
        for key in ('member_metrics','relay_metrics'):
            for metric in cfg[key]:
                r=deepcopy(metric);name=r.pop('artifact');r.update(endpoint(name));r['task_identity']=scenes[task]['tasks'][0]['id'];r['metric_category']=key;activity.append(r)
        for route in cfg['routing']['routes']:
            row=dict(task_identity=scenes[task]['tasks'][0]['id'],from_endpoint=endpoint(route['from']),to_endpoint=endpoint(route['to']),allowed_paths=[])
            for path in route['paths']:
                pp=deepcopy(path);pp['via']=[endpoint(n) for n in pp['via']];row['allowed_paths'].append(pp)
            connections.append(row)
    write(case/'input/activity_and_relay_metrics.json',activity);write(case/'input/allowed_routes.json',connections)
    write(case/'reference-only/resource_policy_source.json',dict(status='original policies retained verbatim in reference-only/original-inputs; no new resource adapter implemented',resource_groups=scene['resource_groups'],policies=scene['policies'],note='May still reference original members; use reference only pending the task-book implementation'))
    result=infer_replay(case,raw)
    generated=[]
    for r in result['role_entries']:
        generated.append(dict(id=r['id'],physical_id=r['physical_id'],role=r['role'],kind={'insight':'R','coordination':'D','manifestation':'A'}[r['role']],capabilities=r['proven_capabilities'],basis=r['evidence_facts'] if 'evidence_facts' in r else 'entailed hasCapability facts'))
    for e in equipment:
        subject=str(scene_uri('artifact',e['id']))
        if P+'ForwardingDevice' in result['owl_reasoning']['types'].get(subject,[]):
            generated.append(dict(id='service-candidate-'+digest([e['id'],'communication_forwarding'])[:24],physical_id=e['id'],role='coordination',kind='C',capabilities=[],basis=dict(entailed_type=P+'ForwardingDevice'),scope='experimental transport-service reconstruction; not an RDA capability or FDNA output'))
    assert len(generated)==88
    write(case/'generated/members.json',generated)
    keyed={(g['physical_id'],g['kind']):g for g in generated};assert len(keyed)==88
    rows=[]
    for a in expected:
        g=keyed[(a['physical_id'],a['source_kind'])]
        rows.append(dict(original_member=a['original_member'],generated_member=g['id'],physical_id=a['physical_id'],kind=a['source_kind'],expected_capabilities=a['expected_capabilities'],actual_capabilities=g['capabilities'],same=g['role']==a['original_role'] and g['capabilities']==a['expected_capabilities']))
    assert set(keyed)=={(a['physical_id'],a['source_kind']) for a in expected}
    neg=negative(case,raw,'processor_processing_limit','uid-187',cap='urn:formation:moonwell-v1:Decide')
    neg_relay=negative(case,raw,'forwarding_capacity','uid-102',type_uri=P+'ForwardingDevice')
    # Keep both negative controls, not overwrite the first one.
    write(case/'comparison/negative_controls.json',[neg,neg_relay])
    for f,h in hashes.items():assert sha(source_dir/f)==h
    comparisons(case,rows,dict(physical_equipment=60,original_members=88,generated_RDA_members=76,generated_transport_services=12,generated_total=88,negative_controls=[neg,neg_relay],original_unchanged=True,full_planning='not_run',production_input_adapter='not implemented here',supplemental_attributes='synthetic reverse-constructed fixture; not measured or inferred performance'))
    return case

def main():
    assert not BASE.exists(),'Use a new version instead of overwriting an existing pack'
    BASE.mkdir()
    a=small();b=large()
    manifest={}
    for f in BASE.rglob('*'):
        if f.is_file():manifest[str(f.relative_to(BASE))]=sha(f)
    write(BASE/'file_hashes.json',manifest)
    text(BASE/'README.md','''# 无预填成员的案例准备

本包用于后续装备层数据自动适配任务的开发对照，未修改原案例或生产代码，未执行新的十五任务全流程。

## 从哪里看

- `三任务十五装备/input/equipment_input.json`：15条物理装备记录，无预填成员编号和角色、无组件列表。
- `三任务十五装备/input/planning_request.json`：现有扁平生产入口的完整请求；活动指标按装备和活动、连接按装备及功能范围登记。
- `十五任务六十装备/input/equipment_input.json`：60条物理装备记录，覆盖原88个成员对应的功能，不再仅改三台。
- `十五任务六十装备/input/activity_and_relay_metrics.json`、`allowed_routes.json`：按装备、活动和功能范围整理的指标及允许路径，作为待开发适配器的数据材料，不冒充生产入口已经支持。
- 各案例`knowledge/`与`arcane_ontology.ttl`：私有固定知识副本。
- 各案例`evidence/`：实际HermiT结果、独立重新推理核验、输入与结果TTL。
- 各案例`generated/`：推理后成员或编译输入，不是推理输入。
- 各案例`comparison/member_comparison.csv`：原编号与新生成编号逐项对应，便于直接查看正误。
- 各案例`reference-only/`：原输入备份、原成员答案及补充属性来源；推理过程不读取答案。

## 必须区分的范围

三任务十五装备原登记22个条目；实际可生成19个活动成员。另3个C条目禁用且没有已证明活动能力，只保留在参考答案中，不为凑数赋予能力。对照覆盖22项：19项生成匹配，3项正确保持未证实；不能声称生成了22个可用成员。

十五任务原有60台装备、88个成员，包括76个R/D/A活动成员和12个C通信服务。原案例没有完整底层性能，本包为所有相应功能补充明确的模拟存在性、性能值和局部推理规则；这些按原功能反向构造，仅用于软件对照，不能据此证明真实装备能力。原有性能数值不会由推理器生成。

C按新增局部实验通信转发条件推得服务类型，再生成通信服务条目；不将C推成Decide，也不新增FDNA通信产出状态。该服务转换是包内实验脚本，不是生产入口或任务书B2已完成。

成员按物理身份与推理能力/服务类别生成稳定编号。D87、A54等旧名称只在事后对照表中出现，不参与推理和新身份生成。新旧编号不必相同，对照的是归属、功能和能力。

完整指标、资源政策和通信历史均保留在原输入备份。十五任务的部分资源政策和旧业务配置仍带历史成员引用，尚未完成任务书中的统一自动适配；不能把本包当作已可直接投入十五任务总控的新生产输入。

## 已执行与未执行

已执行两个案例的真实OWL能力推理与独立重放、成员对应比较、原输入摘要不变检查及属性置零反例；三任务另执行成员级输入编译。未运行完整构链、评分、联合选网、FDNA模拟或拟合。各项结果以comparison/summary.json为准。

## 重放

在项目根目录运行：

```powershell
.\\.venv\\Scripts\\python.exe -B '属性与成员/replay_role_free_case.py' --case '属性与成员/案例准备_20261216/三任务十五装备'
.\\.venv\\Scripts\\python.exe -B '属性与成员/replay_role_free_case.py' --case '属性与成员/案例准备_20261216/十五任务六十装备'
```

重放只重新推理并核验已保存证据，不启动规划。创建工具prepare_role_free_cases.py使用原成员数据准备对照输入，不能把创建过程解释为从未知真实装备发现全部属性；它拒绝覆盖已有案例包。
''')
    print('DONE '+str(BASE),flush=True)

if __name__=='__main__':main()

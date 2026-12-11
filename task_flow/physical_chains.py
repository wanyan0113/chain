"""Stage 4 / step 2: verified physical evidence -> existing team feasibility.

Only explicit direct communication and member-timed execution are adapted.
No metrics, links, screening thresholds, scores or optimum are invented.
"""
import argparse
from collections import Counter,defaultdict
from copy import deepcopy
import json
from pathlib import Path

from rdflib import RDF,URIRef
from design.capability_identity import capability_binding,load_capability_ontology
from design.knowledge import knowledge_context,read_knowledge_json
from design.owl_scene import scene_uri
from design.sequences import ACTIVITY_ROLES
from design.vocabulary import KW,ARTIFACT_TYPES,CAPABILITY_TYPES
from design.engine import validate_document
from design.plans import PHYSICAL_RESOURCE_MODE
from fdna.structure import digest
from fdna.workflow_common import dumps,write_bundle,csv_text
from .contracts import require,prepare_problem
from .planner import SearchSession
from .physical_candidates import infer,verify as verify_candidates,candidate_id,physical_scene
from .team_contracts import prepare
from .team_feasibility import run_teams
from .team_verify import verify_teams

VERSION='physical-chain-input-1.0'


def compile_input(payload,*,candidate_report=None):
    fields={'format_version','physical_input','jobs','mapping','config','artifact_rules','task_starts','physical_links','policies','weights','source_refs'}
    require(isinstance(payload,dict) and set(payload)==fields and payload['format_version']==VERSION,'物理成链输入字段或版本错误')
    digest(payload)
    raw=payload['physical_input'];report=infer(raw) if candidate_report is None else deepcopy(candidate_report)
    verify_candidates(report)
    require(report['input_snapshot']==raw,'角色候选与本次物理输入不一致')
    jobs,mapping,config=deepcopy(payload['jobs']),deepcopy(payload['mapping']),deepcopy(payload['config'])
    prepare(mapping,config)
    require('execution' in config and config['internal_policy']=='member_to_hub_routes','物理成链第一版要求显式成员时序配置')
    require(config.get('organization_mode','capability_complementary')=='capability_complementary','本步不启用主备用评分与选网')
    execution=config['execution']
    require(execution.get('declared_routes_only',True) is True,'物理适配须仅使用明确登记了时延的物理交接关系')
    execution['declared_routes_only']=True
    require(not execution['relay_metrics'] and not execution['routing']['routes'],'本步只适配physical_links显式直连，不能混入旧角色路由或中继')
    require('local_handoffs' not in execution,'内部交接也须从physical_links的物理自身关系登记，不接受旧角色条目')
    execution['local_handoffs']=[]
    devices={e['id']:e for e in raw['equipment']};tasks={t['id']:t for t in raw['tasks']}
    require(isinstance(jobs,list) and len(jobs)==len(tasks) and {j['task_id'] for j in jobs}==set(tasks),'规划输入须恰好覆盖物理输入全部任务')
    require(set(payload['task_starts'])==set(tasks),'须明确登记全部任务起始时间')
    require(isinstance(payload['source_refs'],list) and payload['source_refs'],'物理适配来源缺失')
    needs=defaultdict(set);flow_search=[];planned_stages={}
    map_entries={(e['catalog_id'],e['activity_id'],e['activity_version']):e for e in mapping['entries']}
    # Need comes from actual bounded logical planning, including intermediate
    # activities, rather than a manually fixed three-stage route.
    for job in jobs:
        require(set(job)=={'task_id','catalog','request'},'任务规划输入字段错误')
        request=deepcopy(job['request']);request['search']['mode']='enumerate_bounded'
        problem=prepare_problem(job['catalog'],request)
        search=SearchSession(problem).run(max_candidates=config['budgets']['flows_per_task'])
        flow_search.append(dict(task=job['task_id'],search_status=search['search_status'],unknown_conditions_seen=search['unknown_conditions_seen'],flow_count=len(search['candidates'])))
        for candidate in search['candidates']:
            for step in candidate['sequence']['steps']:
                action=problem.activities[step['activity_id']]
                needs[job['task_id']].update(action['required_capabilities'])
                key=(job['catalog']['catalog_id'],step['activity_id'],step['activity_version'])
                require(key in map_entries,'实际规划活动缺少显式环节映射')
                mapped=map_entries[key]
                own=dict(task=job['task_id'],activity=mapped['activity'],role=mapped['role'],required_capabilities=action['required_capabilities'])
                planned_stages[digest(own)]=own
        for caps in report['requirements'][job['task_id']]['required_capabilities'].values():needs[job['task_id']].update(caps)
    facts=set(map(tuple,report['owl_reasoning']['facts']));entries={};cap_roles={}
    with knowledge_context(physical_scene(raw)):
        ontology=load_capability_ontology()
        for subject,types in report['owl_reasoning']['types'].items():
            for cls in types:ontology.add((URIRef(subject),RDF.type,URIRef(cls)))
        for cap in set().union(*needs.values()):
            roles=[r for r in CAPABILITY_TYPES if capability_binding(r,cap,ontology=ontology)['status']=='mapped']
            require(len(roles)==1,'规划所需能力不能确定唯一规范角色：'+cap)
            cap_roles[cap]=roles[0]
        for p,device in devices.items():
            require(not {'physical_proven_capabilities','bridge_task_id','ontology_capabilities'}&set(device['attributes']),'物理属性包含适配器保留字段')
            own={o for s,predicate,o in facts if s==str(scene_uri('artifact',p)) and predicate==str(KW.hasCapability)}
            for role in ARTIFACT_TYPES:
                proven=sorted(c for c in own if c in cap_roles and cap_roles[c]==role)
                if not proven:continue
                n=candidate_id(p,role)
                entries[n]=dict(id=n,role=role,ontology_types=[str(ARTIFACT_TYPES[role])],available=device['available'],
                    attributes={**deepcopy(device['attributes']),'physical_id':p,'physical_proven_capabilities':proven},
                    metrics=None,capacity=device['capacity'],consumable=device['consumable'],inventory=device['inventory'],
                    cooldown_s=device['cooldown_s'],source_refs=device['source_refs'],blocking_issue_ids=device['blocking_issue_ids'])
    require(entries,'没有任何经物理能力证据支持的角色条目，不能启动成链')
    aliases=defaultdict(list)
    for n,e in entries.items():aliases[e['attributes']['physical_id']].append(n)
    relations=[dict(subject=dict(kind='artifact',id=n),predicate=str(KW.hasCapability),object=dict(kind='capability',id=cap),
                    source_refs=payload['source_refs'],blocking_issue_ids=[])
               for n,e in sorted(entries.items()) for cap in e['attributes']['physical_proven_capabilities']]
    rules=deepcopy(payload['artifact_rules'])
    for rule in rules:
        require(rule['capability'] in cap_roles and cap_roles[rule['capability']]==rule['role'],'业务规则能力必须属于实际任务／流程需求且角色一致')
        rule['when']+= [dict(field='artifact.physical_proven_capabilities',op='contains',value=rule['capability'])]
    rows=execution['member_metrics'];converted=[];diagnostics=[]
    for row in rows:
        require(row['artifact'] in devices and row['activity'] in ACTIVITY_ROLES,'活动指标须引用物理装备和已登记活动')
        role=ACTIVITY_ROLES[row['activity']];n=candidate_id(row['artifact'],role)
        if n in entries:converted.append(dict(deepcopy(row),artifact=n))
    execution['member_metrics']=converted
    require(converted,'没有可适配的显式活动指标；不自动补时长或精度')
    links=[];routes=[];seen=set();link_sources=[]
    for row in payload['physical_links']:
        require(set(row)=={'from','to','communicates','controls','distance','max_distance','latency_s','source_refs','blocking_issue_ids'},'物理通信声明字段错误')
        a,b=row['from'],row['to'];require(a in devices and b in devices and (a,b) not in seen,'物理通信端点未知或重复');seen.add((a,b))
        from .team_execution import milliseconds
        milliseconds(row['latency_s'])
        for u in sorted(aliases[a]):
            for v in sorted(aliases[b]):
                if u==v:continue
                link={k:deepcopy(value) for k,value in row.items() if k!='latency_s'};link.update({'from':u,'to':v});links.append(link)
                link_sources.append(dict(role_from=u,role_to=v,physical_from=a,physical_to=b,source_refs=row['source_refs']))
                if row['communicates'] is True and not row['blocking_issue_ids'] and row['distance']['unit']==row['max_distance']['unit'] and row['distance']['value']<row['max_distance']['value']:
                    routes.append(dict(**{'from':u,'to':v},paths=[dict(via=[],latency_s=row['latency_s'],source_refs=row['source_refs'])]))
        if a==b and row['communicates'] is True and not row['blocking_issue_ids'] and row['distance']['unit']==row['max_distance']['unit'] and row['distance']['value']<row['max_distance']['value']:
            execution['local_handoffs'].extend(dict(artifact=n,latency_s=row['latency_s'],source_refs=row['source_refs']) for n in sorted(aliases[a]))
    execution['routing']['routes']=routes
    policies=deepcopy(payload['policies']);require(not policies.get('article_table10',False),'本步不启用表10')
    require(policies.get('physical_resource_mode',PHYSICAL_RESOURCE_MODE)==PHYSICAL_RESOURCE_MODE,'物理资源模式冲突')
    policies['physical_resource_mode']=PHYSICAL_RESOURCE_MODE
    policies['role_capability_projection']='physical_evidence_v1'
    scene=dict(format_version='1.0',scope='Verified physical-input adaptation; existing unscored team feasibility only',
        knowledge=deepcopy(raw['knowledge']),tasks=[dict(deepcopy(t),start_s=payload['task_starts'][t['id']]) for t in raw['tasks']],
        artifacts=sorted(entries.values(),key=lambda e:e['id']),task_rules=[],artifact_rules=rules,ontology_relations=relations,links=links,
        weights=deepcopy(payload['weights']),policies=policies)
    validate_document(scene)
    from .team_execution import prepare_execution,metric
    prepare_execution(scene,config)
    # Only missing metrics for evidence-eligible planned stages block evaluation.
    for stage in planned_stages.values():
        for e in scene['artifacts']:
            if not set(stage['required_capabilities'])&set(e['attributes']['physical_proven_capabilities']) or not e['available'] or e['blocking_issue_ids']:continue
            try:metric(config,stage,e['id']);metric(config,stage)
            except ValueError as exc:diagnostics.append(dict(code='MISSING_OR_AMBIGUOUS_ACTIVITY_METRIC',physical_id=e['attributes']['physical_id'],activity=stage['activity'],reason=str(exc)))
    trace=dict(candidate_source_sha256=report['result_sha256'],physical_input_sha256=digest(raw),
        role_to_physical={n:e['attributes']['physical_id'] for n,e in sorted(entries.items())},
        proven_capabilities={n:e['attributes']['physical_proven_capabilities'] for n,e in sorted(entries.items())},
        flow_search=flow_search,needed_capabilities={t:sorted(c) for t,c in needs.items()},link_sources=link_sources,
        diagnostics=diagnostics,physical_resource_mode=PHYSICAL_RESOURCE_MODE,
        capability_scope='only capabilities proved on physical subjects; absent entailments remain unproven; no closed-world equipment coverage claim')
    return dict(jobs=jobs,scene=scene,mapping=mapping,config=config),trace,report


def resource_audit(team):
    """Independent physical ledger sweep, without production resource helpers."""
    scene=team['input_snapshot']['scene'];artifacts={a['id']:a for a in scene['artifacts']};devices={}
    for a in artifacts.values():devices[a['attributes']['physical_id']]=a
    def conflicts(chains):
        events=defaultdict(list);stock=Counter()
        for chain in chains:
            for u in chain['plan']['resource_usage']:
                p=artifacts[u['artifact']]['attributes']['physical_id'];events[p]+=[(u['start_s'],u['capacity']),(u['end_s'],-u['capacity'])];stock[p]+=u['inventory']
        errors=[]
        for p,e in devices.items():
            occupied=0
            for time,delta in sorted(events[p]):
                occupied+=delta
                if occupied>e['capacity']:errors.append(dict(code='PHYSICAL_CAPACITY',resource=p));break
            if e['consumable'] and stock[p]>e['inventory']:errors.append(dict(code='PHYSICAL_INVENTORY',resource=p))
        return errors
    for chain in team['candidates'].values():require(not conflicts([chain]),'独立物理台账检查发现单链资源冲突')
    for ids in team['feasible_networks']:require(not conflicts([team['candidates'][n] for n in ids]),'独立物理台账检查发现联合方案资源冲突')
    for row in team.get('network_rejections',[]):
        expected=conflicts([team['candidates'][n] for n in row['candidate_ids']])
        listed=[e for e in row['conflicts'] if e['code'].startswith('PHYSICAL_')]
        require(sorted(expected,key=lambda e:(e['code'],e['resource']))==sorted(listed,key=lambda e:(e['code'],e['resource'])),'联合物理资源拒绝记录不一致')
    rejected_count=team.get('physical_resource_rejection_count',0);listed_count=len(team.get('physical_resource_rejections',[]))
    require(type(rejected_count) is int and rejected_count>=listed_count and (listed_count==100 or rejected_count==listed_count),'物理资源拒绝计数或记录截断不一致')
    for rejected in team.get('physical_resource_rejections',[]):
        expected=conflicts([dict(plan=dict(resource_usage=rejected['resource_usage']))])
        listed=[e for e in rejected['conflicts'] if e['code'].startswith('PHYSICAL_')]
        require(sorted(expected,key=lambda e:(e['code'],e['resource']))==sorted(listed,key=lambda e:(e['code'],e['resource'])) and expected,'物理资源拒绝记录与独立台账不一致')
    return dict(status='passed',method='independent sweep over physical equipment intervals and shared inventory',
        chains=len(team['candidates']),feasible_sets=len(team['feasible_networks']),rejected_ledgers=len(team.get('physical_resource_rejections',[])))


def run(payload):
    compiled,trace,candidates=compile_input(payload)
    if trace['diagnostics']:
        result=dict(format_version='physical-chain-report-1.0',status='blocked_missing_execution_inputs',input_snapshot=deepcopy(payload),
            compiled_input=compiled,identity_trace=trace,candidate_report=candidates,team_report=None,verification=None,
            evaluation='not_run',optimality='not_run')
    else:
        team=run_teams(**compiled);audit=verify_teams(team);require(audit['status']=='passed','原成链独立核验失败：'+str(audit))
        result=dict(format_version='physical-chain-report-1.0',status=team['status'],input_snapshot=deepcopy(payload),
            compiled_input=compiled,identity_trace=trace,candidate_report=candidates,team_report=team,
            verification=dict(team=audit,physical_resources=resource_audit(team)),evaluation='not_run',optimality='not_run')
    result['result_sha256']=digest(result)
    return result


def verify(result):
    require(result.get('format_version')=='physical-chain-report-1.0' and result['result_sha256']==digest({k:v for k,v in result.items() if k!='result_sha256'}),'物理成链报告版本或摘要错误')
    compiled,trace,_=compile_input(result['input_snapshot'],candidate_report=result['candidate_report'])
    require(compiled==result['compiled_input'] and trace==result['identity_trace'],'适配报告与物理证据、通信或活动输入不一致')
    require(result['evaluation']==result['optimality']=='not_run','本步不能声明评分或最优选网')
    if result['team_report'] is None:
        require(trace['diagnostics'] and result['status']=='blocked_missing_execution_inputs','缺失执行条件状态不一致')
        return dict(status='passed',scope='blocked input diagnostics only; no feasible chain claimed')
    team=result['team_report'];require(team['input_snapshot']==compiled and result['status']==team['status'],'成链来源或状态不一致')
    audit=verify_teams(team);require(audit['status']=='passed','独立成员链核验失败')
    require(result['verification']==dict(team=audit,physical_resources=resource_audit(team)),'物理资源或原核验记录不一致')
    return dict(status='passed',team=audit,physical_resources=resource_audit(team),
        scope='listed chains and feasible sets within actual proven capability and bounded flow pools; no scoring or optimum')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--input',type=Path,required=True);parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args(argv);require(not args.output_dir.exists(),'请使用新的输出目录，保留原案例和历史结果')
    result=run(read_knowledge_json(args.input.read_text(encoding='utf8')));audit=verify(result)
    write_bundle(args.output_dir,{'report.json':dumps(result),'verification.json':dumps(audit),
        '编译输入.json':dumps(result['compiled_input']),'身份与筛选依据.json':dumps(result['identity_trace'])})
    print(dumps(dict(status=result['status'],chains=len((result['team_report'] or {}).get('candidates',{})),evaluation='not_run',verification=audit['status'])))
    return 0


if __name__=='__main__':raise SystemExit(main())

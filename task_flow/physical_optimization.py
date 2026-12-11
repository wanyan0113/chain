"""Stage 4 / step 3: explicit quality registration and existing joint selection.

Per-task normalization is frozen over all generated chains before resource
selection. No inference of probabilities or automatic multi-member quality.
"""
import argparse
from copy import deepcopy
import math
from pathlib import Path

from design.knowledge import read_knowledge_json
from fdna.structure import digest
from fdna.workflow_common import dumps,write_bundle,csv_text
from .contracts import require
from .physical_chains import run as run_chains,verify as verify_chains,resource_audit
from .team_evaluation import scaffold,plan_key
from .team_execution import metric
from .team_optimization import run_team_optimization
from .team_optimization_verify import verify_team_optimization

VERSION='physical-optimization-input-1.0'
REPORT='physical-optimization-report-1.0'
ORIGINS=('synthetic_assumption','expert_assumption','measured','UNASSIGNED')


def validate(payload):
    require(isinstance(payload,dict) and set(payload)=={'format_version','chain_input','quality_policy','weights','max_network_nodes','max_reference_combinations'} and payload['format_version']==VERSION,'物理选网输入字段或版本错误')
    digest(payload)
    weights=payload['weights']
    require(isinstance(weights,dict) and set(weights)=={'time','accuracy','cost'} and all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=1 for v in weights.values()) and math.isclose(math.fsum(weights.values()),1,rel_tol=0,abs_tol=1e-9),'时间、质量、费用权重须非负且和为1')
    for key,limit in [('max_network_nodes',1000000),('max_reference_combinations',100000)]:
        require(type(payload[key]) is int and 1<=payload[key]<=limit,key+'超出支持范围')
    q=payload['quality_policy']
    fields={'mode','semantics','definition','evaluation_method','population','comparison_scale_id','execution_conditions_description','assumption','origin','source_refs','profiles'}
    require(isinstance(q,dict) and set(q)==fields,'质量口径字段缺失或未知')
    require(q['mode'] in ('single_member_activity_accuracy','explicit_stage_quality') and q['semantics']=='quality_score','只支持显式质量分值，不自动解释为任务成功概率')
    require(q['origin'] in ORIGINS and isinstance(q['profiles'],list),'质量来源或分组质量记录无效')
    require(all(isinstance(q[k],str) for k in ('definition','evaluation_method','population','comparison_scale_id','execution_conditions_description','assumption')),'质量语义说明须为文本')
    require(isinstance(q['source_refs'],list) and all(isinstance(s,str) and s.strip() for s in q['source_refs']),'质量来源引用无效')
    if q['mode']=='single_member_activity_accuracy':require(not q['profiles'],'单成员活动精度模式不接受额外分组质量表')
    for row in q['profiles']:
        require(isinstance(row,dict) and set(row)=={'task','activity','physical_members','physical_hub','physical_assignments','capabilities','value','origin','source_refs'},'显式环节质量记录字段错误')
        require(isinstance(row['task'],str) and isinstance(row['activity'],str) and isinstance(row['physical_members'],list) and row['physical_members'] and all(isinstance(p,str) and p for p in row['physical_members']) and len(set(row['physical_members']))==len(row['physical_members']),'质量记录的任务、活动或物理成员无效')
        require(isinstance(row['capabilities'],list) and row['capabilities'] and all(isinstance(c,str) and c for c in row['capabilities']) and len(set(row['capabilities']))==len(row['capabilities']),'质量记录能力集合无效')
        require(row['physical_hub'] in row['physical_members'] and isinstance(row['physical_assignments'],dict) and all(isinstance(p,str) for p in row['physical_assignments'].values()) and set(row['physical_assignments'])==set(row['capabilities']) and set(row['physical_assignments'].values())==set(row['physical_members']),'质量记录须明确绑定物理枢纽及逐能力执行者')
        require(row['value'] is None or type(row['value']) in (int,float) and math.isfinite(row['value']) and 0<=row['value']<=1,'质量分值须在[0,1]，缺失时使用null')
        require(row['origin'] in ORIGINS and isinstance(row['source_refs'],list) and all(isinstance(s,str) and s.strip() for s in row['source_refs']),'质量记录来源无效')


def quality_registry(source,policy):
    registry=scaffold(source);registry['quality_assumption']=policy['assumption'] or 'UNASSIGNED';registry['source_refs']=deepcopy(policy['source_refs'])
    records={r['plan_key']:r for r in registry['records']};owners={a['id']:a['attributes']['physical_id'] for a in source['input_snapshot']['scene']['artifacts']}
    tasks={j['task_id'] for j in source['input_snapshot']['jobs']};device_ids=set(owners.values())
    for row in policy['profiles']:
        require(row['task']=='*' or row['task'] in tasks,'质量记录引用未知任务')
        require(set(row['physical_members'])<=device_ids,'质量记录引用未进入本次候选池的物理装备')
    diagnostics=[];used_profiles=set();seen=set()
    for chain in source['candidates'].values():
        for stage in chain['plan']['steps']:
            key=plan_key(chain,stage)
            if key in seen:continue
            seen.add(key);record=records[key];q=record['quality']
            q.update(semantics='quality_score',definition=policy['definition'],evaluation_method=policy['evaluation_method'],
                     population=policy['population'],comparison_scale_id=policy['comparison_scale_id'])
            q['execution_conditions']['description']=policy['execution_conditions_description']
            reason=None;value=None;origin='UNASSIGNED';refs=[]
            if policy['mode']=='single_member_activity_accuracy':
                if len(stage['members'])!=1:reason='multi_member_stage_requires_explicit_group_quality'
                else:
                    try:
                        supplied=metric(source['input_snapshot']['config'],stage,stage['members'][0],include_accuracy=True)
                        value=supplied['accuracy'];origin=policy['origin'];refs=list(dict.fromkeys(policy['source_refs']+supplied['source_refs']))
                    except ValueError:reason='missing_member_activity_accuracy'
            else:
                physical=sorted({owners[n] for n in stage['members']})
                matches=[(i,r) for i,r in enumerate(policy['profiles']) if r['task'] in ('*',chain['task']) and r['activity']==stage['activity'] and
                         sorted(r['physical_members'])==physical and set(r['capabilities'])==set(stage['required_capabilities']) and
                         r['physical_hub']==owners[stage['hub']] and r['physical_assignments']=={cap:owners[n] for cap,n in stage['capability_assignments'].items()}]
                if len(matches)==1:
                    i,row=matches[0];used_profiles.add(i);value=row['value'];origin=row['origin'];refs=deepcopy(row['source_refs'])
                else:reason='missing_explicit_stage_quality' if not matches else 'ambiguous_explicit_stage_quality'
            if value is None and reason is None:reason='unassigned_stage_quality'
            q.update(value=value,origin=origin,source_refs=refs)
            if reason:diagnostics.append(dict(plan_key=key,task=chain['task'],activity=stage['activity'],physical_members=sorted({owners[n] for n in stage['members']}),reason=reason))
    unused=sorted(set(range(len(policy['profiles'])))-used_profiles)
    if unused:diagnostics.append(dict(reason='unused_explicit_quality_profiles',profile_indices=unused))
    return registry,diagnostics


def selected_resource_audit(optimization):
    source=optimization['source_report'];view=deepcopy(source)
    view['feasible_networks']=[optimization['selected_candidate_ids']] if optimization['selected_candidate_ids'] else []
    view['network_rejections']=[]
    return resource_audit(view)


def selection_details(optimization):
    source=optimization['source_report'];devices={a['id']:a['attributes']['physical_id'] for a in source['input_snapshot']['scene']['artifacts']}
    assignments=[];usage={}
    for cid in optimization['selected_candidate_ids']:
        chain=source['candidates'][cid]
        assignments.append(dict(task=chain['task'],candidate_id=cid,stages=[dict(activity=s['activity'],role=s['role'],
            physical_members=[devices[m] for m in s['members']],start_s=clock['start_s'],end_s=clock['end_s'])
            for s,clock in zip(chain['plan']['steps'],chain['execution']['schedule'])]))
        for row in chain['plan']['resource_usage']:
            p=devices[row['artifact']];own=usage.setdefault(p,dict(physical_id=p,tasks=set(),role_ids=set(),reservations=[]))
            own['tasks'].add(chain['task']);own['role_ids'].add(row['artifact']);own['reservations'].append(dict(task=chain['task'],**row))
    resources=[dict(physical_id=p,tasks=sorted(v['tasks']),role_ids=sorted(v['role_ids']),reservations=v['reservations']) for p,v in sorted(usage.items())]
    return dict(assignments=assignments,equipment=resources,shared_equipment=[r['physical_id'] for r in resources if len(r['tasks'])>1])


def individual_comparison(optimization):
    if 'evaluation' not in optimization:return None
    from design.engine import network_conflicts
    evaluation=optimization['evaluation'];rows=[]
    for pool in evaluation['pools']:
        order=sorted(pool['candidate_ids'],key=lambda n:(-evaluation['candidates'][n]['score'],n));first=order[0];score=evaluation['candidates'][first]['score']
        rows.append(dict(task=pool['task_id'],candidate_id=first,score=score,
            tied_top_count=sum(abs(evaluation['candidates'][n]['score']-score)<=1e-12 for n in order)))
    conflicts=network_conflicts([optimization['source_report']['candidates'][r['candidate_id']] for r in rows],optimization['search_scene'])
    return dict(individual_first_choices=rows,conflicts=conflicts,jointly_feasible=not conflicts,
        tie_policy='ID resolves one illustrative first-choice combination; does not test every tied top combination',
        selected_score=optimization['network']['score'] if optimization['network'] else None)


def run(payload,*,source_report=None):
    validate(payload)
    source=run_chains(payload['chain_input']) if source_report is None else deepcopy(source_report)
    require(source['input_snapshot']==payload['chain_input'],'成链来源与当前物理输入不一致')
    source_check=verify_chains(source)
    result=dict(format_version=REPORT,input_snapshot=deepcopy(payload),source_report=source,source_verification=source_check,
        status='blocked_source',optimality='not_run',global_optimality='not_proven',domain_validity='pending',
        registry=None,quality_diagnostics=[],optimization_report=None,optimization_verification=None,
        physical_resource_verification=None,source_report_sha256=digest(source))
    result.update(selected_physical_assignments=None,individual_comparison=None)
    if source['team_report'] is not None:
        registry,diagnostics=quality_registry(source['team_report'],payload['quality_policy'])
        optimized=run_team_optimization(source['team_report'],registry,weights=payload['weights'],max_network_nodes=payload['max_network_nodes'])
        audit=verify_team_optimization(optimized,max_reference_combinations=payload['max_reference_combinations'])
        require(audit['status']=='passed','原评分与联合选网核验失败：'+str(audit))
        resource=selected_resource_audit(optimized)
        result.update(status=optimized['status'],optimality=optimized['optimality'],registry=registry,quality_diagnostics=diagnostics,
            optimization_report=optimized,optimization_verification=audit,physical_resource_verification=resource,
            selected_physical_assignments=selection_details(optimized),individual_comparison=individual_comparison(optimized))
    result['result_sha256']=digest(result)
    return result


def verify(result):
    require(result.get('format_version')==REPORT and result['result_sha256']==digest({k:v for k,v in result.items() if k!='result_sha256'}),'物理选网报告版本或摘要错误')
    payload=result['input_snapshot'];validate(payload);source=result['source_report'];check=verify_chains(source)
    require(source['input_snapshot']==payload['chain_input'] and result['source_report_sha256']==digest(source) and result['source_verification']==check,'物理成链来源或核验记录不一致')
    require(result['global_optimality']=='not_proven' and result['domain_validity']=='pending','不能声明全局或实证有效性')
    if source['team_report'] is None:
        require(result['status']=='blocked_source' and result['optimality']=='not_run' and result['optimization_report'] is None and result['registry'] is None and result['selected_physical_assignments'] is None and result['individual_comparison'] is None,'执行条件缺失时不能评分或选网')
        return dict(status='passed',scope='blocked source only; no scores or network')
    registry,diagnostics=quality_registry(source['team_report'],payload['quality_policy']);optimized=result['optimization_report']
    require(result['registry']==registry and result['quality_diagnostics']==diagnostics and optimized['registry']==registry,'质量口径或登记来源不一致')
    require(optimized['source_report']==source['team_report'] and optimized['weights']==payload['weights'] and
            optimized['search_scene']['policies']['max_network_search_nodes']==payload['max_network_nodes'],'候选、资源、评分权重或搜索预算不一致')
    audit=verify_team_optimization(optimized,max_reference_combinations=payload['max_reference_combinations'])
    require(audit['status']=='passed' and result['optimization_verification']==audit,'评分或联合最优结果独立核验失败')
    resource=selected_resource_audit(optimized)
    require(result['physical_resource_verification']==resource and result['status']==optimized['status'] and result['optimality']==optimized['optimality'],'物理资源核验或求解状态不一致')
    require(result['selected_physical_assignments']==selection_details(optimized) and result['individual_comparison']==individual_comparison(optimized),'物理分配或单任务首选对照不一致')
    return dict(status='passed',optimization=audit,physical_resources=resource,
        scope='frozen per-task candidate pools, explicit quality policy, declared physical constraints and solver/reference budgets')


def outputs(result,audit):
    files={'report.json':dumps(result),'verification.json':dumps(audit),'quality_registry.json':dumps(result['registry'])}
    optimized=result['optimization_report']
    if optimized and 'evaluation' in optimized:
        source=optimized['source_report'];selected=set(optimized['selected_candidate_ids']);owners=result['source_report']['identity_trace']['role_to_physical']
        files['候选链评分.csv']=csv_text([dict(id=n,task=source['candidates'][n]['task'],selected=n in selected,
            physical_stages=[dict(activity=s['activity'],members=[owners[m] for m in s['members']]) for s in source['candidates'][n]['plan']['steps']],
            **optimized['raw_metrics'][n]['metrics'],**v) for n,v in optimized['evaluation']['candidates'].items()])
        files['归一化候选池.json']=dumps(optimized['evaluation']['pools'])
    return files


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--input',type=Path,required=True);parser.add_argument('--source-report',type=Path);parser.add_argument('--output-dir',type=Path,required=True)
    a=parser.parse_args(argv);require(not a.output_dir.exists(),'请使用新的输出目录，保留原案例和历史结果')
    source=read_knowledge_json(a.source_report.read_text(encoding='utf8')) if a.source_report else None
    result=run(read_knowledge_json(a.input.read_text(encoding='utf8')),source_report=source);audit=verify(result)
    write_bundle(a.output_dir,outputs(result,audit))
    print(dumps(dict(status=result['status'],optimality=result['optimality'],verification=audit['status'])))
    return 0


if __name__=='__main__':raise SystemExit(main())

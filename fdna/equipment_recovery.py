"""Bridge one explicit physical outage to the existing timed recovery engine."""
from copy import deepcopy
from decimal import Decimal
import math

from task_flow.physical_identity import validate, expand
from task_flow.failure_recovery import run_failure_recovery, _failed
from task_flow.failure_recovery_verify import verify_failure_recovery
from task_flow.criticality_recovery import fixed_at_event
from .capability_state_bridge import node_id, canonical_capability
from .structure import digest
from .model import ModelError


def recovered_projection(normal, recovery, identity, scenario):
    """Rebind actual retained/replaced stages. All new dependencies remain pending."""
    if not recovery['ranked_plans']:
        return dict(status='no_selected_recovery_plan',states=[],dependencies=[],fdna_status='blocked_no_plan')
    best=recovery['ranked_plans'][0];states={};dependencies=[];tasks={};issues=[]
    candidates=normal['source_report']['candidates']
    for task,plan in best['network']['tasks'].items():
        sequence=[]
        for record in sorted(plan['stages'],key=lambda s:s['stage_index']):
            index=record['stage_index']
            cid=plan['original_candidate_id'] if record['retained'] else plan['candidate_id']
            step=candidates[cid]['plan']['steps'][index];alias=record['member']
            if step['members'] != [alias]:raise ModelError('恢复环节成员与候选证据不一致')
            analyses=[a for a in normal['source_report'].get('analyses',[]) if cid in a['candidate_ids']]
            caps=step.get('required_capabilities',[]);available=set()
            if len(analyses)==1 and analyses[0].get('owl_reasoning',{}).get('status')=='passed':
                available=set(analyses[0]['ontology_inference']['relations']['capabilities'].get(alias,[]))
            own=[]
            for cap in caps:
                cap=canonical_capability({},step['role'],cap)
                if cap not in available:
                    issues.append(dict(task=task,stage_index=index,alias=alias,capability=cap,reason='missing_verified_capability_evidence'))
                    continue
                physical=identity['role_to_physical'][alias];n=node_id(scenario,physical,cap)
                state=states.setdefault(n,dict(id=n,physical_id=physical,capability=cap,source_aliases=[],task_references=[],review_status='pending',metric=None))
                state['source_aliases']=sorted(set(state['source_aliases'])|{alias})
                state['task_references'].append(dict(task=task,stage_index=index,candidate_id=cid,role_id=alias,
                    retained=record['retained'],start_ms=record['start_ms'],end_ms=record['end_ms']))
                own.append(n)
            if not caps:issues.append(dict(task=task,stage_index=index,reason='missing_required_capabilities'))
            sequence.append(own)
        for left,right in zip(sequence,sequence[1:]):
            for a in left:
                for b in right:
                    dependencies.append(dict(feeder=a,receiver=b,task=task,status='pending',alpha=None,beta=None,
                        rationale='Recovered execution order only; retained products and new capability supply require review'))
                    if a==b:issues.append(dict(task=task,reason='identity_merge_self_loop_requires_state_or_timing_review',node=a))
        tasks[task]=dict(stages=deepcopy(plan['stages']),capability_stages=sequence,retained_prefix=plan['retained_prefix'])
    return dict(format_version='recovered-physical-capability-proposal-1.0',status='pending_review',
                source_recovery_sha256=digest(recovery),identity_sha256=identity['identity_sha256'],scenario=scenario,
                states=sorted(states.values(),key=lambda r:r['id']),dependencies=dependencies,tasks=tasks,issues=issues,
                fdna_status='blocked_pending_dependencies_metrics_parameters_and_baselines',
                completed_products_retained=True,old_model_parameters_reused=False)


def recover(normal, sidecar, request, policy):
    identity=validate(sidecar.get('physical_identity'),normal['search_scene'])
    if set(request)!={'physical_id','observed_at_s','source_refs','task_weights'}:raise ModelError('物理时间故障请求字段错误')
    physical=str(request['physical_id']);roles=expand(identity,physical)
    if not isinstance(request['source_refs'],list) or not request['source_refs'] or not all(isinstance(r,str) and r.strip() for r in request['source_refs']):raise ModelError('故障来源须非空')
    weights=request['task_weights'];tasks={t['id'] for t in normal['search_scene']['tasks']}
    if set(weights)!=tasks or any(type(w) not in (int,float) or not math.isfinite(w) or w<0 for w in weights.values()) or not math.isclose(math.fsum(weights.values()),1,abs_tol=1e-9):raise ModelError('时间故障任务权重须覆盖全部任务且和为1')
    if sidecar.get('upstream_normal_report_sha256')!=digest(normal):raise ModelError('能力侧车未绑定本次正常方案，不能衔接恢复')
    if not sidecar.get('scope_chain_ids') or set(sidecar['scope_chain_ids'])-set(normal['selected_candidate_ids']):raise ModelError('能力分析范围为空或包含未选正常方案')
    candidates=normal['source_report']['candidates']
    expected={}
    for cid in sidecar.get('scope_chain_ids',[]):
        chain=candidates[cid]
        for step in chain['plan']['steps']:
            if len(step['members'])!=1:raise ModelError('恢复衔接只支持单成员环节')
            alias=step['members'][0];p=identity['role_to_physical'][alias]
            for capability in step['required_capabilities']:
                capability=canonical_capability({},step['role'],capability)
                n=node_id(sidecar['scenario'],p,capability)
                entry=expected.setdefault(n,dict(physical_id=p,capability=capability,aliases=set()))
                entry['aliases'].add(alias)
    if set(expected)!=set(sidecar['capability_instances']):raise ModelError('恢复衔接能力集合与正常选中环节不一致')
    for n,s in sidecar['capability_instances'].items():
        e=expected[n]
        if s.get('physical_id')!=e['physical_id'] or s.get('capability')!=e['capability'] or set(s.get('source_aliases',[]))!=e['aliases']:raise ModelError('恢复衔接能力身份或来源不一致')
    event=dict(format_version='failure-event-1.0',event_id='physical-outage-'+digest([identity['identity_sha256'],request])[:24],
        kind='resource_unavailable',observed_at_s=request['observed_at_s'],failed_artifacts=roles,source_refs=request['source_refs'])
    failed=_failed(normal['search_scene'],event)
    if failed!=set(roles):raise ModelError('恢复引擎与能力身份展开不一致')
    affected=sorted(n for n,s in sidecar['capability_instances'].items() if s['physical_id']==physical)
    recovery=run_failure_recovery(normal,event,deepcopy(policy));audit=verify_failure_recovery(recovery)
    if audit['status']!='passed':raise ModelError('既有恢复规划独立核验失败：'+str(audit))
    result=dict(format_version='physical-capability-recovery-link-1.0',normal_report_sha256=digest(normal),
        identity_sha256=identity['identity_sha256'],request=deepcopy(request),event=event,expanded_failed_roles=roles,
        recovery_report_sha256=digest(recovery),policy_sha256=digest(policy),
        affected_capabilities=affected,fixed_at_same_event=fixed_at_event(normal,event,failed,weights),
        recovery_status=recovery['status'],recovery_optimality=recovery['optimality'],search=recovery['search'],verification=audit,
        recovered_capabilities=recovered_projection(normal,recovery,identity,sidecar['scenario']),
        static_fdna_not_subtracted_from_timed_recovery=True)
    if recovery['ranked_plans']:
        best=recovery['ranked_plans'][0]
        finish=max(t['end_ms'] for t in best['network']['tasks'].values())/1000
        normal_finish=max(candidates[c]['execution']['schedule'][-1]['end_s'] for c in normal['selected_candidate_ids'])
        result['normal_plan_reference']=dict(completion_time_s=normal_finish,cost=normal['network']['cost_per_execution'])
        result['selected_recovery']=dict(configuration_id=best['configuration_id'],completion_time_s=finish,
            completion_delay_s=float(Decimal(str(finish))-Decimal(str(normal_finish))),
            additional_cost=float(Decimal(str(best['total_cost']))-Decimal(str(normal['network']['cost_per_execution']))),
            cumulative_cost=best['total_cost'],recovery_latency_s=best['recovery_latency_s'],normal_score_not_comparable=True,
            completed_tasks=sorted(best['network']['tasks']),restored_over_fixed=result['fixed_at_same_event']['unable_to_complete_tasks'])
    result['result_sha256']=digest(result)
    return result,recovery

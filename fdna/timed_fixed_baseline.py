"""Audited fixed-assignment output availability at the recovery event.

This is the timed comparison boundary, not a numerical FDNA evaluation.
No missing task output is silently reinterpreted as a zero capability state.
"""
from copy import deepcopy

from task_flow.failure_recovery import _failed, _history
from task_flow.failure_recovery_verify import verify_failure_recovery
from task_flow.criticality_recovery import fixed_at_event
from task_flow.team_execution import milliseconds
from .model import ModelError
from .structure import digest


def require(ok,message):
    if not ok:raise ModelError(message)


def build(recovery):
    audit=verify_failure_recovery(recovery)
    require(audit['status']=='passed','恢复源报告独立核验失败')
    normal=recovery['input_snapshot']['normal_report'];event=recovery['input_snapshot']['event']
    failed=_failed(normal['search_scene'],event)
    require(failed==set(recovery['expanded_failed_artifacts']),'物理故障展开不一致')
    histories=_history(normal,event,failed);now=milliseconds(event['observed_at_s'])
    tasks={};direct=set();finished=set()
    # Inspect original assignments/messages directly, rather than the
    # recovery planner's replacement candidates or its ranked outcomes.
    for task,h in sorted(histories.items()):
        candidate=normal['source_report']['candidates'][h['original_candidate_id']]
        steps=candidate['plan']['steps'];prefix=h['retained_prefix']
        blockers=[];states=[]
        for i,step in enumerate(steps):
            interval=candidate['execution']['schedule'][i]
            start=milliseconds(interval['start_s']);end=milliseconds(interval['end_s'])
            retained=i<prefix
            kind=('retained_completed_output' if end<=now else 'retained_in_progress_forecast') if retained else 'pending_original_execution'
            states.append(dict(stage_index=i,members=deepcopy(step['members']),role=step['role'],
                               required_capabilities=deepcopy(step['required_capabilities']),retained=retained,kind=kind,
                               original_start_ms=start,original_end_ms=end))
            if not retained:
                hit=sorted(set(step['members'])&failed)
                if hit:blockers.append(dict(kind='failed_executor',stage_index=i,resources=hit))
        for message in candidate['execution']['messages']:
            if message['stage_index']>=prefix:
                resources=[message['from_member'],*message['route']['via'],message['to_member']]
                hit=sorted(set(resources)&failed)
                if hit:blockers.append(dict(kind='failed_handoff',stage_index=message['stage_index'],resources=hit))
        if h['completed_before_event']==len(steps):finished.add(task)
        if blockers:direct.add(task)
        tasks[task]=dict(original_candidate_id=h['original_candidate_id'],retained_prefix=prefix,
                         completed_before_event=h['completed_before_event'],stages=states,direct_blockers=blockers)
    blocked=set(direct)
    dependencies=normal['search_scene'].get('dependencies',[])
    while True:
        added={d['after'] for d in dependencies if d['before'] in blocked and d['after'] not in finished}
        if added<=blocked:break
        blocked.update(added)
    for task,row in tasks.items():
        row['blocked_by_tasks']=sorted({d['before'] for d in dependencies if d['after']==task and d['before'] in blocked}) if task not in finished else []
        row['completion_status']='unable_to_complete' if task in blocked else 'completable_under_original_assignment'
        row['fdna_terminal_state']=None
    # Recovery policy weights rank scheduling criteria (cost/time/accuracy),
    # not task targets. The reference helper requires task weights only to
    # return a completion-loss scalar; discard that scalar in this audit.
    reference=fixed_at_event(normal,event,failed,{t:1/len(tasks) for t in tasks})
    require(blocked==set(reference['unable_to_complete_tasks']) and finished==set(reference['completed_before_event']),
            '逐环节及交接检查与原固定分配核验不一致')
    # Selected recovery uses the identical historical prefix. A replacement
    # must not claim additional work was retained just to improve its score.
    if recovery['ranked_plans']:
        selected=recovery['ranked_plans'][0]['network']['tasks']
        require(set(selected)==set(tasks),'恢复与固定分配的任务范围不一致')
        for task,row in tasks.items():
            require(selected[task]['retained_prefix']==row['retained_prefix'],'两组保留工作边界不一致')
    result=dict(format_version='timed-fixed-output-baseline-1.0',status='availability_audited_fdna_pending',
                recovery_sha256=digest(recovery),normal_sha256=digest(normal),event=deepcopy(event),
                retention_policy=deepcopy(recovery['effective_policy']),failed_roles=sorted(failed),tasks=tasks,
                directly_blocked_tasks=sorted(direct),unable_to_complete_tasks=sorted(blocked),
                completable_tasks=sorted(set(tasks)-blocked),completed_tasks=sorted(finished),
                independent_verification=dict(status='passed',method='original_stage_and_handoff_scan_vs_fixed_at_event'),
                weighted_effectiveness=None,recovery_gain=None,
                pending=['review fixed-assignment output metric and dependencies',
                         'register SE and dependency parameters for outputs still producible',
                         'explicitly review treatment of absent task outputs before numerical comparison'],
                scope='same event, normal assignment and engine-approved retained work; no replacement, no static-loss baseline')
    result['result_sha256']=digest(result)
    return result


def verify(recovery,result):
    require(result==build(recovery),'固定分配基线记录与重算不一致')
    return dict(status='passed',scope='timed_output_availability_only',fdna_comparison='pending')

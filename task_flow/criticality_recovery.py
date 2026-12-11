"""Timed physical-member outages using the existing recovery planner/auditor."""
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
import json
import math
from zipfile import ZipFile, ZIP_DEFLATED

from .contracts import require
from .failure_recovery import run_failure_recovery, _failed, _history, _templates
from .failure_recovery_verify import verify_failure_recovery
from .joint_identity import sha
from .member_network import physical_id
from .team_execution import milliseconds


def fixed_at_event(normal, event, failed, weights):
    """Existing retention boundary, shared by both physical recovery adapters."""
    histories = _history(normal, event, failed)
    fixed_blocked=set();finished=set()
    for task,h in histories.items():
        chain=normal['source_report']['candidates'][h['original_candidate_id']]
        if h['completed_before_event']==len(chain['plan']['steps']):finished.add(task)
        future=[a for a in _templates(normal,chain) if a['stage_index']>=h['retained_prefix']]
        if any(set(a['resources']) & failed for a in future):fixed_blocked.add(task)
    changed=True
    while changed:
        changed=False
        for dependency in normal['search_scene'].get('dependencies',[]):
            if dependency['before'] in fixed_blocked and dependency['after'] not in fixed_blocked|finished:
                fixed_blocked.add(dependency['after']);changed=True
    return dict(completed_before_event=sorted(finished),unable_to_complete_tasks=sorted(fixed_blocked),
                completable_tasks=sorted(set(weights)-fixed_blocked),
                weighted_completion_loss=math.fsum(weights[t] for t in fixed_blocked),
                interpretation='frozen assignments with the same engine retention/handoff boundary; no replacement')


def compare_recovery(normal, graph, analysis, scenario, *, progress=None):
    require(normal.get('organization_mode') == 'primary_standby',
            'timed recovery currently requires the existing primary_standby report; joint-planning graphs support fixed loss only')
    require(analysis['graph_hash'] == sha(graph) and graph['source_report_sha256'] == sha(normal),
            'normal network/analysis binding mismatch')
    require(set(scenario) <= {'format_version', 'observed_at_s', 'policy', 'members'} and
            {'format_version', 'observed_at_s', 'policy'} <= set(scenario), 'invalid recovery comparison fields')
    require(scenario['format_version'] == 'member-recovery-comparison-1.0', 'unsupported recovery comparison')
    now = milliseconds(scenario['observed_at_s'])
    policy = scenario['policy']
    require(isinstance(policy, dict), 'explicit existing-engine recovery policy required')
    chosen = scenario.get('members', analysis['used_members'])
    require(isinstance(chosen, list) and chosen and len(chosen) == len(set(chosen))
            and set(chosen) <= set(analysis['used_members']), 'recovery members must be unique used physical IDs')
    roles = {m['id']: m['role_ids'] for m in graph['members']}
    expected = {a['id']: physical_id(a) for a in normal['search_scene']['artifacts']}
    weights = analysis['config']['task_weights']
    normal_finish=max(normal['source_report']['candidates'][cid]['execution']['schedule'][-1]['end_s']
                      for cid in normal['selected_candidate_ids'])
    rows, reports = [], {}
    for member in chosen:
        if progress:progress(member,'running')
        event = dict(format_version='failure-event-1.0', event_id='member-analysis-' + sha([member, scenario])[:24],
                     kind='resource_unavailable', observed_at_s=scenario['observed_at_s'],
                     failed_artifacts=[sorted(roles[member])[0]], source_refs=['member-recovery-comparison'])
        failed = _failed(normal['search_scene'], event)
        require(failed == {role for role, owner in expected.items() if owner == member}, 'whole-member expansion disagrees with source identity')
        fixed = fixed_at_event(normal, event, failed, weights)
        fixed_blocked = set(fixed['unable_to_complete_tasks'])
        report = run_failure_recovery(normal, event, deepcopy(policy))
        audit = verify_failure_recovery(report)
        require(audit['status'] == 'passed', 'recovery independent verification failed: ' + audit.get('reason', ''))
        report['independent_verification'] = audit
        # Full recovery reports embed the normal source. Keep lossless archives
        # rather than retaining many large, duplicated JSON trees in memory.
        stream=BytesIO()
        with ZipFile(stream,'w',ZIP_DEFLATED,compresslevel=6) as archive:
            archive.writestr('failure_recovery.json',json.dumps(report,ensure_ascii=False,allow_nan=False))
        reports[member] = stream.getvalue()
        best = report['ranked_plans'][0] if report['ranked_plans'] else None
        complete = report['status'] in ('recovery_selected', 'unaffected')
        row = dict(member=member, expanded_failed_roles=sorted(failed),
            event=event, fixed_at_same_event=fixed,
            recovery_status=report['status'], recovery_optimality=report['optimality'], search=report['search'],
            full_network_recovered=complete if report['status'] != 'undetermined' else None,
            partial_recovery_scope='engine searches complete networks; absence of a full plan does not prove every task unrecoverable',
            verification=audit, source_candidate_pool_hash=sha(sorted(normal['source_report']['candidates'])))
        if best:
            finish=max(t['end_ms'] for t in best['network']['tasks'].values())/1000
            row['selected_recovery'] = dict(configuration_id=best['configuration_id'],
                completed_tasks=sorted(best['network']['tasks']),
                completion_time_s=finish,
                completion_delay_s=float(Decimal(str(finish))-Decimal(str(normal_finish))),
                recovery_latency_s=best['recovery_latency_s'], cumulative_cost=best['total_cost'],
                additional_cost=float(Decimal(str(best['total_cost']))-Decimal(str(normal['network']['cost_per_execution']))),
                scenario_score=best['score'], normal_score_not_comparable=True,
                weighted_completion_gain_over_fixed=math.fsum(weights[t] for t in fixed_blocked))
        rows.append(row)
        if progress:progress(member,report['status'])
    result = dict(format_version='member-recovery-comparison-report-1.0', graph_hash=sha(graph),
        normal_report_sha256=sha(normal), event_time_ms=now, scenario=deepcopy(scenario), rows=rows,
        normal_completion_time_s=normal_finish,cost_unit=normal['search_scene']['policies']['cost_unit'],
        scope='whole-member single-outage scenarios; same event time for fixed versus recovery; existing candidate and scheduling limits apply',
        comparison_notes=['Stage-2A static removal in the main analysis assumes persistent loss over the whole plan.',
                          'This timed comparison instead retains completed work according to the existing recovery policy.',
                          'Different members can have different progress at the same detection time; this is not a pure topology effect.',
                          'Recovery event policies, costs and normalization are unchanged; static standby order is not used as the answer.'])
    restored=[r for r in rows if r['recovery_status']=='recovery_selected']
    result['difficulty_comparison']=dict(
        no_full_recovery_in_candidate_set=[r['member'] for r in rows if r['recovery_status']=='no_recovery_in_declared_candidate_set'],
        unresolved=[r['member'] for r in rows if r['recovery_status']=='undetermined'],
        unaffected_at_event=[r['member'] for r in rows if r['recovery_status']=='unaffected'],
        recovered_by_largest_completion_delay=[r['member'] for r in sorted(restored,key=lambda r:(-r['selected_recovery']['completion_delay_s'],r['member']))],
        recovered_by_largest_additional_cost=[r['member'] for r in sorted(restored,key=lambda r:(-r['selected_recovery']['additional_cost'],r['member']))],
        interpretation='separate delay and cost comparisons among selected recoveries; unresolved cases are not ranked as unrecoverable')
    result['result_hash'] = sha(result)
    return result, reports

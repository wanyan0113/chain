"""Recovery ledger audit, independent scoring and bounded configuration replay."""
from copy import deepcopy
from decimal import Decimal
from itertools import product
import math

from .contracts import require
from .joint_identity import sha
from .team_execution import milliseconds
from . import failure_recovery as recovery
from design.plans import resource_conflicts


def _money(values):
    return float(sum((Decimal(str(v)) for v in values), Decimal(0)))


def _audit_network(network, normal, event, policy, histories, failed, ids):
    scene = normal['search_scene']
    artifacts = {a['id']: a for a in scene['artifacts']}
    source = normal['source_report']
    candidates = {source['candidates'][c]['task']: source['candidates'][c] for c in ids}
    require(set(network['tasks']) == set(candidates), 'recovery task coverage changed')
    uses = []
    def reserve(action):
        if action['end_ms'] <= action['start_ms']:
            return
        for n in action['resources']:
            uses.append(dict(artifact=n, capacity=1, inventory=action['inventory'].get(n, 0),
                             start_s=action['start_ms']/1000,
                             end_s=(action['end_ms']+milliseconds(artifacts[n]['cooldown_s']))/1000))
    for task, h in histories.items():
        require(network['tasks'][task]['history'] == h['actions'], 'pre-failure/committed history changed')
        for action in h['actions']:
            if set(action['resources']) & failed:
                require(action['end_ms'] <= milliseconds(event['observed_at_s']), 'failed action kept running after detection')
            reserve(action)
    affected = recovery._affected(normal, event, failed)
    for task in recovery._task_order(scene, candidates):
        plan, h = network['tasks'][task], histories[task]
        candidate = candidates[task]
        original = source['candidates'][h['original_candidate_id']]
        prefix = h['retained_prefix']
        require(plan['candidate_id'] == candidate['candidate_id'] and plan['original_candidate_id'] == original['candidate_id'] and
                plan['retained_prefix'] == prefix and plan['completed_before_event'] == h['completed_before_event'], 'recovery provenance changed')
        templates, switches = [], []
        if affected:
            for i in range(prefix, len(candidate['plan']['steps'])):
                before = original['plan']['steps'][i]['members'][0]
                after = candidate['plan']['steps'][i]['members'][0]
                broken = any(set(m['route']['via']) & failed for m in original['execution']['messages'] if m['stage_index'] == i)
                if before != after or broken:
                    templates.append(dict(kind='switch', task_id=task, stage_index=i,
                        source_candidate_id=candidate['candidate_id'], resources=[after], inventory={},
                        duration_ms=milliseconds(policy['switch_time_s']), cost=policy['switch_cost']['value'],
                        from_member=before, to_member=after, reason='member_replacement' if before != after else 'relay_reroute'))
                templates.extend(a for a in recovery._templates(normal, candidate) if a['stage_index'] == i)
        else:
            templates = [a for a in recovery._templates(normal, original) if a['normal_start_ms'] >= milliseconds(event['observed_at_s'])]
        require(len(templates) == len(plan['future_actions']), 'missing/extra recovery action')
        declared_start = milliseconds(next(t for t in scene['tasks'] if t['id'] == task)['start_s'])
        clock = max(h['ready_ms'], declared_start)
        if prefix < len(candidate['plan']['steps']):
            clock = max([clock] + [network['tasks'][d['before']]['end_ms']+milliseconds(d['gap_s'])
                                   for d in scene.get('dependencies', []) if d['after'] == task])
        stages = [dict(stage_index=i, member=s['members'][0],
                       start_ms=milliseconds(original['execution']['schedule'][i]['start_s']),
                       end_ms=milliseconds(original['execution']['schedule'][i]['end_s']), retained=True)
                  for i, s in enumerate(original['plan']['steps'][:prefix])]
        if not affected:
            stages = [dict(stage_index=i, member=s['members'][0],
                           start_ms=milliseconds(original['execution']['schedule'][i]['start_s']),
                           end_ms=milliseconds(original['execution']['schedule'][i]['end_s']), retained=i < prefix)
                      for i, s in enumerate(original['plan']['steps'])]
        for template, action in zip(templates, plan['future_actions']):
            require(all(action[k] == v for k, v in template.items()), 'recovery action differs from bound member/route data')
            require(not action['aborted'] and not set(action['resources']) & failed, 'future action uses a failed resource')
            require(action['end_ms']-action['start_ms'] == template['duration_ms'], 'recovery action duration changed')
            if affected:
                require(action['start_ms'] >= clock and action['origin'] == 'recovery', 'recovery starts before readiness')
                clock = action['end_ms']
            else:
                require(action['start_ms'] == template['normal_start_ms'] and action['end_ms'] == template['normal_end_ms'] and
                        action['origin'] == 'unchanged_normal', 'unaffected plan was changed')
            require(action['attempt_id'] == 'recovery-action-' + sha({k: v for k, v in action.items() if k != 'attempt_id'}), 'action identity changed')
            reserve(action)
            if affected and action['kind'] == 'stage':
                stages.append(dict(stage_index=action['stage_index'], member=action['member'],
                                   start_ms=action['start_ms'], end_ms=action['end_ms'], retained=False))
            if action['kind'] == 'switch':
                switches.append(dict(stage_index=action['stage_index'], from_member=action['from_member'],
                                     to_member=action['to_member'], reason=action['reason'],
                                     setup_start_s=action['start_ms']/1000, setup_end_s=action['end_ms']/1000))
        require(plan['stages'] == stages and plan['switches'] == switches and plan['end_ms'] == stages[-1]['end_ms'], 'stage/switch ledger changed')
        quality = 1.0
        for i in range(len(stages)):
            cid = original['candidate_id'] if i < prefix else candidate['candidate_id']
            quality *= normal['raw_metrics'][cid]['stages'][i]['accuracy']
        incurred = _money(a['cost'] for a in h['actions'])
        future = _money(a['cost'] for a in plan['future_actions'])
        require(plan['incurred_cost'] == incurred and plan['future_cost'] == future and
                plan['metrics'] == dict(time=(plan['end_ms']-declared_start)/1000, accuracy=quality, cost=_money([incurred, future])),
                'recovery time, quality or spent cost changed')
        if task in policy['deadlines_s']:
            require(plan['end_ms'] <= milliseconds(policy['deadlines_s'][task]), 'recovery misses deadline')
    require(network['resource_usage'] == uses and not resource_conflicts([dict(plan=dict(resource_usage=uses))], scene), 'recovery resources changed or conflict')
    require(network['total_cost'] == _money(p['metrics']['cost'] for p in network['tasks'].values()) and
            network['recovery_latency_s'] == max(0, max(p['end_ms'] for p in network['tasks'].values())-milliseconds(event['observed_at_s']))/1000,
            'recovery network totals changed')


def verify_failure_recovery(report, *, max_reference_configurations=10000):
    try:
        return _verify(report, max_reference_configurations)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        return dict(status='failed', reason=str(exc))


def _verify(report, limit):
    from .team_optimization_verify import verify_team_optimization
    require(type(limit) is int and limit > 0, 'invalid recovery reference budget')
    require(report['format_version'] == recovery.VERSION and report['execution_confirmed'] is False and
            report['application_scope'] == 'event_driven_planning_simulation_only' and
            report['domain_validity'] == 'pending' and report['global_optimality'] == 'not_proven', 'unsupported recovery claims')
    snap = report['input_snapshot']
    normal, event, raw_policy = snap['normal_report'], snap['event'], snap['policy']
    require(report['input_hash'] == sha(snap), 'recovery input binding changed')
    require(report['result_hash'] == sha({k: v for k, v in report.items() if k not in ('result_hash', 'independent_verification')}), 'recovery result hash changed')
    policy = recovery._validate(normal, event, raw_policy)
    require(report['effective_policy'] == policy and report['normal_network_unchanged'] is True, 'recovery policy changed')
    checked = verify_team_optimization(normal)
    require(checked['status'] == 'passed' and report['normal_verification'] == checked, 'normal network verification changed')
    failed = recovery._failed(normal['search_scene'], event)
    histories = recovery._history(normal, event, failed)
    affected = recovery._affected(normal, event, failed)
    domains, variant_complete = recovery._variant_domains(normal, policy, histories, failed) if affected else \
        ({t: [h['original_candidate_id']] for t, h in histories.items()}, True)
    require(report['expanded_failed_artifacts'] == sorted(failed) and report['candidate_domains'] == domains and
            report['event_affects_planned_execution'] == affected and
            report['source_candidate_search_complete'] == normal['source_report']['candidate_search_complete'], 'failure scope or candidate coverage changed')
    tasks = sorted(domains)
    total = math.prod(len(domains[t]) for t in tasks)
    rows = report['checked_configurations']
    require(len(rows) == min(total, policy['max_networks']), 'recovery configurations omitted/added')
    rejected, unresolved = {}, 0
    feasible = [r for r in rows if r['status'] == 'feasible']
    for row in rows:
        if row['status'] != 'feasible':
            rejected[row['reason']] = rejected.get(row['reason'], 0)+1
            unresolved += row['status'] == 'undetermined'
    complete = variant_complete and len(rows) == total and unresolved == 0
    require(report['search'] == dict(variant_search_complete=variant_complete, total_configurations=total,
                checked=len(rows), feasible=len(feasible), rejected=rejected, unresolved=unresolved, complete=complete), 'recovery search/proof statistics changed')
    normal_binding = sha(normal)
    replayed = 0
    for i, ids in enumerate(product(*(domains[t] for t in tasks))):
        if i >= len(rows) or i >= limit:
            break
        row = rows[i]
        expected_id = 'recovery-plan-' + sha(dict(event=event, policy=policy, candidate_ids=list(ids), normal_binding=normal_binding))
        require(row['candidate_ids'] == list(ids) and row['configuration_id'] == expected_id, 'recovery candidate identity/order changed')
        try:
            network, reason = recovery._simulate(normal, event, policy, histories, failed, ids)
        except recovery.ScheduleLimit:
            network, reason = None, 'schedule_check_limit'
        if network is None:
            require(row['status'] == ('undetermined' if reason == 'schedule_check_limit' else 'rejected') and row['reason'] == reason, 'recovery rejection changed')
        else:
            require(row['status'] == 'feasible' and row['metrics_by_task'] == {t: network['tasks'][t]['metrics'] for t in tasks} and
                    row['total_cost'] == network['total_cost'] and row['recovery_latency_s'] == network['recovery_latency_s'], 'recovery configuration metrics changed')
        replayed += 1
    bounds = {t: {k: dict(min=min(r['metrics_by_task'][t][k] for r in feasible), max=max(r['metrics_by_task'][t][k] for r in feasible))
                  for k in ('time', 'accuracy', 'cost')} for t in tasks} if feasible else {}
    require(report['evaluation_bounds'] == bounds, 'recovery normalization pool changed')
    for row in feasible:
        scores, norm = {}, {}
        for task in tasks:
            norm[task] = {}
            for metric, weight in policy['weights'].items():
                lo, hi = bounds[task][metric]['min'], bounds[task][metric]['max']
                value = row['metrics_by_task'][task][metric]
                require(type(value) in (int, float) and math.isfinite(value) and value >= 0, 'invalid recovery metric')
                require(metric != 'accuracy' or value <= 1, 'invalid recovery quality')
                norm[task][metric] = .5 if lo == hi else ((value-lo)/(hi-lo) if metric == 'accuracy' else 1-(value-lo)/(hi-lo))
            scores[task] = sum(policy['weights'][k]*norm[task][k] for k in policy['weights'])
        require(row['normalized_by_task'] == norm and row['scores_by_task'] == scores and row['score'] == sum(scores.values())/len(tasks), 'recovery scores changed')
    ordered = sorted(feasible, key=lambda r: (-r['score'], r['recovery_latency_s'], r['total_cost'], tuple(r['candidate_ids'])))
    ranked = report['ranked_plans']
    require(len(ranked) == min(len(ordered), policy['top_k']), 'recovery ranking coverage changed')
    for i, plan in enumerate(ranked):
        require({k: v for k, v in plan.items() if k not in ('network', 'rank')} == ordered[i] and plan['rank'] == i+1,
                'recovery ranking changed')
        _audit_network(plan['network'], normal, event, policy, histories, failed, plan['candidate_ids'])
        expected, reason = recovery._simulate(normal, event, policy, histories, failed, plan['candidate_ids'])
        require(reason is None and plan['network'] == expected, 'recovery scheduling policy changed')
    expected_status = ('unaffected' if ranked and not affected else 'recovery_selected' if ranked else
                       'no_recovery_in_declared_candidate_set' if complete else 'undetermined')
    optimality = 'not_applicable' if ranked and not affected else \
                 ('candidate_set_optimum' if ranked else 'candidate_set_infeasible') if complete else 'not_proven'
    require(report['status'] == expected_status and report['optimality'] == optimality and
            report['selected_plan_id'] == (ranked[0]['configuration_id'] if ranked else None), 'recovery selection/proof changed')
    require(report['stage_recovery_options'] == (recovery._stage_options(ordered, normal, histories, failed, policy['top_k']) if affected else []),
            'stage recovery priority changed')
    state = dict(event_id=event['event_id'], observed_at_s=event['observed_at_s'], failed_artifacts=sorted(failed),
                 application_status=('unchanged' if not affected else 'recovery_plan_applied') if ranked else 'not_applied',
                 active_assignments={t: [dict(stage_index=s['stage_index'], artifact=s['member'],
                                      status='in_progress_preserved' if s['retained'] else 'scheduled_recovery')
                                     for s in p['stages'] if s['end_ms'] > milliseconds(event['observed_at_s'])]
                                     for t, p in ranked[0]['network']['tasks'].items()} if ranked else {},
                 switch_log=[dict(task_id=t, status='scheduled_in_simulation', **s)
                             for t, p in ranked[0]['network']['tasks'].items() for s in p['switches']] if ranked else [])
    require(report['simulation_state'] == state, 'simulation active assignments or transitions changed')
    return dict(status='passed', scope='independent_selected_ledger_and_score_audit_with_bounded_configuration_replay',
                reference_configurations=replayed, reference_complete=replayed == len(rows),
                optimality_verified=replayed == len(rows) and complete and affected,
                real_device_execution_verified=False)

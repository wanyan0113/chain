"""Event-driven recovery planning/simulation for generic primary networks.

Preserve completed and healthy in-flight work, account for aborted attempts,
then rank joint recovery configurations under a declared earliest-fit policy.
This module has no device-control or case-specific entry point.
"""
from collections import Counter
from copy import deepcopy
from decimal import Decimal
from itertools import product
import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator

from .contracts import require
from .joint_identity import canonical, sha
from .primary_standby import enabled, _physical
from .team_execution import milliseconds
from design.plans import resource_conflicts

VERSION = 'task-flow-failure-recovery-1.0'


def summary_lines(report):
    lines = ['# 故障恢复方案排序', '',
             f"状态：{report['status']}；最优性：{report['optimality']}",
             '范围：已有候选集、声明的固定调度策略；不保证全局最优。',
             '仅规划仿真，不代表真实设备已切换。正常方案不被覆盖。',
             '以下按整网恢复方案排序；不能独立拼接不同方案的环节备用。', '']
    for row in report['ranked_plans']:
        lines.append(f"- 第 {row['rank']} 名：{row['configuration_id']}；评分 {row['score']:.6f}；"
                     f"恢复耗时 {row['recovery_latency_s']} 秒；累计成本 {row['total_cost']}")
    lines += ['', '搜索记录：' + json.dumps(report['search'], ensure_ascii=False), '']
    return lines


def _sum(values):
    result = float(sum((Decimal(str(v)) for v in values), Decimal(0)))
    require(math.isfinite(result), 'non-finite recovery cost')
    return result


def _schema(value, name):
    schema = json.loads(Path(__file__).with_name(name).read_text(encoding='utf-8'))
    errors = list(Draft202012Validator(schema).iter_errors(value))
    require(not errors, 'invalid ' + name + ': ' + '; '.join(e.message for e in errors[:3]))
    canonical(value)


def _validate(normal, event, policy):
    _schema(event, 'failure_event.schema.json')
    _schema(policy, 'failure_recovery.schema.json')
    source = normal['source_report']
    config = source['input_snapshot']['config']
    require(enabled(config) and normal['selected_candidate_ids'], 'recovery requires a selected primary-mode normal network')
    require('execution' in config, 'recovery requires member-timed execution; fixed schedules are not silently rescheduled')
    scene = normal['search_scene']
    ids = {a['id'] for a in scene['artifacts']}
    require(set(event['failed_artifacts']) <= ids, 'failure event references unknown artifacts')
    require(policy['switch_cost']['unit'] == scene['policies']['cost_unit'], 'switch cost unit mismatch')
    require(all(s.strip() for s in event['source_refs'] + policy['source_refs']), 'empty event/policy provenance')
    milliseconds(event['observed_at_s']); milliseconds(policy['switch_time_s'])
    effective = deepcopy(policy)
    effective.setdefault('deadlines_s', {})
    effective.setdefault('weights', deepcopy(normal['weights']))
    require(set(effective['deadlines_s']) <= {t['id'] for t in scene['tasks']}, 'deadline references unknown task')
    for value in effective['deadlines_s'].values():
        milliseconds(value)
    require(math.isclose(sum(effective['weights'].values()), 1, rel_tol=0, abs_tol=1e-9), 'recovery weights must sum to 1')
    return effective


def _failed(scene, event):
    artifacts = {a['id']: a for a in scene['artifacts']}
    identities = {_physical(artifacts[n])[0] for n in event['failed_artifacts']}
    return {n for n, a in artifacts.items() if _physical(a)[0] in identities}


def _templates(normal, candidate):
    """Read validated atomic stages/messages, without reinterpreting accuracy."""
    scene = normal['search_scene']
    artifacts = {a['id']: a for a in scene['artifacts']}
    raw = normal['raw_metrics'][candidate['candidate_id']]['stages']
    messages = candidate['execution']['messages']
    result = []
    for i, stage in enumerate(candidate['plan']['steps']):
        require(len(stage['members']) == 1, 'recovery does not combine simultaneous stage members')
        for message in (m for m in messages if m['stage_index'] == i):
            nodes = [message['from_member'], *message['route']['via'], message['to_member']]
            result.append(dict(kind='message', task_id=candidate['task'], stage_index=i,
                               source_candidate_id=candidate['candidate_id'], resources=nodes,
                               inventory={n: int(artifacts[n]['consumable']) for n in message['route']['via']},
                               duration_ms=milliseconds(message['end_s'])-milliseconds(message['start_s']),
                               cost=message['relay_cost'], route=deepcopy(message['route']),
                               from_member=message['from_member'], to_member=message['to_member'],
                               normal_start_ms=milliseconds(message['start_s']), normal_end_ms=milliseconds(message['end_s'])))
        n = stage['members'][0]
        interval = candidate['execution']['schedule'][i]
        result.append(dict(kind='stage', task_id=candidate['task'], stage_index=i,
                           source_candidate_id=candidate['candidate_id'], resources=[n],
                           inventory={n: int(artifacts[n]['consumable'])},
                           duration_ms=milliseconds(interval['end_s'])-milliseconds(interval['start_s']),
                           cost=raw[i]['cost'], member=n, accuracy=raw[i]['accuracy'],
                           normal_start_ms=milliseconds(interval['start_s']), normal_end_ms=milliseconds(interval['end_s'])))
    for i, a in enumerate(result):
        a['ordinal'] = i
    return result


def _record(template, start, end, origin, *, aborted=False):
    result = deepcopy(template)
    result.update(start_ms=start, end_ms=end, origin=origin, aborted=aborted)
    result['attempt_id'] = 'recovery-action-' + sha(result)
    return result


def _usage(action, artifacts):
    if action['end_ms'] == action['start_ms']:
        return []
    return [dict(artifact=n, capacity=1, inventory=action['inventory'].get(n, 0),
                 start_s=action['start_ms']/1000,
                 end_s=(action['end_ms']+milliseconds(artifacts[n]['cooldown_s']))/1000)
            for n in action['resources']]


def _history(normal, event, failed):
    """Event has priority over actions starting at the exact same instant."""
    now = milliseconds(event['observed_at_s'])
    source = normal['source_report']
    histories = {}
    for cid in normal['selected_candidate_ids']:
        chain = source['candidates'][cid]
        intervals = chain['execution']['schedule']
        completed = sum(milliseconds(s['end_s']) <= now for s in intervals)
        retained = completed
        if completed < len(intervals):
            interval = intervals[completed]
            if milliseconds(interval['start_s']) < now < milliseconds(interval['end_s']) and \
                    chain['plan']['steps'][completed]['members'][0] not in failed:
                retained += 1
        # A completed output is not proof that a failed last controller/sender
        # can perform the next handoff. Replay back to a live boundary.
        if retained < len(intervals):
            while retained and chain['plan']['steps'][retained-1]['members'][0] in failed:
                retained -= 1
        actions = []
        for template in _templates(normal, chain):
            start, end = template['normal_start_ms'], template['normal_end_ms']
            if start >= now:
                continue
            aborted = end > now and bool(set(template['resources']) & failed)
            actions.append(_record(template, start, now if aborted else end, 'before_or_at_detection', aborted=aborted))
        ready = max([now] + [a['end_ms'] for a in actions])
        histories[chain['task']] = dict(original_candidate_id=cid, completed_before_event=completed,
                                        retained_prefix=retained, ready_ms=ready, actions=actions)
    return histories


def _variant_domains(normal, effective, histories, failed):
    source = normal['source_report']
    domains, complete = {}, True
    for task, history in sorted(histories.items()):
        original = source['candidates'][history['original_candidate_id']]
        prefix = history['retained_prefix']
        stages = original['plan']['steps']
        if prefix == len(stages):
            domains[task] = [original['candidate_id']]
            continue
        unique = {}
        for cid, candidate in sorted(source['candidates'].items()):
            if candidate['task'] != task or candidate['flow_id'] != original['flow_id']:
                continue
            proposed = candidate['plan']['steps']
            if len(proposed) != len(stages):
                continue
            if any(a['members'] != b['members'] for a, b in zip(stages[:prefix], proposed[:prefix])):
                continue
            if any(a[k] != b[k] for a, b in zip(stages, proposed)
                   for k in ('step_instance_id', 'activity', 'role', 'required_capabilities', 'min_level')):
                continue
            if effective['pending_assignment_policy'] == 'failed_only' and any(
                    a['members'][0] not in failed and a['members'] != b['members']
                    for a, b in zip(stages[prefix:], proposed[prefix:])):
                continue
            future = [a for a in _templates(normal, candidate) if a['stage_index'] >= prefix]
            if any(set(a['resources']) & failed for a in future):
                continue
            signature = sha(dict(stages=[dict(members=s['members'], capabilities=s['required_capabilities'])
                                        for s in proposed[prefix:]],
                                 future=[{k: v for k, v in a.items() if k not in
                                          ('source_candidate_id', 'ordinal', 'normal_start_ms', 'normal_end_ms')}
                                         for a in future]))
            if signature not in unique:
                if len(unique) >= effective['max_variants_per_task']:
                    complete = False
                    break
                unique[signature] = cid
        domains[task] = sorted(unique.values())
    return domains, complete


def _task_order(scene, tasks):
    remaining, order = set(tasks), []
    deps = {(d['before'], d['after']) for d in scene.get('dependencies', [])}
    while remaining:
        ready = sorted(t for t in remaining if not any(b == t and a in remaining for a, b in deps))
        require(ready, 'cyclic task dependencies are not recoverable under this policy')
        order.append(ready[0])
        remaining.remove(ready[0])
    return order


class ScheduleLimit(Exception):
    pass


def _affected(normal, event, failed):
    return any(a['normal_end_ms'] > milliseconds(event['observed_at_s']) and set(a['resources']) & failed
               for cid in normal['selected_candidate_ids']
               for a in _templates(normal, normal['source_report']['candidates'][cid]))


def _unchanged(normal, event, effective, histories):
    now = milliseconds(event['observed_at_s'])
    artifacts = {a['id']: a for a in normal['search_scene']['artifacts']}
    plans, uses = {}, []
    for task, h in histories.items():
        c = normal['source_report']['candidates'][h['original_candidate_id']]
        future = [_record(a, a['normal_start_ms'], a['normal_end_ms'], 'unchanged_normal')
                  for a in _templates(normal, c) if a['normal_start_ms'] >= now]
        history = deepcopy(h['actions'])
        stages = [dict(stage_index=i, member=s['members'][0],
                       start_ms=milliseconds(c['execution']['schedule'][i]['start_s']),
                       end_ms=milliseconds(c['execution']['schedule'][i]['end_s']), retained=i < h['retained_prefix'])
                  for i, s in enumerate(c['plan']['steps'])]
        end = stages[-1]['end_ms']
        if task in effective['deadlines_s'] and end > milliseconds(effective['deadlines_s'][task]):
            return None, 'deadline_exceeded'
        spent, remaining = _sum(a['cost'] for a in history), _sum(a['cost'] for a in future)
        metrics = deepcopy(normal['raw_metrics'][c['candidate_id']]['metrics'])
        metrics.pop('cost_unit', None)
        metrics['cost'] = _sum([spent, remaining])
        plans[task] = dict(task_id=task, candidate_id=c['candidate_id'], original_candidate_id=c['candidate_id'],
                           completed_before_event=h['completed_before_event'], retained_prefix=h['retained_prefix'],
                           stages=stages, history=history, future_actions=future, switches=[], end_ms=end,
                           incurred_cost=spent, future_cost=remaining, metrics=metrics)
        uses.extend(u for a in history+future for u in _usage(a, artifacts))
    return dict(tasks=plans, resource_usage=uses, total_cost=_sum(p['metrics']['cost'] for p in plans.values()),
                recovery_latency_s=max(0, max(p['end_ms'] for p in plans.values())-now)/1000, schedule_checks=0), None


def _fit(template, ready, occupied, scene, artifacts, counter, limit):
    """Earliest feasible release-event slot under a fixed task priority."""
    duration = template['duration_ms']
    probe = _record(template, 0, duration, 'probe')
    if resource_conflicts([dict(plan=dict(resource_usage=_usage(probe, artifacts)))], scene):
        return None
    inventory = Counter()
    for r in occupied:
        inventory[r['artifact']] += r['inventory']
    for n, count in template['inventory'].items():
        if artifacts[n]['consumable'] and inventory[n] + count > artifacts[n]['inventory']:
            return None
    start = ready
    while True:
        counter[0] += 1
        if counter[0] > limit:
            raise ScheduleLimit()
        action = _record(template, start, start+duration, 'recovery')
        usage = _usage(action, artifacts)
        if not resource_conflicts([dict(plan=dict(resource_usage=occupied+usage))], scene):
            return action, usage
        releases = [milliseconds(r['end_s']) for r in occupied if milliseconds(r['end_s']) > start]
        if not releases:
            return None
        start = min(releases)


def _simulate(normal, event, effective, histories, failed, candidate_ids):
    if not _affected(normal, event, failed):
        require(set(candidate_ids) == set(normal['selected_candidate_ids']), 'unaffected event cannot change the normal plan')
        return _unchanged(normal, event, effective, histories)
    scene = normal['search_scene']
    source = normal['source_report']
    artifacts = {a['id']: a for a in scene['artifacts']}
    tasks = {t['id']: t for t in scene['tasks']}
    chosen = {source['candidates'][c]['task']: source['candidates'][c] for c in candidate_ids}
    occupied = [u for h in histories.values() for a in h['actions'] for u in _usage(a, artifacts)]
    counter, plans = [0], {}
    for task in _task_order(scene, chosen):
        history = histories[task]
        original = source['candidates'][history['original_candidate_id']]
        candidate = chosen[task]
        prefix = history['retained_prefix']
        all_stages = candidate['plan']['steps']
        future = [a for a in _templates(normal, candidate) if a['stage_index'] >= prefix]
        stage_records = [dict(stage_index=i, member=s['members'][0],
                              start_ms=milliseconds(original['execution']['schedule'][i]['start_s']),
                              end_ms=milliseconds(original['execution']['schedule'][i]['end_s']), retained=True)
                         for i, s in enumerate(original['plan']['steps'][:prefix])]
        clock = max(history['ready_ms'], milliseconds(tasks[task]['start_s']))
        if prefix < len(all_stages):
            clock = max([clock] + [plans[d['before']]['end_ms']+milliseconds(d['gap_s'])
                                   for d in scene.get('dependencies', []) if d['after'] == task])
        actions, switches = [], []
        for i in range(prefix, len(all_stages)):
            before = original['plan']['steps'][i]['members'][0]
            after = all_stages[i]['members'][0]
            broken_relay = any(set(m['route']['via']) & failed for m in original['execution']['messages'] if m['stage_index'] == i)
            if before != after or broken_relay:
                setup = dict(kind='switch', task_id=task, stage_index=i,
                             source_candidate_id=candidate['candidate_id'], resources=[after], inventory={},
                             duration_ms=milliseconds(effective['switch_time_s']), cost=effective['switch_cost']['value'],
                             from_member=before, to_member=after,
                             reason='member_replacement' if before != after else 'relay_reroute')
                placed = _fit(setup, clock, occupied, scene, artifacts, counter, effective['max_schedule_checks'])
                if placed is None:
                    return None, 'switch_resource_conflict'
                action, usage = placed
                actions.append(action); occupied.extend(usage); clock = action['end_ms']
                switches.append(dict(stage_index=i, from_member=before, to_member=after, reason=setup['reason'],
                                     setup_start_s=action['start_ms']/1000, setup_end_s=action['end_ms']/1000))
            for template in (a for a in future if a['stage_index'] == i):
                placed = _fit(template, clock, occupied, scene, artifacts, counter, effective['max_schedule_checks'])
                if placed is None:
                    return None, 'resource_or_inventory_conflict'
                action, usage = placed
                actions.append(action); occupied.extend(usage); clock = action['end_ms']
                if template['kind'] == 'stage':
                    stage_records.append(dict(stage_index=i, member=after, start_ms=action['start_ms'],
                                              end_ms=action['end_ms'], retained=False))
        end = stage_records[-1]['end_ms']
        if task in effective['deadlines_s'] and end > milliseconds(effective['deadlines_s'][task]):
            return None, 'deadline_exceeded'
        quality = 1.0
        for i in range(len(all_stages)):
            cid = original['candidate_id'] if i < prefix else candidate['candidate_id']
            quality *= normal['raw_metrics'][cid]['stages'][i]['accuracy']
        spent = _sum(a['cost'] for a in history['actions'])
        future_cost = _sum(a['cost'] for a in actions)
        plans[task] = dict(task_id=task, candidate_id=candidate['candidate_id'],
                           original_candidate_id=original['candidate_id'],
                           completed_before_event=history['completed_before_event'], retained_prefix=prefix,
                           stages=stage_records, history=deepcopy(history['actions']), future_actions=actions,
                           switches=switches, end_ms=end,
                           incurred_cost=spent, future_cost=future_cost,
                           metrics=dict(time=(end-milliseconds(tasks[task]['start_s']))/1000,
                                        accuracy=quality, cost=_sum([spent, future_cost])))
    require(not resource_conflicts([dict(plan=dict(resource_usage=occupied))], scene), 'recovery schedule has resource conflict')
    return dict(tasks=plans, resource_usage=occupied,
                total_cost=_sum(p['metrics']['cost'] for p in plans.values()),
                recovery_latency_s=max(0, max(p['end_ms'] for p in plans.values())-milliseconds(event['observed_at_s']))/1000,
                schedule_checks=counter[0]), None


def _freeze(rows, tasks, weights):
    bounds = {t: {k: dict(min=min(r['metrics_by_task'][t][k] for r in rows),
                             max=max(r['metrics_by_task'][t][k] for r in rows))
                  for k in ('time', 'accuracy', 'cost')} for t in tasks} if rows else {}
    for row in rows:
        scores, normalized = {}, {}
        for task in tasks:
            normalized[task] = {}
            for k in weights:
                low, high = bounds[task][k]['min'], bounds[task][k]['max']
                value = row['metrics_by_task'][task][k]
                normalized[task][k] = .5 if low == high else ((value-low)/(high-low) if k == 'accuracy' else 1-(value-low)/(high-low))
            scores[task] = sum(weights[k]*normalized[task][k] for k in weights)
        row.update(normalized_by_task=normalized, scores_by_task=scores, score=sum(scores.values())/len(tasks))
    return bounds


def _rank_key(row):
    return (-row['score'], row['recovery_latency_s'], row['total_cost'], tuple(row['candidate_ids']))


def _stage_options(rows, normal, histories, failed, limit):
    source = normal['source_report']
    result = []
    for task, h in sorted(histories.items()):
        original = source['candidates'][h['original_candidate_id']]
        for i in range(h['retained_prefix'], len(original['plan']['steps'])):
            previous = original['plan']['steps'][i]['members'][0]
            choices = {}
            for row in rows:  # already in whole-network rank order
                cid = next(c for c in row['candidate_ids'] if source['candidates'][c]['task'] == task)
                member = source['candidates'][cid]['plan']['steps'][i]['members'][0]
                if member not in choices:
                    choices[member] = dict(artifact=member, role='prior_primary' if member == previous else 'alternate',
                        best_configuration_id=row['configuration_id'], recovery_network_score=row['score'],
                        recovery_latency_s=row['recovery_latency_s'])
            result.append(dict(task_id=task, stage_index=i, previous_primary=previous,
                               requires_replacement=previous in failed,
                               options=[dict(item, rank=j+1) for j, item in enumerate(list(choices.values())[:limit])]))
    return result


def run_failure_recovery(normal_report, event, policy):
    from .team_optimization_verify import verify_team_optimization
    normal, event, policy = deepcopy(normal_report), deepcopy(event), deepcopy(policy)
    effective = _validate(normal, event, policy)
    check = verify_team_optimization(normal)
    require(check['status'] == 'passed', 'normal network verification failed: ' + check.get('reason', ''))
    failed = _failed(normal['search_scene'], event)
    histories = _history(normal, event, failed)
    affected = _affected(normal, event, failed)
    if affected:
        domains, variants_complete = _variant_domains(normal, effective, histories, failed)
    else:
        domains, variants_complete = {t: [h['original_candidate_id']] for t, h in histories.items()}, True
    tasks = sorted(domains)
    visited, feasible, rejected, unresolved = [], [], Counter(), 0
    total = math.prod(len(domains[t]) for t in tasks)
    normal_binding = sha(normal)
    for ids in product(*(domains[t] for t in tasks)):
        if len(visited) >= effective['max_networks']:
            break
        configuration_id = 'recovery-plan-' + sha(dict(event=event, policy=effective, candidate_ids=list(ids),
                                                      normal_binding=normal_binding))
        row = dict(configuration_id=configuration_id, candidate_ids=list(ids))
        try:
            network, reason = _simulate(normal, event, effective, histories, failed, ids)
        except ScheduleLimit:
            network, reason = None, 'schedule_check_limit'
            unresolved += 1
        if network is None:
            rejected[reason] += 1
            row.update(status='undetermined' if reason == 'schedule_check_limit' else 'rejected', reason=reason)
        else:
            row.update(status='feasible', metrics_by_task={t: network['tasks'][t]['metrics'] for t in tasks},
                       total_cost=network['total_cost'], recovery_latency_s=network['recovery_latency_s'])
            feasible.append(row)
        visited.append(row)
    complete = variants_complete and len(visited) == total and not unresolved
    bounds = _freeze(feasible, tasks, effective['weights'])
    ordered = sorted(feasible, key=_rank_key)
    ranked = []
    for rank, row in enumerate(ordered[:effective['top_k']], 1):
        network, reason = _simulate(normal, event, effective, histories, failed, row['candidate_ids'])
        require(network is not None, 'ranked recovery replay failed: ' + str(reason))
        ranked.append(dict(row, rank=rank, network=network))
    result = dict(format_version=VERSION, mode='primary_standby_recovery', execution_confirmed=False,
                  application_scope='event_driven_planning_simulation_only', domain_validity='pending',
                  input_snapshot=dict(normal_report=normal, event=event, policy=policy),
                  input_hash=sha(dict(normal_report=normal, event=event, policy=policy)), normal_verification=check,
                  normal_network_unchanged=True, effective_policy=effective,
                  expanded_failed_artifacts=sorted(failed), event_affects_planned_execution=affected,
                  status=('unaffected' if ranked and not affected else 'recovery_selected' if ranked else
                          'no_recovery_in_declared_candidate_set' if complete else 'undetermined'),
                  optimality='not_applicable' if ranked and not affected else
                             ('candidate_set_optimum' if ranked else 'candidate_set_infeasible') if complete else 'not_proven',
                  global_optimality='not_proven', optimality_scope='generated same-flow variants under fixed recovery scheduling policy',
                  source_candidate_search_complete=normal['source_report']['candidate_search_complete'],
                  candidate_domains=domains, checked_configurations=visited, evaluation_bounds=bounds,
                  ranked_plans=ranked, selected_plan_id=ranked[0]['configuration_id'] if ranked else None,
                  stage_recovery_options=_stage_options(ordered, normal, histories, failed, effective['top_k']) if affected else [],
                  search=dict(variant_search_complete=variants_complete, total_configurations=total,
                              checked=len(visited), feasible=len(feasible), rejected=dict(rejected), unresolved=unresolved,
                              complete=complete))
    result['simulation_state'] = dict(event_id=event['event_id'], observed_at_s=event['observed_at_s'],
        failed_artifacts=sorted(failed), application_status=('unchanged' if not affected else 'recovery_plan_applied') if ranked else 'not_applied',
        active_assignments={t: [dict(stage_index=s['stage_index'], artifact=s['member'],
                                    status='in_progress_preserved' if s['retained'] else 'scheduled_recovery')
                                for s in p['stages'] if s['end_ms'] > milliseconds(event['observed_at_s'])]
                            for t, p in ranked[0]['network']['tasks'].items()} if ranked else {},
        switch_log=[dict(task_id=t, status='scheduled_in_simulation', **s)
                    for t, p in ranked[0]['network']['tasks'].items() for s in p['switches']] if ranked else [])
    result['result_hash'] = sha(result)
    return result

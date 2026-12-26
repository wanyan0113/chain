"""Small independent reference for the explicit capacity-ledger contract.

Reconstructs demands from supplied authoritative work facts and explicit rules;
uses time-slice scans, not the production sweep. The native activity/path adapter
must independently establish those facts before this is a native verifier.
"""
from collections import defaultdict
from decimal import Decimal, localcontext
import json

from .capacity_ledger import (check, decimal_text, identity, interval, prepare,
                              quantity, validate_demands)


def _serialized(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _sum(values):
    values = list(values)
    if not values: return Decimal(0)
    with localcontext() as context:
        context.prec = max(28, max(v.adjusted() for v in values) -
                           min(v.as_tuple().exponent for v in values) + len(str(len(values))) + 3)
        return sum(values, Decimal(0))


def _work_facts(works):
    rows = []
    for w in works:
        rows.append({**w, 'participants': sorted(w['participants'], key=lambda p: p['participant_id'])})
    return _serialized(sorted(rows, key=lambda w: (w['scope_id'], w['work_id'])))


def reconstruct(resources, expected_works, rules):
    """Reference reconstruction: never invokes derive_demands or evaluate."""
    registry, _ = prepare(resources, expected_works)
    check(len(rules) == len(registry) and {x['resource_id'] for x in rules} == set(registry),
          'exactly one occupancy rule per capacity resource is required')
    output = []
    for w in expected_works:
        for p in w['participants']:
            for rule in rules:
                r = registry[rule['resource_id']]
                check(rule['group_by'] in {'work', 'participant', 'consumption'}, 'invalid grouping')
                check(type(rule['cooldown_ms']) is int and rule['cooldown_ms'] >= 0, 'invalid cooldown')
                if not (p['uid'] == r['uid'] and p['role'] in rule['roles'] and p['function'] in rule['functions']):
                    continue
                if rule['group_by'] == 'work':
                    actual_source = w['work_id']
                elif rule['group_by'] == 'participant':
                    actual_source = p['participant_id']
                else:
                    actual_source = p.get('consumption_ref')
                    check(isinstance(actual_source, str) and actual_source, 'missing consumption source')
                group = identity(w['scope_id'], r['resource_id'], w['work_id'], actual_source)
                segments = rule.get('segments', {}).get(w['work_id'])
                if segments is not None:
                    check(rule['cooldown_ms'] == 0, 'segmented cooldown must be explicit')
                    coverage = sorted(segments, key=lambda s: (s['start_ms'], s['end_ms']))
                    cursor = p['start_ms']
                    for part in coverage:
                        interval(part['start_ms'], part['end_ms'])
                        check(part['start_ms'] == cursor and part['end_ms'] > cursor, 'invalid slot partition')
                        cursor = part['end_ms']
                    check(cursor == p['end_ms'], 'incomplete slot partition')
                else:
                    segments = [dict(start_ms=p['start_ms'], end_ms=p['end_ms'], amount=rule['amount'])]
                for part in segments:
                    start, stop = part['start_ms'], part['end_ms']
                    if stop != start:
                        stop += rule['cooldown_ms']
                    output.append(dict(demand_id=identity(group, p['participant_id'], start, stop),
                        demand_group_id=group, scope_id=w['scope_id'], work_id=w['work_id'], uid=p['uid'],
                        capacity_resource_id=r['resource_id'], amount=decimal_text(quantity(part['amount'])),
                        unit=r['unit'], start_ms=start, end_ms=stop, participant_refs=[p['participant_id']],
                        policy_ref=r['policy_version'], source=p['source']))
    validate_demands(resources, expected_works, output)
    return output


def reference_evaluate(resources, works, demands):
    """Slow reference: directly select all active demands on each interval."""
    validate_demands(resources, works, demands)
    return _evaluate_validated(resources, demands)


def _reconstruct_and_evaluate(resources, works, rules):
    # reconstruct validates its fresh output before returning it to this scope.
    demands = reconstruct(resources, works, rules)
    return demands, _evaluate_validated(resources, demands)


def _evaluate_validated(resources, demands):
    rows = []
    for resource in sorted(resources, key=lambda r: r['resource_id']):
        ds = [d for d in demands if d['capacity_resource_id'] == resource['resource_id'] and
              d['start_ms'] != d['end_ms']]
        points = sorted({t for d in ds for t in (d['start_ms'], d['end_ms'])})
        peak = Decimal(0)
        conflicts, segments = [], []
        for start, end in zip(points, points[1:]):
            active = [d for d in ds if d['start_ms'] <= start < d['end_ms']]
            method = resource['aggregation']
            per_work = defaultdict(list)
            per_consumption = defaultdict(list)
            for d in active:
                wk = d['scope_id'], d['work_id']
                per_work[wk].append(quantity(d['amount']))
                per_consumption[wk + (d['demand_group_id'],)].append(quantity(d['amount']))
            if method == 'count_distinct_work':
                usage = Decimal(len(per_work))
            elif method == 'sum_work_slot_demands':
                check(all(min(v) == max(v) for v in per_work.values()), 'conflicting work-slot declarations')
                usage = _sum(v[0] for v in per_work.values())
            elif method == 'sum_demands':
                check(all(len(v) == 1 for v in per_consumption.values()), 'duplicate consumption descriptions')
                usage = _sum(quantity(d['amount']) for d in active)
            else:
                allow = resource.get('allow_differing_descriptions', False)
                check(type(allow) is bool, 'invalid differing-description policy')
                check(allow or all(min(v) == max(v) for v in per_consumption.values()),
                      'inconsistent consumption descriptions')
                usage = _sum(max(v) for v in per_consumption.values())
            peak = max(peak, usage)
            if usage:
                segments.append(dict(start_ms=start, end_ms=end, amount=decimal_text(usage)))
            if usage > quantity(resource['limit']):
                conflicts.append(dict(start_ms=start, end_ms=end, amount=decimal_text(usage),
                                      works=sorted(per_work)))
        rows.append(dict(resource_id=resource['resource_id'], uid=resource['uid'], kind=resource['kind'],
                         unit=resource['unit'], limit=decimal_text(quantity(resource['limit'])),
                         peak=decimal_text(peak), segments=segments, conflicts=conflicts))
    return dict(format_version='capacity-ledger-1.0', feasible=not any(r['conflicts'] for r in rows), resources=rows)


def verify(resources, expected_works, rules, reported_works, reported_demands, reported_result=None):
    """Reject omitted work/participants/demands and incorrectly assigned groups.

    expected_works must come from separately checked source actions, not be an
    alias of reported_works. No native-source coverage is claimed by this API.
    """
    try:
        prepare(resources, reported_works)
        check(_work_facts(expected_works) == _work_facts(reported_works), 'work or participant facts changed')
        expected = reconstruct(resources, expected_works, rules)
        key = lambda d: (d['scope_id'], d['demand_id'])
        check(_serialized(sorted(expected, key=key)) == _serialized(sorted(reported_demands, key=key)),
              'capacity demand omitted, duplicated or inconsistent with source policy')
        result = reference_evaluate(resources, expected_works, expected)
        if reported_result is not None:
            check(_serialized(result) == _serialized(reported_result), 'reported capacity result changed')
        return dict(status='passed', scope='explicit_work_facts_and_capacity_policy_only', result=result)
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return dict(status='failed', reason=str(exc))

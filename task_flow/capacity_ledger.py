"""Opt-in multi-role capacity model, independent of native execution/search.

Inputs are explicit, versioned facts and policies. Times are integer milliseconds;
quantities are integers or exact decimal strings (never binary floats). This
module neither schedules work nor infers communication occupancy policy.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json


VERSION = 'capacity-ledger-1.0'
AGGREGATIONS = {'count_distinct_work', 'sum_work_slot_demands',
                'sum_demands', 'max_per_demand_group_then_sum'}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def quantity(value):
    check(type(value) in (int, str), 'quantity must be an integer or exact decimal string')
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError('invalid quantity') from exc
    check(result.is_finite() and result >= 0, 'quantity must be finite and nonnegative')
    return result


def decimal_text(value):
    if not value:
        return '0'
    text = format(value, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def exact_sum(values):
    values = list(values)
    if not values:
        return Decimal(0)
    scale = min(v.as_tuple().exponent for v in values)
    largest = max(v.adjusted() for v in values)
    with localcontext() as context:
        context.prec = max(28, largest - scale + len(str(len(values))) + 3)
        return sum(values, Decimal(0))


def identity(*parts):
    """Stable local identity, not the proposed general ledger canonicalization."""
    payload = json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def interval(start, end):
    check(type(start) is int and type(end) is int and 0 <= start <= end,
          'interval must be nonnegative integer milliseconds with start <= end')


def prepare(resources, works):
    """Validate the minimal model; no missing-capacity or business-policy defaults."""
    registry = {}
    for r in resources:
        required = {'resource_id', 'uid', 'kind', 'unit', 'limit', 'aggregation', 'policy_version'}
        check(required <= r.keys(), 'incomplete capacity resource')
        check(set(r) <= required | {'allow_differing_descriptions'}, 'unknown capacity resource field')
        check(all(isinstance(r[k], str) and r[k] for k in
                  ('resource_id', 'uid', 'kind', 'unit', 'policy_version')), 'invalid resource identity')
        check(r['kind'] in {'work_slots', 'role', 'shared_group', 'custom'}, 'invalid resource kind')
        check(r['resource_id'] not in registry, 'duplicate capacity resource')
        check(r['aggregation'] in AGGREGATIONS, 'unknown aggregation')
        check(type(r.get('allow_differing_descriptions', False)) is bool,
              'allow_differing_descriptions must be boolean')
        quantity(r['limit'])
        registry[r['resource_id']] = r
    work_map = {}
    for w in works:
        required = {'scope_id', 'task_id', 'action_id', 'work_id', 'work_type',
                    'start_ms', 'end_ms', 'source', 'participants'}
        check(required <= w.keys(), 'incomplete work record')
        check(all(isinstance(w[k], str) and w[k] for k in
                  ('scope_id', 'task_id', 'action_id', 'work_id', 'work_type', 'source')),
              'invalid work identity or source')
        interval(w['start_ms'], w['end_ms'])
        key = w['scope_id'], w['work_id']
        check(key not in work_map, 'duplicate work identity in candidate scope')
        participants = {}
        check(isinstance(w['participants'], list) and w['participants'], 'work needs participants')
        for p in w['participants']:
            fields = {'participant_id', 'uid', 'role', 'function', 'start_ms', 'end_ms', 'source'}
            check(fields <= p.keys(), 'incomplete participant')
            check(all(isinstance(p[k], str) and p[k] for k in
                      ('participant_id', 'uid', 'role', 'function', 'source')), 'invalid participant identity')
            check(p['participant_id'] not in participants, 'duplicate participant identity')
            interval(p['start_ms'], p['end_ms'])
            check(w['start_ms'] <= p['start_ms'] <= p['end_ms'] <= w['end_ms'],
                  'participation lies outside work interval')
            participants[p['participant_id']] = p
        work_map[key] = w, participants
    return registry, work_map


def validate_demands(resources, works, demands):
    return _validate_demands(*prepare(resources, works), demands)


def _validate_demands(registry, work_map, demands):
    seen = set()
    for d in demands:
        fields = {'demand_id', 'demand_group_id', 'scope_id', 'work_id', 'uid',
                  'capacity_resource_id', 'amount', 'unit', 'start_ms', 'end_ms',
                  'participant_refs', 'policy_ref', 'source'}
        check(fields <= d.keys(), 'incomplete capacity demand')
        check(all(isinstance(d[k], str) and d[k] for k in
                  ('demand_id', 'demand_group_id', 'scope_id', 'work_id', 'uid',
                   'capacity_resource_id', 'unit', 'policy_ref', 'source')), 'invalid demand identity')
        check((d['scope_id'], d['demand_id']) not in seen, 'duplicate demand identity')
        seen.add((d['scope_id'], d['demand_id']))
        check(d['capacity_resource_id'] in registry, 'unknown capacity resource')
        r = registry[d['capacity_resource_id']]
        check(d['uid'] == r['uid'] and d['unit'] == r['unit'], 'resource owner or unit mismatch')
        check(d['policy_ref'] == r['policy_version'], 'capacity policy version mismatch')
        key = d['scope_id'], d['work_id']
        check(key in work_map, 'unknown work reference')
        _, participants = work_map[key]
        check(isinstance(d['participant_refs'], list) and d['participant_refs'] and
              len(d['participant_refs']) == len(set(d['participant_refs'])), 'invalid participant references')
        check(all(p in participants and participants[p]['uid'] == d['uid']
                  for p in d['participant_refs']), 'unknown or foreign participant reference')
        interval(d['start_ms'], d['end_ms'])
        quantity(d['amount'])
        if r['aggregation'] == 'count_distinct_work':
            check(quantity(d['amount']) == 1, 'count_distinct_work requires unit demands')
    return registry, work_map


def derive_demands(resources, works, rules):
    """Derive demands from retained participants under explicit resource rules.

    A rule selects roles/functions and declares grouping (work, participant or
    consumption), amount, cooldown and differing-description policy. Work-slot
    segments are explicit rule inputs, not inferred from role counts.
    """
    registry, work_map = prepare(resources, works)
    return _derive_demands(registry, work_map, works, rules)


def _derive_demands(registry, work_map, works, rules):
    check(len(rules) == len(registry) and {r['resource_id'] for r in rules} == set(registry),
          'exactly one occupancy rule per capacity resource is required')
    demands = []
    for rule in rules:
        required = {'resource_id', 'roles', 'functions', 'group_by', 'amount', 'cooldown_ms'}
        check(required <= rule.keys(), 'incomplete occupancy rule')
        check(set(rule) <= required | {'segments'}, 'unknown occupancy rule field')
        resource = registry[rule['resource_id']]
        check(isinstance(rule['roles'], list) and rule['roles'] and
              all(isinstance(x, str) and x for x in rule['roles']), 'explicit roles required')
        check(isinstance(rule['functions'], list) and rule['functions'] and
              all(isinstance(x, str) and x for x in rule['functions']), 'explicit functions required')
        check(rule['group_by'] in {'work', 'participant', 'consumption'}, 'invalid consumption grouping')
        check(type(rule['cooldown_ms']) is int and rule['cooldown_ms'] >= 0, 'invalid cooldown')
        quantity(rule['amount'])
        for w in works:
            for p in w['participants']:
                if (p['uid'] != resource['uid'] or p['role'] not in rule['roles'] or
                        p['function'] not in rule['functions']):
                    continue
                group = w['work_id'] if rule['group_by'] == 'work' else p['participant_id']
                if rule['group_by'] == 'consumption':
                    check(isinstance(p.get('consumption_ref'), str) and p['consumption_ref'],
                          'consumption grouping needs an independently resolvable source reference')
                    group = p['consumption_ref']
                segments = rule.get('segments', {}).get(w['work_id'])
                if segments is None:
                    segments = [dict(start_ms=p['start_ms'], end_ms=p['end_ms'], amount=rule['amount'])]
                else:
                    check(rule['cooldown_ms'] == 0, 'segmented demands need explicitly segmented cooldown')
                    ordered = sorted(segments, key=lambda s: (s['start_ms'], s['end_ms']))
                    cursor = p['start_ms']
                    for segment in ordered:
                        interval(segment['start_ms'], segment['end_ms']); quantity(segment['amount'])
                        check(segment['start_ms'] == cursor and segment['end_ms'] > cursor,
                              'slot segments must exactly partition participation, without gaps or overlaps')
                        cursor = segment['end_ms']
                    check(cursor == p['end_ms'], 'slot segments do not cover participation')
                for segment in segments:
                    start, end = segment['start_ms'], segment['end_ms']
                    # Empty participation keeps its factual record; no cooldown is invented.
                    if end > start:
                        end += rule['cooldown_ms']
                    group_id = identity(w['scope_id'], resource['resource_id'], w['work_id'], group)
                    demands.append(dict(
                        demand_id=identity(group_id, p['participant_id'], start, end),
                        demand_group_id=group_id, scope_id=w['scope_id'], work_id=w['work_id'],
                        uid=p['uid'], capacity_resource_id=resource['resource_id'],
                        amount=decimal_text(quantity(segment['amount'])), unit=resource['unit'],
                        start_ms=start, end_ms=end, participant_refs=[p['participant_id']],
                        policy_ref=resource['policy_version'], source=p['source']))
    _validate_demands(registry, work_map, demands)
    return demands


def _usage(active, aggregation, allow_differing=False):
    if aggregation == 'count_distinct_work':
        return Decimal(len({(d['scope_id'], d['work_id']) for d in active}))
    if aggregation == 'sum_demands':
        check(len({(d['scope_id'], d['work_id'], d['demand_group_id']) for d in active}) == len(active),
              'sum_demands requires independent normalized consumptions, not duplicate descriptions')
        return exact_sum(quantity(d['amount']) for d in active)
    buckets = defaultdict(list)
    for d in active:
        key = (d['scope_id'], d['work_id'])
        if aggregation == 'max_per_demand_group_then_sum':
            key += (d['demand_group_id'],)
        buckets[key].append(quantity(d['amount']))
    if aggregation == 'sum_work_slot_demands':
        check(all(len(set(values)) == 1 for values in buckets.values()),
              'conflicting simultaneous work-slot declarations')
        return exact_sum(values[0] for values in buckets.values())
    check(allow_differing or all(len(set(values)) == 1 for values in buckets.values()),
          'inconsistent descriptions of the same consumption')
    return exact_sum(max(values) for values in buckets.values())


def evaluate(resources, works, demands):
    """Production sweep: batch boundary events, then evaluate half-open slices."""
    registry, _ = validate_demands(resources, works, demands)
    return _evaluate(registry, demands)


def derive_and_evaluate(resources, works, rules):
    """Use one validated index for a single synchronous ledger construction."""
    registry, work_map = prepare(resources, works)
    demands = _derive_demands(registry, work_map, works, rules)
    return demands, _evaluate(registry, demands)


def _evaluate(registry, demands):
    by_resource = defaultdict(list)
    for d in demands:
        by_resource[d['capacity_resource_id']].append(d)
    results = []
    for resource_id, r in sorted(registry.items()):
        events = defaultdict(lambda: {'start': [], 'end': []})
        for d in by_resource[resource_id]:
            if d['start_ms'] == d['end_ms']:
                continue
            events[d['start_ms']]['start'].append(d)
            events[d['end_ms']]['end'].append(d)
        boundaries = sorted(events)
        active, peak, conflicts, segments = {}, Decimal(0), [], []
        for index, t in enumerate(boundaries[:-1]):
            for d in events[t]['end']:
                active.pop((d['scope_id'], d['demand_id']), None)
            for d in events[t]['start']:
                active[d['scope_id'], d['demand_id']] = d
            check(type(r.get('allow_differing_descriptions', False)) is bool,
                  'allow_differing_descriptions must be boolean')
            usage = _usage(list(active.values()), r['aggregation'],
                           r.get('allow_differing_descriptions', False))
            peak = max(peak, usage)
            if usage:
                segments.append(dict(start_ms=t, end_ms=boundaries[index + 1], amount=decimal_text(usage)))
            if usage > quantity(r['limit']):
                conflicts.append(dict(start_ms=t, end_ms=boundaries[index + 1],
                                      amount=decimal_text(usage),
                                      works=sorted({(d['scope_id'], d['work_id']) for d in active.values()})))
        results.append(dict(resource_id=resource_id, uid=r['uid'], kind=r['kind'], unit=r['unit'],
                            limit=decimal_text(quantity(r['limit'])), peak=decimal_text(peak),
                            segments=segments, conflicts=conflicts))
    return dict(format_version=VERSION, feasible=not any(r['conflicts'] for r in results), resources=results)

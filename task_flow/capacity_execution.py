"""Opt-in bridge from checked native execution facts to multi-role capacities.

Legacy resource_usage is retained for stock/legacy checks. New work/role/group
reservations are separately bound and checked; never recovered from UID aliases.
"""
from collections import defaultdict
from decimal import Decimal, localcontext
from functools import lru_cache
import json
from ._frozen_json import freeze
from . import capacity_canonical
from workflow_tools.formation_timing import measured

from .capacity_canonical import digest
from .capacity_ledger import (check, derive_demands, evaluate, identity, prepare,
                              quantity, decimal_text, exact_sum)


MODEL = 'multi-role-capacity-1.0'
POLICY = 'communication-endpoints-v1'


class CapacityBatch:
    """One privately owned fixed model, used for facts, checks AND hashes.

    No caller-owned containers are retained or returned. Ordinary attach APIs
    remain independent of this optional batch interface. No candidate is cached.
    """
    __slots__=('__scene','__hashes','__versions','__serialized')

    def __init__(self,scene):
        versions=(MODEL,POLICY,capacity_canonical.VERSION)
        validate_policy(scene)
        serialized=json.dumps(scene['policies']['multi_role_capacity'],ensure_ascii=False,
            sort_keys=True,separators=(',',':'))
        model=json.loads(serialized)
        snapshot=freeze(dict(policies=dict(multi_role_capacity=model),
            artifacts=[dict(id=a['id'],attributes=dict(physical_id=a['attributes']['physical_id'])) for a in scene['artifacts']]))
        object.__setattr__(self,'_CapacityBatch__scene',snapshot)
        # A new batch recomputes the two fixed digests once. The ordinary LRU
        # key contains model content but not a live canonicalizer version.
        object.__setattr__(self,'_CapacityBatch__hashes',(
            digest('capacity_config',dict(resources=model['resources'])),
            digest('occupancy_policy',dict(name=model['occupancy_policy'],role_codes=model['role_codes'],rules=model['rules']))))
        object.__setattr__(self,'_CapacityBatch__versions',versions)
        object.__setattr__(self,'_CapacityBatch__serialized',serialized)
        self._check_version()

    def __setattr__(self,*args):raise TypeError('capacity batch is read-only')

    def _check_version(self):
        check(self.__versions==(MODEL,POLICY,capacity_canonical.VERSION),'capacity batch version changed; prepare a new batch')

    def attach(self,task_id,steps,execution):
        self._check_version()
        return _attach(task_id,steps,execution,self.__scene,fixed_hashes=self.__hashes)

    def reference_attachment(self,task_id,steps,execution):
        self._check_version()
        return _reference_attachment(task_id,steps,execution,self.__scene,fixed_hashes=self.__hashes)

    def conflicts(self,chains):
        self._check_version()
        return conflicts(chains,self.__scene)

    def evidence(self):
        """Immutable byte vectors only; never expose the fixed model containers."""
        self._check_version();model=json.loads(self.__serialized)
        def encoded(kind,payload):
            return capacity_canonical.canonical_bytes(dict(canonical_version=capacity_canonical.VERSION,payload_type=kind,payload=payload))
        return dict(capacity_config_hash=self.__hashes[0],policy_hash=self.__hashes[1],
            capacity_config_bytes=encoded('capacity_config',dict(resources=model['resources'])),
            policy_bytes=encoded('occupancy_policy',dict(name=model['occupancy_policy'],role_codes=model['role_codes'],rules=model['rules'])))


@measured('capacity_batch_preparation')
def prepare_capacity_batch(scene):
    return CapacityBatch(scene) if enabled(scene) else None


def enabled(scene):
    return 'multi_role_capacity' in scene.get('policies', {})


def validate_policy(scene):
    model = scene['policies']['multi_role_capacity']
    check(set(model) == {'format_version', 'occupancy_policy', 'role_codes', 'resources', 'rules'},
          'invalid multi-role capacity configuration fields')
    check(model['format_version'] == MODEL and model['occupancy_policy'] == POLICY,
          'unsupported multi-role capacity/occupancy policy')
    check(scene['policies'].get('physical_resource_mode') == 'shared_equipment_v1',
          'multi-role capacity requires explicit physical identities')
    artifacts = {a['id']: a for a in scene['artifacts']}
    codes = model['role_codes']
    check(set(codes) == set(artifacts) and set(codes.values()) <= {'R', 'D', 'A', 'C'},
          'explicit R/D/A/C code required for every artifact')
    owners = {a['attributes']['physical_id'] for a in artifacts.values()}
    prepare(model['resources'], [])
    derive_demands(model['resources'], [], model['rules'])
    rules = {r['resource_id']: r for r in model['rules']}
    total_owners, role_owners = set(), set()
    for resource in model['resources']:
        uid = resource['uid']; rule = rules[resource['resource_id']]
        check(uid in owners, 'capacity resource references unknown UID')
        aliases = [a for a in artifacts.values() if a['attributes']['physical_id'] == uid]
        expected_cooldown = {milliseconds(a['cooldown_s']) for a in aliases}
        check(len(expected_cooldown) == 1 and rule['cooldown_ms'] in expected_cooldown,
              'compatibility policy must preserve physical cooldown')
        check(set(rule['roles']) <= {codes[a['id']] for a in aliases}, 'rule references unavailable role')
        check(set(rule['functions']) == {'execute', 'send', 'receive', 'relay'},
              'compatibility policy must cover activity and all communication functions')
        if resource['kind'] == 'work_slots':
            check(uid not in total_owners, 'duplicate partner work-slot resource')
            check(set(rule['roles']) == {codes[a['id']] for a in aliases} and rule['group_by'] == 'work',
                  'work-slot rule must retain all roles and deduplicate only one work')
            total_owners.add(uid)
        elif resource['kind'] == 'role':
            check(len(rule['roles']) == 1 and rule['group_by'] == 'work', 'invalid role capacity selector')
            key = uid, rule['roles'][0]
            check(key not in role_owners, 'duplicate role capacity resource')
            role_owners.add(key)
    check(total_owners == owners, 'missing partner work-slot capacity')
    check(role_owners == {(a['attributes']['physical_id'], codes[a['id']]) for a in artifacts.values()},
          'missing role capacity')


def milliseconds(value):
    d = Decimal(str(value)) * 1000
    check(d.is_finite() and d >= 0 and d == d.to_integral_value(), 'non-millisecond native time')
    return int(d)


def work_records(task_id, steps, execution, scene):
    """Production fact conversion; all source role participants are retained."""
    codes = scene['policies']['multi_role_capacity']['role_codes']
    artifacts = {a['id']: a for a in scene['artifacts']}
    scope = identity(task_id, steps, execution['chosen_routes'], execution['schedule'])
    works = []
    for index, (step, iv) in enumerate(zip(steps, execution['schedule'])):
        action = 'activity:' + step['step_instance_id']
        work_id = identity(task_id, action)
        works.append(dict(scope_id=scope, task_id=task_id, action_id=action, work_id=work_id,
            work_type='activity', start_ms=milliseconds(iv['start_s']), end_ms=milliseconds(iv['end_s']),
            source=task_id + '/' + action, participants=[dict(
                participant_id=identity(action, alias), uid=artifacts[alias]['attributes']['physical_id'],
                artifact_id=alias, role=codes[alias], function='execute',
                start_ms=milliseconds(iv['start_s']), end_ms=milliseconds(iv['end_s']),
                source=task_id + '/' + action + '/' + alias) for alias in step['members']]))
    for index, msg in enumerate(execution['messages']):
        action = 'message:' + str(index)
        start, end = milliseconds(msg['start_s']), milliseconds(msg['end_s'])
        nodes = [(msg['from_member'], 'send')] + [(n, 'relay') for n in msg['route']['via']] + [
            (msg['to_member'], 'receive')]
        same_uid = len({artifacts[n]['attributes']['physical_id'] for n, _ in nodes}) == 1
        kind = ('relayed_message' if msg['route']['via'] else
                'internal_handoff' if same_uid else 'direct_message')
        works.append(dict(scope_id=scope, task_id=task_id, action_id=action,
            work_id=identity(task_id, action), work_type=kind, start_ms=start, end_ms=end,
            source=task_id + '/' + action, participants=[dict(
                participant_id=identity(action, pos, alias, function),
                uid=artifacts[alias]['attributes']['physical_id'], artifact_id=alias,
                role=codes[alias], function=function, start_ms=start, end_ms=end,
                source=task_id + '/' + action + '/' + str(pos))
                for pos, (alias, function) in enumerate(nodes)]))
    return works


def _subset(scene, works):
    config = scene['policies']['multi_role_capacity']
    owners = {p['uid'] for w in works for p in w['participants']}
    resources = [r for r in config['resources'] if r['uid'] in owners]
    ids = {r['resource_id'] for r in resources}
    return resources, [r for r in config['rules'] if r['resource_id'] in ids]


@lru_cache(maxsize=32)
def _configuration_hashes(serialized_model):
    """Cache by content, never object identity: mutation invalidates the binding."""
    model = json.loads(serialized_model)
    return (digest('capacity_config', dict(resources=model['resources'])),
            digest('occupancy_policy', dict(name=model['occupancy_policy'],
                   role_codes=model['role_codes'], rules=model['rules'])))


def _attachment(scene, works, demands, result,*,fixed_hashes=None):
    model = scene['policies']['multi_role_capacity']
    works = sorted(works, key=lambda w: (w['scope_id'], w['work_id']))
    demands = sorted(demands, key=lambda d: (d['scope_id'], d['demand_id']))
    facts_hash = digest('work_ledger', dict(works=works))
    config_hash, policy_hash = (fixed_hashes if fixed_hashes is not None else
        _configuration_hashes(json.dumps(model,ensure_ascii=False,sort_keys=True,separators=(',',':'))))
    demands_hash = digest('demand_ledger', dict(ledger_hash=facts_hash, capacity_config_hash=config_hash,
                                              policy_hash=policy_hash, demands=demands))
    binding = dict(ledger_hash=facts_hash, capacity_config_hash=config_hash,
                   policy_hash=policy_hash, demands_hash=demands_hash)
    return dict(format_version=MODEL, **binding, binding_hash=digest('binding', binding),
                works=works, demands=demands,
                resources=[r for r in result['resources'] if r['segments'] or r['conflicts']],
                feasible=result['feasible'])


def attach(task_id, steps, execution, scene):
    return _attach(task_id,steps,execution,scene)


def _attach(task_id,steps,execution,scene,*,fixed_hashes=None):
    works = work_records(task_id, steps, execution, scene)
    resources, rules = _subset(scene, works)
    demands = derive_demands(resources, works, rules)
    return _attachment(scene, works, demands, evaluate(resources, works, demands),fixed_hashes=fixed_hashes)


def reference_attachment(task_id, steps, execution, scene):
    """Reference uses independently checked schedule/messages, not capacity works."""
    return _reference_attachment(task_id,steps,execution,scene)


def _reference_attachment(task_id,steps,execution,scene,*,fixed_hashes=None):
    from .capacity_reference import reconstruct, reference_evaluate
    from .capacity_execution_reference import reconstruct_works
    works = reconstruct_works(task_id, steps, execution, scene)
    resources, rules = _subset(scene, works)
    demands = reconstruct(resources, works, rules)
    return _attachment(scene, works, demands, reference_evaluate(resources, works, demands),fixed_hashes=fixed_hashes)


def conflicts(chains, scene, *, reference=False):
    """Combine per-chain normalized occupancy; selected task scopes are disjoint.

    Production consumes the attachment verified before optimization. Reference
    rebuilds it from stage/message facts instead of trusting cached occupancy.
    """
    resources = {r['resource_id']: r for r in scene['policies']['multi_role_capacity']['resources']}
    events = defaultdict(list)
    scopes = set()
    for c in chains:
        check('execution' in c and 'capacity_ledger' in c['execution'],
              'multi-role capacity requires the new execution ledger; legacy output cannot be reused')
        attachment = (reference_attachment(c['task'], c['plan']['steps'], c['execution'], scene)
                      if reference else c['execution']['capacity_ledger'])
        for scope in {w['scope_id'] for w in attachment['works']}:
            check(scope not in scopes, 'same candidate work scope combined more than once')
            scopes.add(scope)
        for row in attachment['resources']:
            check(row['resource_id'] in resources, 'unknown attached capacity resource')
            for s in row['segments']:
                events[row['resource_id']].extend([(s['start_ms'], quantity(s['amount'])),
                                                   (s['end_ms'], -quantity(s['amount']))])
    result = []
    for resource_id, changes in events.items():
        r = resources[resource_id]
        active = Decimal(0)
        # Every prefix has at most len(changes) terms. This bound represents
        # their exact sum (including cancellation) without rounding, just as
        # exact_sum does per addition, but prepares one context per resource.
        scale = min(0, min(v.as_tuple().exponent for _, v in changes))
        largest = max(0, max(v.adjusted() for _, v in changes))
        limit = quantity(r['limit'])
        with localcontext() as context:
            context.prec = max(28, largest - scale + len(str(len(changes))) + 3)
            for t, delta in sorted(changes):
                active += delta
                if active > limit:
                    result.append(dict(code='MULTI_ROLE_CAPACITY', resource=resource_id, uid=r['uid'],
                                       kind=r['kind'], start_s=t / 1000, amount=decimal_text(active),
                                       limit=r['limit'], unit=r['unit']))
                    break
    return result

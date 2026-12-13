"""Candidate structure consumed by resource search, independent of role counts.

Legacy candidates reserve whole-chain intervals. Ordered-step candidates
provide explicit reservations per execution, including repeated resource uses.
"""
from collections import Counter
from dataclasses import dataclass
from types import MappingProxyType
from workflow_tools.formation_timing import measured


PHYSICAL_RESOURCE_MODE='shared_equipment_v1'


@dataclass(frozen=True)
class ResourceIndexes:
    """Batch-local lookup tables; consumers never mutate their source scene."""
    artifacts: object
    physical: object
    aliases: object


@measured('resource_index_preparation')
def prepare_resource_indexes(doc):
    artifacts=MappingProxyType({a['id']:a for a in doc['artifacts']})
    physical=physical_resources(doc)
    aliases={}
    if physical is not None:
        owners,members=physical
        for alias,uid in owners.items():aliases.setdefault(uid,[]).append(alias)
        physical=(MappingProxyType(owners),MappingProxyType(members))
    return ResourceIndexes(artifacts,physical,MappingProxyType({uid:tuple(v) for uid,v in aliases.items()}))


def physical_resources(doc, *, prepared=None):
    """Opt-in only. Role aliases never create capacity or inventory."""
    if prepared is not None:return prepared.physical
    if doc.get('policies',{}).get('physical_resource_mode')!=PHYSICAL_RESOURCE_MODE:return None
    from .engine import DesignError
    owners={};members={}
    for a in doc['artifacts']:
        p=a['attributes'].get('physical_id')
        if not isinstance(p,str) or not p.strip():raise DesignError('物理资源模式要求每个角色条目声明physical_id')
        signature=tuple(a[k] for k in ('capacity','consumable','inventory','cooldown_s'))
        if p in members and members[p]['signature']!=signature:raise DesignError('同装备角色条目的容量、库存或冷却声明冲突：'+p)
        members.setdefault(p,dict(signature=signature,artifact=a))
        owners[a['id']]=p
    return owners,members


def communication_resources(doc,identifiers,*,prepared=None):
    """One reservation per physical participant in ONE message action."""
    groups=physical_resources(doc,prepared=prepared)
    if groups is None:return list(identifiers)
    owners,_=groups;seen=set();result=[]
    for alias in identifiers:
        if owners[alias] not in seen:result.append(alias);seen.add(owners[alias])
    return result


def message_inventory(doc,representative,via,*,prepared=None):
    physical=physical_resources(doc,prepared=prepared)
    artifacts=prepared.artifacts if prepared is not None else {a['id']:a for a in doc['artifacts']}
    if physical is None:return int(representative in via and artifacts[representative]['consumable'])
    owners,_=physical
    return int(any(owners[n]==owners[representative] and artifacts[n]['consumable'] for n in via))


def reuse_identities(doc,identifiers,*,prepared=None):
    physical=physical_resources(doc,prepared=prepared)
    if doc.get('policies',{}).get('reuse_identity_scope')=='component':
        from .engine import DesignError
        if physical is None:raise DesignError('组件复用范围要求显式物理资源模式')
        artifacts=prepared.artifacts if prepared is not None else {a['id']:a for a in doc['artifacts']}
        owners={}
        for a in artifacts.values():
            component=a['attributes'].get('source_component_id')
            if not isinstance(component,str) or not component.strip():raise DesignError('组件复用范围要求明确source_component_id')
            pid=a['attributes']['physical_id']
            if component in owners and owners[component]!=pid:raise DesignError('同一来源组件关联多个物理装备')
            owners[component]=pid
        return {artifacts[n]['attributes']['source_component_id'] for n in identifiers}
    return {physical[0][n] for n in identifiers} if physical is not None else set(identifiers)


def attach_plan(chain, artifacts):
    ids = list(chain['artifacts'].values())
    chain['plan'] = {
        'mode': 'single_unit_per_role',
        'members': {role: [identifier] for role, identifier in chain['artifacts'].items()},
        'connections': [{'from': left, 'to': right,
                         'relation': 'communication' if index == 0 else 'control'}
                        for index, (left, right) in enumerate(zip(ids, ids[1:]))],
        'resource_usage': [
            {'artifact': identifier, 'capacity': 1,
             'inventory': 1 if artifacts[identifier]['consumable'] else 0,
             'start_s': chain['start_s'],
             'end_s': (chain['end_s'] + artifacts[identifier]['cooldown_s']) if 'end_s' in chain else None}
            for identifier in ids]}


def resource_usage(chain, artifacts):
    if 'plan' in chain:
        return chain['plan']['resource_usage']
    # Legacy reports and standalone callers still describe singleton roles.
    return [{'artifact': identifier, 'capacity': 1,
             'inventory': int(artifacts[identifier]['consumable']),
             'start_s': chain['start_s'], 'end_s': chain['end_s'] + artifacts[identifier]['cooldown_s']}
            for identifier in chain['artifacts'].values()]


def member_ids(chain):
    if 'plan' in chain:
        return {identifier for members in chain['plan']['members'].values() for identifier in members}
    return set(chain['artifacts'].values())


def resource_conflicts(chains, doc, *, prepared=None,capacity_batch=None):
    artifacts = prepared.artifacts if prepared is not None else {a['id']: a for a in doc['artifacts']}
    reservations = {identifier: [] for identifier in artifacts}
    uses = Counter()
    for chain in chains:
        for item in resource_usage(chain, artifacts):
            identifier = item['artifact']
            reservations[identifier].extend([(item['start_s'], item['capacity']), (item['end_s'], -item['capacity'])])
            uses[identifier] += item['inventory']

    def exceeds(events, capacity):
        occupied = 0
        for _, delta in sorted(events):
            occupied += delta
            if occupied > capacity:
                return True
        return False

    conflicts = []
    for identifier, item in artifacts.items():
        if exceeds(reservations[identifier], item['capacity']):
            conflicts.append({'code': 'CAPACITY', 'resource': identifier})
        if item['consumable'] and uses[identifier] > item['inventory']:
            conflicts.append({'code': 'INVENTORY', 'resource': identifier})
    for group in doc.get('resource_groups', []):
        events = [event for identifier in group['artifacts'] for event in reservations[identifier]]
        if exceeds(events, group['capacity']):
            conflicts.append({'code': 'GROUP_CAPACITY', 'resource': group['id']})
    physical=physical_resources(doc,prepared=prepared)
    if physical is not None:
        owners,members=physical
        for p,record in members.items():
            aliases=prepared.aliases[p] if prepared is not None else [a for a,owner in owners.items() if owner==p]
            equipment=record['artifact']
            if exceeds([event for a in aliases for event in reservations[a]],equipment['capacity']):
                conflicts.append(dict(code='PHYSICAL_CAPACITY',resource=p))
            if equipment['consumable'] and sum(uses[a] for a in aliases)>equipment['inventory']:
                conflicts.append(dict(code='PHYSICAL_INVENTORY',resource=p))
    from task_flow.capacity_execution import enabled, conflicts as capacity_conflicts
    if enabled(doc):
        conflicts.extend(capacity_batch.conflicts(chains) if capacity_batch is not None else capacity_conflicts(chains,doc))
    return conflicts

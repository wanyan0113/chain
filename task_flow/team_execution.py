"""Reusable timing/routing primitives consumed by the existing team pipeline.

No CLI, case identifiers, ontology vocabulary, source-format fields or search
replacement. Quality remains externally declared; member precision is not fused.
"""
from copy import deepcopy
from decimal import Decimal
from itertools import product
import json
from pathlib import Path
from dataclasses import dataclass
from types import MappingProxyType
from workflow_tools.formation_timing import measured

from jsonschema import Draft202012Validator

from .contracts import require
from .joint_identity import canonical, sha
from ._frozen_json import freeze
from design.sequences import connection
from design.plans import resource_conflicts, communication_resources, message_inventory,prepare_resource_indexes


@dataclass(frozen=True)
class ExecutionIndexes:
    resources: object
    links: object
    relays: object
    capacity: object = None
    routes: object = None


class RouteBatch:
    """Private declaration snapshot; no route result or candidate is cached."""
    __slots__=('__execution','__rows')

    def __init__(self,execution):
        policy=freeze({k:execution[k] for k in ('routing','source_refs','local_handoffs','declared_routes_only') if k in execution})
        object.__setattr__(self,'_RouteBatch__execution',policy)
        # Preserve low-level edge's last-row-wins behavior. Main validation
        # continues to reject duplicate endpoints before a batch is created.
        object.__setattr__(self,'_RouteBatch__rows',MappingProxyType({(r['from'],r['to']):r for r in policy['routing']['routes']}))

    def __setattr__(self,*args):raise TypeError('route batch is read-only')

    def edge(self,left,right,relation,links,model):
        return _edge(left,right,relation,links,model,self.__execution,route_rows=self.__rows)


@measured('route_declaration_preparation')
def prepare_routes(execution):return RouteBatch(execution)


@measured('execution_index_preparation')
def prepare_indexes(scene,config,*,resources=None,routes=None):
    """New scene-local tables; no candidate result or global cache is retained."""
    from .capacity_execution import prepare_capacity_batch
    return ExecutionIndexes(resources if resources is not None else prepare_resource_indexes(scene),
        MappingProxyType({(e['from'],e['to']):e for e in scene['links']}),
        MappingProxyType({r['artifact']:r for r in config['execution']['relay_metrics']}),prepare_capacity_batch(scene),
        routes if routes is not None else prepare_routes(config['execution']))


def milliseconds(value):
    require(type(value) in (int, float), 'time must be a number')
    x = Decimal(str(value)) * 1000
    require(x.is_finite() and x >= 0 and x == x.to_integral_value(),
            'execution time must be nonnegative exact milliseconds')
    return int(x)


def validate_config(config):
    e = config['execution']
    schema = json.loads(Path(__file__).with_name('team_execution.schema.json').read_text(encoding='utf-8'))
    errors = list(Draft202012Validator(schema).iter_errors(e))
    require(not errors, 'invalid execution policy: ' + '; '.join(x.message for x in errors[:3]))
    canonical(e)  # reject NaN/infinity even with an in-memory caller
    require(not config['schedules'], 'member-timed execution cannot impose fixed schedules')
    for key in ('member_metrics', 'fusion_metrics', 'relay_metrics'):
        seen = set()
        for r in e[key]:
            milliseconds(r['duration_s'])
            if key != 'fusion_metrics':
                require(milliseconds(r['duration_s']) > 0, 'positive execution duration required')
            selector = (r.get('task_id'), r.get('artifact'), r.get('activity'),
                        tuple(sorted(r['capabilities'])) if 'capabilities' in r else None)
            require(selector not in seen, 'duplicate metric selector')
            seen.add(selector)
    milliseconds(e['routing']['direct_latency_s'])
    local=set()
    for row in e.get('local_handoffs',[]):
        require(row['artifact'] not in local,'duplicate local handoff metric');local.add(row['artifact']);milliseconds(row['latency_s'])
    seen = set()
    for row in e['routing']['routes']:
        pair = (row['from'], row['to'])
        require(pair[0] != pair[1] and pair not in seen, 'duplicate/self route declaration')
        seen.add(pair)
        paths = set()
        for path in row['paths']:
            require(not set(path['via']).intersection(pair), 'route repeats an endpoint')
            require(tuple(path['via']) not in paths, 'duplicate route path')
            paths.add(tuple(path['via']))
            require(('latency_s' in path) == (not path['via']),
                    'direct/local routes need latency_s; relayed routes derive latency from relays')
            if not path['via']:
                milliseconds(path['latency_s'])


def prepare_execution(scene, config):
    validate_config(config)
    from .capacity_execution import enabled, validate_policy
    if enabled(scene):
        validate_policy(scene)
    e = config['execution']
    require(not scene['policies'].get('article_table10', False), 'team Table10 is not implemented')
    artifacts = {a['id']: a for a in scene['artifacts']}
    require({r['artifact'] for r in e.get('local_handoffs',[])}<=set(artifacts),'local handoff references unknown artifact')
    unit = scene['policies']['cost_unit']
    relay_ids = {m['artifact'] for m in e['relay_metrics']}
    for kind in ('member_metrics', 'relay_metrics', 'fusion_metrics'):
        for m in e[kind]:
            require(m['cost']['unit'] == unit, 'execution cost unit mismatch')
            if 'artifact' in m:
                require(m['artifact'] in artifacts, 'metric references unknown artifact')
    task_ids = {task['id'] for task in scene['tasks']}
    for row in e['member_metrics']:
        require('task_id' not in row or row['task_id'] in task_ids, 'unknown metric task')
    for a in artifacts.values():
        milliseconds(a['cooldown_s'])
    for t in scene['tasks']:
        milliseconds(t['start_s'])
    for row in e['routing']['routes']:
        require({row['from'], row['to']} <= set(artifacts), 'unknown route endpoint')
        for p in row['paths']:
            require(set(p['via']) <= relay_ids, 'relay lacks execution metric')


def metric(config, stage, artifact=None, *, include_accuracy=False, task_id=None):
    rows = config['execution']['member_metrics' if artifact is not None else 'fusion_metrics']
    eligible = [r for r in rows if r.get('task_id', task_id) == task_id and r['activity'] == stage['activity'] and
                (artifact is None or r['artifact'] == artifact)]
    exact = [r for r in eligible if 'capabilities' in r and
             set(r['capabilities']) == set(stage['required_capabilities'])]
    choices = exact if exact else [r for r in eligible if 'capabilities' not in r]
    require(len(choices) == 1, 'missing/ambiguous member or fusion metric for eligible stage')
    r = choices[0]
    keys = ['duration_s', 'cost', 'source_refs']
    if include_accuracy:
        require('accuracy' in r, 'member activity accuracy is required')
        keys.append('accuracy')
    return deepcopy({k: r[k] for k in keys})


def edge(left, right, relation, links, model, execution,*,prepared_routes=None):
    """Communication routes do not assert a direct OWL communication edge."""
    if prepared_routes is not None:return prepared_routes.edge(left,right,relation,links,model)
    return _edge(left,right,relation,links,model,execution)


def _edge(left,right,relation,links,model,execution,*,route_rows=None):
    indexed=route_rows is not None
    if relation == 'control':
        control = links.get((left, right))
        if control is None or control.get('controls') is None or control['blocking_issue_ids']:
            return 'unknown', 'UNKNOWN_CONTROL', control
        if control['controls'] is False:
            return 'fail', 'NO_CONTROL', control
    else:
        control = None
    route_rows = route_rows if indexed else {(r['from'],r['to']):r for r in execution['routing']['routes']}
    row, reversed_ = route_rows.get((left, right)), False
    if row is None and model == 'undirected':
        row = route_rows.get((right, left))
        reversed_ = row is not None
    routes = []
    if left == right:
        if 'local_handoffs' in execution:
            local=next((r for r in execution['local_handoffs'] if r['artifact']==left),None)
            if local is None:return 'unknown','UNKNOWN_LOCAL_HANDOFF',None
            routes=[dict(via=[],latency_s=local['latency_s'],source_refs=deepcopy(local['source_refs']) if indexed else local['source_refs'])]
        else:routes = [dict(via=[],latency_s=0,source_refs=deepcopy(execution['source_refs']) if indexed else execution['source_refs'])]
    elif row is not None:
        for p in row['paths']:
            route = deepcopy(p)
            if reversed_:
                route['via'].reverse()
            routes.append(route)
    else:
        status, reason, direct = connection(left, right, 'communication', links, model)
        if status == 'pass':
            if not execution.get('declared_routes_only',False):
                routes = [dict(via=[], latency_s=execution['routing']['direct_latency_s'],
                               source_refs=direct['source_refs'])]
        elif status == 'fail':
            return status, reason, direct
    if not routes:
        closed = execution['routing']['closed_world']
        return ('fail', 'NO_DECLARED_ROUTE', None) if closed else ('unknown', 'UNKNOWN_ROUTE', None)
    return 'pass', 'ROUTED', dict(used_from=left, used_to=right, routes=sorted(routes, key=canonical),
                                 reversed_physical_link=reversed_, control=deepcopy(control))


def route_evidence(requests, links, model, execution,*,prepared_routes=None):
    return [dict(from_member=a, to_member=b, relation=r, status=s, reason=why, evidence=e)
            for a,b,r in requests for s,why,e in [edge(a,b,r,links,model,execution,prepared_routes=prepared_routes)]]


def execution_context(config):
    return {'execution': sha(config['execution'])} if 'execution' in config else {}


def route_unknowns(scene, config, owl=None):
    """Required unknown relay facts cannot become a closed infeasibility proof."""
    relay_ids = {n for r in config['execution']['routing']['routes'] for p in r['paths'] for n in p['via']}
    issues = {a['id'] for a in scene['artifacts'] if a['id'] in relay_ids and a['available'] and a['blocking_issue_ids']}
    for projection in (owl or {}).get('data_projection', []):
        if projection['kind'] == 'artifact' and projection['owner'] in relay_ids and projection['required'] and projection['status'] == 'unknown':
            issues.add(projection['owner'])
            a = next(a for a in scene['artifacts'] if a['id'] == projection['owner'])
            marker = 'required-route-projection:' + projection['mapping']
            if marker not in a['blocking_issue_ids']:
                a['blocking_issue_ids'].append(marker)
    return issues


def message_choices(previous, current, relation, links, model, config,*,prepared_routes=None):
    from .team_contracts import internal_requests, edge_requests
    requests = edge_requests(previous, current, relation) if previous is not None else []
    requests += internal_requests(current)
    pairs = {}
    for a, b, r in requests:
        status,_,e=edge(a,b,r,links,model,config['execution'],prepared_routes=prepared_routes)
        require(status == 'pass', 'unverified message/control request')
        if a != b:
            pairs[(a, b)] = e['routes']
    return [(a, b, paths) for (a, b), paths in pairs.items()]


def _cost(values):
    return float(sum((Decimal(str(v)) for v in values), Decimal(0)))


@measured('execution_materialization')
def materialize(task, steps, chosen_routes, scene, config, relations,*,prepared=None):
    """Construct deterministic intervals for one explicitly chosen route tuple.

    Does not optimize starts, insert waits, search paths or infer group quality.
    The verifier separately reconstructs reservations from the resulting ledger.
    """
    prepared=prepared if prepared is not None else prepare_indexes(scene,config)
    artifacts=prepared.resources.artifacts;relays=prepared.relays;links=prepared.links
    clock = milliseconds(task['start_s'])
    uses, messages, schedule = [], [], []
    require(len(chosen_routes) == len(steps), 'route ledger stage count mismatch')
    for i, stage in enumerate(steps):
        needed = message_choices(steps[i-1] if i else None, stage, relations[i], links,
                                 relations[-1],config,prepared_routes=prepared.routes)
        selected = chosen_routes[i]
        require(len(selected) == len(needed), 'message count mismatch')
        for (a, b, options), path in zip(needed, selected):
            require(path in options, 'selected route is not declared')
            ids = [a] + path['via'] + [b]
            require(all(n in artifacts and artifacts[n]['available'] and
                        not artifacts[n]['blocking_issue_ids'] for n in ids), 'unavailable route resource')
            duration = sum(milliseconds(relays[n]['duration_s']) for n in path['via']) if path['via'] else milliseconds(path['latency_s'])
            end = clock + duration
            cost = _cost(relays[n]['cost']['value'] for n in path['via'])
            messages.append(dict(stage_index=i, from_member=a, to_member=b, route=deepcopy(path),
                                 start_s=clock/1000, end_s=end/1000, relay_cost=cost))
            if duration:
                for n in communication_resources(scene,ids,prepared=prepared.resources):
                    uses.append(dict(artifact=n, capacity=1,
                                     inventory=message_inventory(scene,n,path['via'],prepared=prepared.resources),
                                     start_s=clock/1000, end_s=(end+milliseconds(artifacts[n]['cooldown_s']))/1000))
            clock = end
        member = [metric(config, stage, n, task_id=task['id']) for n in stage['members']]
        fusion = metric(config, stage)
        duration = max(milliseconds(m['duration_s']) for m in member) + milliseconds(fusion['duration_s'])
        end = clock + duration
        schedule.append(dict(start_s=clock/1000, end_s=end/1000))
        for n in stage['members']:
            uses.append(dict(artifact=n, capacity=1, inventory=int(artifacts[n]['consumable']),
                             start_s=clock/1000, end_s=(end+milliseconds(artifacts[n]['cooldown_s']))/1000))
        clock = end
    ledger = dict(schedule=schedule, messages=messages, chosen_routes=deepcopy(chosen_routes),
                  timing_policy='serial_member_timed', elapsed_s=(clock-milliseconds(task['start_s']))/1000,
                  relay_cost=_cost(m['relay_cost'] for m in messages))
    from .capacity_execution import enabled, attach
    if enabled(scene):
        ledger['capacity_ledger'] = (prepared.capacity.attach(task['id'],steps,ledger) if prepared.capacity is not None
            else attach(task['id'],steps,ledger,scene))
    return ledger, uses


def executions(task, steps, template, scene, config, budget, model,*,prepared=None):
    prepared=prepared if prepared is not None else prepare_indexes(scene,config)
    links=prepared.links
    relations = [s.get('incoming_relation') for s in template['steps']] + [model]
    options = [message_choices(steps[i-1] if i else None,s,relations[i],links,model,config,prepared_routes=prepared.routes)
               for i, s in enumerate(steps)]
    flat = [r for stage in options for _, _, r in stage]
    for selection in product(*flat):
        if not budget.take('chain_nodes'):
            return
        chosen, offset = [], 0
        for needed in options:
            chosen.append(list(selection[offset:offset+len(needed)]))
            offset += len(needed)
        # Unavailable relays reject this route, not unrelated alternatives.
        artifacts = prepared.resources.artifacts
        if any(not artifacts[n]['available'] or artifacts[n]['blocking_issue_ids']
               for row in chosen for p in row for n in p['via']):
            continue
        ledger, uses = materialize(task, steps, chosen, scene, config, relations,prepared=prepared)
        conflicts=resource_conflicts([dict(task=task['id'], plan=dict(steps=steps, resource_usage=uses),
                                          execution=ledger)], scene,prepared=prepared.resources,capacity_batch=prepared.capacity)
        if not conflicts:
            yield ledger, uses
        elif scene.get('policies',{}).get('physical_resource_mode')=='shared_equipment_v1':
            budget.physical_rejection_count=getattr(budget,'physical_rejection_count',0)+1
            if not hasattr(budget,'physical_rejections'):budget.physical_rejections=[]
            if len(budget.physical_rejections)<100:
                budget.physical_rejections.append(dict(task=task['id'],resource_usage=deepcopy(uses),conflicts=conflicts))


@measured('individual_execution_verification')
def verify_execution(chain, task, template, scene, config, model,*,prepared=None):
    """Independently reconstruct arithmetic/reservations; never call materialize."""
    steps = chain['plan']['steps']
    prepared=prepared if prepared is not None else prepare_indexes(scene,config)
    artifacts=prepared.resources.artifacts;links=prepared.links;relays=prepared.relays
    routes = chain['execution']['chosen_routes']
    require(len(routes) == len(steps), 'execution stage count changed')
    clock, uses, messages, schedule = milliseconds(task['start_s']), [], [], []
    relay_total = Decimal(0)
    for i, stage in enumerate(steps):
        needed = message_choices(steps[i-1] if i else None, stage,
                                 template['steps'][i].get('incoming_relation'),links,model,config,prepared_routes=prepared.routes)
        require(len(needed) == len(routes[i]), 'execution message count changed')
        for (left, right, options), selected in zip(needed, routes[i]):
            require(selected in options, 'undeclared execution route')
            nodes = [left, *selected['via'], right]
            require(all(artifacts[n]['available'] and not artifacts[n]['blocking_issue_ids'] for n in nodes),
                    'unavailable or unknown route resource')
            duration = 0
            cost = Decimal(0)
            if selected['via']:
                for n in selected['via']:
                    duration += milliseconds(relays[n]['duration_s'])
                    cost += Decimal(str(relays[n]['cost']['value']))
            else:
                duration = milliseconds(selected['latency_s'])
            stop = clock + duration
            messages.append(dict(stage_index=i, from_member=left, to_member=right, route=selected,
                                 start_s=clock/1000, end_s=stop/1000, relay_cost=float(cost)))
            if duration:
                for n in communication_resources(scene,nodes,prepared=prepared.resources):
                    uses.append(dict(artifact=n, capacity=1,
                        inventory=message_inventory(scene,n,selected['via'],prepared=prepared.resources),
                        start_s=clock/1000, end_s=(stop+milliseconds(artifacts[n]['cooldown_s']))/1000))
            relay_total += cost
            clock = stop
        durations = [milliseconds(metric(config, stage, n, task_id=task['id'])['duration_s']) for n in stage['members']]
        stop = clock + max(durations) + milliseconds(metric(config, stage)['duration_s'])
        schedule.append(dict(start_s=clock/1000, end_s=stop/1000))
        for n in stage['members']:
            uses.append(dict(artifact=n, capacity=1, inventory=int(artifacts[n]['consumable']),
                             start_s=clock/1000, end_s=(stop+milliseconds(artifacts[n]['cooldown_s']))/1000))
        clock = stop
    expected = dict(schedule=schedule, messages=messages, chosen_routes=routes,
                    timing_policy='serial_member_timed', elapsed_s=(clock-milliseconds(task['start_s']))/1000,
                    relay_cost=float(relay_total))
    from .capacity_execution import enabled, reference_attachment
    if enabled(scene):
        expected['capacity_ledger'] = (prepared.capacity.reference_attachment(task['id'],steps,expected) if prepared.capacity is not None
            else reference_attachment(task['id'],steps,expected,scene))
    require(chain['execution'] == expected and chain['plan']['resource_usage'] == uses,
            'execution timing, selected route, relay cost or reservation changed')
    require(chain['start_s'] == task['start_s'] and chain['end_s'] == expected['schedule'][-1]['end_s'],
            'execution boundary changed')
    require(not resource_conflicts([chain], scene,prepared=prepared.resources,capacity_batch=prepared.capacity), 'execution resource conflict')
    return uses


def chain_schedule(source, chain):
    return chain['execution']['schedule'] if 'execution' in source['input_snapshot']['config'] else \
        source['input_snapshot']['config']['schedules'].get(chain['task'])

"""Typed functional-chain search, edge-state sampling and physical-member loss.

Paths are enumerated once on the full graph. Deleting edges/nodes can only remove
these paths, so filtering the frozen pool equals a fresh search when complete.
R counts a physical member once per chain, not once per repeated role instance.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import product
import math
import random

from .contracts import require
from .joint_identity import sha
from .member_network import VERSION

PAPER_TEMPLATES = [dict(id='paper-' + str(i + 1), roles=list(roles)) for i, roles in enumerate([
    ('S', 'D', 'I'), ('S', 'S', 'D', 'I'), ('S', 'D', 'D', 'I'),
    ('S', 'S', 'D', 'D', 'I'), ('S', 'D', 'S', 'D', 'I'),
    ('S', 'S', 'D', 'S', 'D', 'I'), ('S', 'D', 'D', 'S', 'D', 'I')])]
CONFIG_VERSION = 'member-criticality-config-1.0'


def _number(value, name, low=0, high=1):
    require(type(value) in (int, float) and math.isfinite(value) and low <= value <= high,
            name + ' must be a finite number in the declared range')
    return value


def _integer(value, name, low, high):
    require(type(value) is int and low <= value <= high, 'invalid ' + name)


def _refs(refs):
    require(isinstance(refs, list) and refs and all(isinstance(r, str) and r.strip() for r in refs),
            'nonempty source_refs required')


def validate_graph(graph):
    require(graph.get('format_version') == VERSION, 'unsupported functional graph')
    nodes = {n['id']: n for n in graph['nodes']}; edges = {e['id']: e for e in graph['edges']}
    tasks = {t['id']: t for t in graph['tasks']}; members = {m['id'] for m in graph['members']}
    require(nodes and tasks and len(nodes) == len(graph['nodes']) and len(edges) == len(graph['edges'])
            and len(tasks) == len(graph['tasks']) and len(members) == len(graph['members']), 'duplicate or empty graph identity')
    role_ids = [r for m in graph['members'] for r in m['role_ids']]
    require(all(isinstance(r, str) and r.strip() for r in role_ids) and len(role_ids) == len(set(role_ids)), 'role identities must have one physical owner')
    require(all(n['type'] in ('S', 'D', 'I', 'T_source', 'T_sink') and n['task_id'] in tasks
                and n.get('physical_id') in members | {None} for n in nodes.values()), 'invalid typed node')
    require(all(n.get('physical_id') in members for n in nodes.values() if n['type'] in ('S', 'D', 'I')),
            'activity nodes require physical identities')
    for task in tasks.values():
        require(task['source'] in nodes and task['sink'] in nodes and task['source'] != task['sink'], 'invalid target split')
        require(nodes[task['source']]['type'] == 'T_source' and nodes[task['sink']]['type'] == 'T_sink'
                and nodes[task['source']]['task_id'] == task['id'] == nodes[task['sink']]['task_id'], 'target ownership mismatch')
    dependencies=graph.get('constraints',{}).get('dependencies',[])
    require(all(d['before'] in tasks and d['after'] in tasks and d['before']!=d['after'] for d in dependencies),'invalid task dependency')
    pending=set(tasks)
    while pending:
        ready={t for t in pending if not any(d['after']==t and d['before'] in pending for d in dependencies)}
        require(ready,'cyclic task dependencies require another analysis model')
        pending-=ready
    pairs = set();group_semantics={}
    for edge in edges.values():
        a, b = edge['from'], edge['to']
        require(a in nodes and b in nodes and a != b and (a, b) not in pairs, 'unknown, self or parallel edge')
        pairs.add((a, b))
        require(nodes[a]['task_id'] == nodes[b]['task_id'], 'cross-task edges need an explicit mapping; sharing is not a functional edge')
        require(isinstance(edge.get('draw_group'), str) and edge['draw_group'].strip(), 'edge needs a draw group')
        require(set(edge['required_members']) <= members and isinstance(edge['kind'], str) and edge['kind'].strip(), 'invalid edge resources or type')
        endpoint_members = {nodes[n].get('physical_id') for n in (a, b)} - {None}
        require(endpoint_members <= set(edge['required_members']), 'edge omitted an endpoint physical member')
        require(edge.get('source_refs'), 'functional relation needs provenance')
        semantic=(edge['kind'],nodes[a].get('role_id') or a,nodes[b].get('role_id') or b,
                  tuple(sorted(edge['required_members'])),tuple(edge.get('relay_roles',[])))
        group=edge['draw_group']
        require(group not in group_semantics or group_semantics[group]==semantic,
                'shared draw group must identify the same functional relation/resources')
        group_semantics[group]=semantic
    route_ids, route_tasks = set(), set()
    for chain in graph['executable_chains']:
        task = tasks.get(chain['task_id']); ns = chain['node_ids']; es = chain['edge_ids']
        require(task and len(ns) == len(es) + 1 and ns[0] == task['source'] and ns[-1] == task['sink'], 'invalid source execution route')
        require(chain['id'] not in route_ids and chain['task_id'] not in route_tasks, 'only one frozen selected execution route per task')
        require(len(ns) == len(set(ns)) and all(n in nodes and nodes[n]['task_id'] == task['id'] for n in ns), 'invalid execution node mapping')
        require(all(e in edges and (edges[e]['from'], edges[e]['to']) == (a, b)
                    for a, b, e in zip(ns, ns[1:], es)), 'execution route edge mismatch')
        require(chain.get('validation') == 'source_selected_joint_constraints', 'executable routes require validated selected-source binding')
        route_ids.add(chain['id']); route_tasks.add(chain['task_id'])
    require(route_tasks == set(tasks), 'frozen executable routes must cover all tasks')
    if 'projection_hash' in graph:
        require(graph['projection_hash'] == sha({k: v for k, v in graph.items() if k != 'projection_hash'}), 'projection binding mismatch')
    return nodes, edges, tasks, members


def validate_config(config, tasks):
    require(set(config) == {'format_version', 'task_weights', 'probabilities', 'templates', 'sampling', 'limits', 'source_refs'}, 'unknown or missing analysis configuration fields')
    require(config['format_version'] == CONFIG_VERSION, 'unsupported analysis configuration')
    _refs(config['source_refs'])
    weights = config['task_weights']
    require(set(weights) == set(tasks), 'task weights must cover source tasks exactly')
    for value in weights.values(): _number(value, 'task weight')
    require(math.isclose(math.fsum(weights.values()), 1, rel_tol=0, abs_tol=1e-9), 'task weights must sum to one; no silent normalization')
    sampling = config['sampling']
    require(set(sampling) == {'method', 'samples', 'seed', 'max_exact_groups'} and sampling['method'] in ('monte_carlo', 'exact'), 'invalid sampling policy')
    _integer(sampling['samples'], 'samples', 1, 100000)
    _integer(sampling['seed'], 'seed', 0, 2**32 - 1)
    _integer(sampling['max_exact_groups'], 'exact state limit', 0, 20)
    limits = config['limits']
    require(set(limits) == {'max_search_states', 'max_chains', 'max_chain_state_checks'}, 'declare all analysis limits')
    for key, high in [('max_search_states', 10000000), ('max_chains', 100000), ('max_chain_state_checks', 100000000)]:
        _integer(limits[key], key, 1, high)
    templates = PAPER_TEMPLATES if config['templates'] == 'paper_seven' else config['templates']
    require(isinstance(templates, list) and templates and len(templates) <= 50, 'declare typed chain templates')
    require(all(set(t) == {'id', 'roles'} and isinstance(t['id'], str) and t['id'].strip()
                and isinstance(t['roles'], list) and 1 <= len(t['roles']) <= 20
                and all(r in ('S', 'D', 'I') for r in t['roles']) for t in templates), 'invalid chain template')
    require(len({t['id'] for t in templates}) == len(templates)
            and len({tuple(t['roles']) for t in templates}) == len(templates), 'duplicate template identity or structure')
    return deepcopy(templates)


def resolve_probabilities(graph, policy):
    require(set(policy) == {'by_type', 'by_edge'}, 'probabilities need by_type and by_edge')
    require(isinstance(policy['by_type'], dict) and isinstance(policy['by_edge'], dict), 'invalid probability maps')
    require(set(policy['by_edge']) <= {e['id'] for e in graph['edges']}, 'probability override references unknown edge')
    def validate(row):
        require(isinstance(row, dict) and set(row) == {'value', 'origin', 'source_refs'}, 'probability requires value, origin and source_refs')
        _number(row['value'], 'edge probability')
        require(row['origin'] in ('synthetic_assumption', 'expert_assumption', 'observed_calibration'), 'declare probability origin')
        _refs(row['source_refs'])
    for row in list(policy['by_type'].values()) + list(policy['by_edge'].values()): validate(row)
    resolved, groups = [], {}
    for edge in graph['edges']:
        override = edge['id'] in policy['by_edge']
        row = policy['by_edge'].get(edge['id'], policy['by_type'].get(edge['kind']))
        require(row is not None, 'missing probability for functional edge ' + edge['id'] + ' (' + edge['kind'] + ')')
        validate(row)
        p = row['value']; group = edge['draw_group']
        require(group not in groups or groups[group] == p, 'shared relation has conflicting probabilities; override all instances consistently')
        groups[group] = p
        resolved.append(dict(edge_id=edge['id'], draw_group=group, kind=edge['kind'],
                             assignment='edge_override' if override else 'type_default', **deepcopy(row)))
    return resolved, dict(sorted(groups.items()))


def search_chains(graph, templates, limits):
    """Non-induced typed path matching with Ullmann-style neighbor refinement.

    Template positions are ordered and injective by activity node. Each distinct
    task/node/edge mapping is counted once. Physical identities may repeat.
    """
    nodes, edges, tasks, _ = validate_graph(graph)
    successors, predecessors = defaultdict(set), defaultdict(set)
    edge_for = {}
    for e in edges.values():
        successors[e['from']].add(e['to']); predecessors[e['to']].add(e['from']); edge_for[e['from'], e['to']] = e['id']
    chains, states, pruned, complete = [], 0, 0, True
    def state():
        nonlocal states
        if states >= limits['max_search_states']:return False
        states += 1;return True
    for task in sorted(tasks.values(), key=lambda t: t['id']):
        for template in templates:
            types = ['T_source'] + template['roles'] + ['T_sink']
            domains = [{task['source']}] + [
                {n['id'] for n in nodes.values() if n['type'] == role and n['task_id'] == task['id']}
                for role in template['roles']] + [{task['sink']}]
            changed = True
            while changed:
                changed = False
                for i, domain in enumerate(domains):
                    for node in sorted(domain):
                        if not state():return dict(chains=chains, complete=False, termination='state_limit', states=states, pruned=pruned)
                        if (i and not predecessors[node] & domains[i-1]) or (i+1 < len(types) and not successors[node] & domains[i+1]):
                            domain.remove(node);pruned += 1;changed = True
            if any(not d for d in domains):continue
            def visit(path):
                nonlocal complete
                if not state():complete = False;return
                if len(path) == len(domains):
                    if len(chains) >= limits['max_chains']:complete = False;return
                    es = [edge_for[a, b] for a, b in zip(path, path[1:])]
                    chains.append(dict(id='structural-chain-' + sha([task['id'], path, es])[:24],
                                       task_id=task['id'], template_id=template['id'], node_ids=list(path), edge_ids=es))
                    return
                options = domains[len(path)] if not path else domains[len(path)] & successors[path[-1]]
                for node in sorted(options):
                    if node not in path:visit(path + [node])
                    if not complete:return
            visit([])
            if not complete:
                return dict(chains=chains, complete=False, termination='chain_or_state_limit', states=states, pruned=pruned)
    require(len({c['id'] for c in chains}) == len(chains), 'duplicate structural chain count')
    return dict(chains=chains, complete=True, termination='search_exhausted', states=states, pruned=pruned)


def _compiled_chains(chains, nodes, edges):
    result = []
    for chain in chains:
        people = {nodes[n].get('physical_id') for n in chain['node_ids']} - {None}
        people.update(m for eid in chain['edge_ids'] for m in edges[eid]['required_members'])
        result.append(dict(**chain, physical_members=sorted(people),
                           draw_groups=sorted({edges[eid]['draw_group'] for eid in chain['edge_ids']})))
    return result


def _outcomes(groups, policy):
    variable = [g for g, p in groups.items() if 0 < p < 1]
    deterministic = {g: p == 1 for g, p in groups.items() if p in (0, 1)}
    if policy['method'] == 'exact':
        require(len(variable) <= policy['max_exact_groups'], 'exact enumeration exceeds stochastic group limit')
        for bits in product((False, True), repeat=len(variable)):
            yield dict(deterministic, **dict(zip(variable, bits))), math.prod(
                groups[g] if b else 1-groups[g] for g, b in zip(variable, bits))
    else:
        rng = random.Random(policy['seed'])
        for _ in range(policy['samples']):
            # Always consume a value for each group, including p=0/1: stable
            # common random numbers when probabilities are compared later.
            yield {g: rng.random() < p for g, p in groups.items()}, 1/policy['samples']


def _stats(chains, weights, members, outcomes, removed=frozenset(), dependencies=()):
    per_task = {t: dict(expected_chain_count=0., completion_probability=0.) for t in weights}
    contributions = {m: {t: 0. for t in weights} for m in members}
    joint = 0.
    for alive, probability in outcomes:
        counts = Counter();surviving=[]
        for chain in chains:
            if not removed.intersection(chain['physical_members']) and all(alive[g] for g in chain['draw_groups']):
                task = chain['task_id'];counts[task] += 1;surviving.append(chain)
        changed=True
        while changed:
            changed=False
            for dependency in dependencies:
                if not counts[dependency['before']] and counts[dependency['after']]:
                    counts[dependency['after']]=0;changed=True
        for chain in surviving:
            if counts[chain['task_id']]:
                for m in chain['physical_members']:contributions[m][chain['task_id']] += probability
        for task in weights:
            per_task[task]['expected_chain_count'] += probability * counts[task]
            per_task[task]['completion_probability'] += probability * bool(counts[task])
        joint += probability * all(counts[t] > 0 for t in weights)
    r = {m: math.fsum(weights[t] * contributions[m][t] for t in weights) for m in members}
    ef = math.fsum(weights[t] * per_task[t]['completion_probability'] for t in weights)
    return dict(weighted_target_effectiveness=ef, all_tasks_completion_probability=joint, per_task=per_task, member_R=r,
                member_R_by_task={m: {t: weights[t]*contributions[m][t] for t in weights} for m in members})


def _ranks(values):
    rows = sorted(values.items(), key=lambda row: (-row[1], row[0]));result=[]
    rank, previous = 0, None
    for index, (member, value) in enumerate(rows):
        if previous is None or not math.isclose(value, previous, rel_tol=0, abs_tol=1e-12):rank=index+1
        result.append(dict(member=member, rank=rank, value=value));previous=value
    return result


def analyze(graph, config):
    nodes, edges, tasks, all_members = validate_graph(graph)
    templates = validate_config(config, tasks)
    resolved, groups = resolve_probabilities(graph, config['probabilities'])
    search = search_chains(graph, templates, config['limits'])
    structural = _compiled_chains(search['chains'], nodes, edges)
    executable = _compiled_chains(graph['executable_chains'], nodes, edges)
    members = sorted(({n.get('physical_id') for n in nodes.values()} - {None}) |
                     {m for e in edges.values() for m in e['required_members']})
    variable = sum(0 < p < 1 for p in groups.values())
    if config['sampling']['method'] == 'exact':
        require(variable <= config['sampling']['max_exact_groups'], 'exact enumeration exceeds stochastic group limit')
    count = 2**variable if config['sampling']['method'] == 'exact' else config['sampling']['samples']
    # Baseline, individual removals and seven cumulative structural/R curves.
    work = count * max(1, len(structural)+len(executable)) * (9 + 8*len(members))
    require(work <= config['limits']['max_chain_state_checks'], 'analysis check budget exceeded; reduce samples or chain scope explicitly')
    outcomes = list(_outcomes(groups, config['sampling']))
    weights = config['task_weights'];baseline = {};removals={}
    dependencies=graph.get('constraints',{}).get('dependencies',[])
    def metrics(label,chains,states,removed=frozenset()):
        return _stats(chains,weights,members,states,removed,dependencies if label=='frozen_execution' else ())
    for label, chains in [('paper_structure', structural), ('frozen_execution', executable)]:
        baseline[label] = metrics(label,chains,outcomes)
    available = [({g: True for g in groups}, 1.)]
    deterministic_baseline = metrics('frozen_execution',executable,available)
    for member in members:
        loss = {}
        for label, chains in [('paper_structure', structural), ('frozen_execution', executable)]:
            after = metrics(label,chains,outcomes,{member})
            loss[label] = dict(weighted_target_effectiveness=after['weighted_target_effectiveness'],
                effectiveness_loss=baseline[label]['weighted_target_effectiveness']-after['weighted_target_effectiveness'],
                per_task=after['per_task'])
        fixed = metrics('frozen_execution',executable,available,{member})
        removed_roles = next(m['role_ids'] for m in graph['members'] if m['id'] == member)
        removals[member] = dict(physical_id=member, all_role_ids=removed_roles,
            affected_activity_nodes=sorted(n['id'] for n in nodes.values() if n.get('physical_id') == member),
            expected_loss=loss,
            all_relations_available=dict(completed_tasks=[t for t in weights if fixed['per_task'][t]['completion_probability'] == 1],
                affected_tasks=[t for t in weights if fixed['per_task'][t]['completion_probability'] == 0],
                weighted_completion_loss=deterministic_baseline['weighted_target_effectiveness']-fixed['weighted_target_effectiveness']))
    degree = {}
    for member in members:
        neighbors = set()
        for e in edges.values():
            a, b = nodes[e['from']], nodes[e['to']]
            endpoints = [(n.get('physical_id') or 'target:'+n['task_id']) for n in (a, b)]
            if member in endpoints:neighbors.update(x for x in endpoints if x != member)
        degree[member] = len(neighbors)
    rankings = dict(paper_member_R=_ranks(baseline['paper_structure']['member_R']),
                    frozen_execution_member_R=_ranks(baseline['frozen_execution']['member_R']),
                    fixed_execution_loss=_ranks({m: removals[m]['expected_loss']['frozen_execution']['effectiveness_loss'] for m in members}),
                    physical_neighbor_degree=_ranks(degree))
    from .member_centrality import calculate, METHODS
    comparison=calculate(graph,resolved,max_states=config['limits']['max_search_states'],
                         max_cycles=config['limits']['max_chains'])
    rankings.update({key:_ranks(comparison['values'][key]) for key in METHODS})
    curves = {}
    for key in ('paper_member_R', 'physical_neighbor_degree')+METHODS:
        removed=set();curve=[]
        for row in [None] + rankings[key]:
            if row:removed.add(row['member'])
            curve.append(dict(removed_members=sorted(removed), **{
                label: metrics(label,chains,outcomes,removed)['weighted_target_effectiveness']
                for label, chains in [('paper_structure', structural), ('frozen_execution', executable)]}))
        curves[key] = curve
    result = dict(format_version='member-criticality-report-1.0',
        status='complete' if search['complete'] else 'structural_search_incomplete',
        graph_hash=sha(graph), config=deepcopy(config), templates=templates,
        metric_definition=dict(R='sum_task w(task)*E[number of surviving typed chains containing member]',
            Ef='sum_task w(task)*P(at least one surviving chain)',
            physical_aggregation='one membership per chain even if multiple roles or activities belong to the same member',
            relay_aggregation='required relay physical members count as chain membership; an extension of paper role-node R',
            paper_source='reference equations (6),(7); physical-member grouping is an explicit extension',
            ties='competition ranks, absolute numeric tolerance 1e-12; IDs break display order only'),
        sampling=dict(**config['sampling'], realized_states=len(outcomes), independent_units='declared functional relation draw groups',
                      group_count=len(groups), stochastic_group_count=variable, common_states_for_all_member_removals=True,
                      estimator='exact state expectation' if config['sampling']['method']=='exact' else 'Monte Carlo sample average, not a population exact result'),
        state_ledger=dict(group_order=list(groups), states=[dict(bits=''.join('1' if alive[g] else '0' for g in groups),weight=p)
                                                           for alive,p in outcomes]),
        search={k:v for k,v in search.items() if k!='chains'},
        scope=dict(structural='paper templates on the frozen selected activity-instance graph; not all possible original resource routes',
                   structural_metrics='exact pool' if search['complete'] else 'lower bound from partial pool; structural ranking provisional',
                   executable='only source-selected, jointly validated execution routes; no candidate-pool union',
                   node_failures='persistent whole-member unavailability over the entire fixed plan, not timed recovery',
                   domain_validity='simulation assumptions, not real-system validation'),
        resolved_probabilities=resolved, structural_chains=structural, frozen_execution_chains=executable,
        baseline=baseline, used_members=members, unused_members=sorted(all_members-set(members)),
        removals=removals, rankings=rankings, deletion_curves=curves,structural_comparison=comparison,
        deletion_curve_policy='remove members in the initial static ranking; recomputation of adaptive rankings is not claimed',
        template_coverage={t: dict(structural_chain_count=sum(c['task_id']==t for c in structural),
                                   frozen_chain_count=sum(c['task_id']==t for c in executable)) for t in tasks})
    result['result_hash'] = sha(result)
    return result


def draft_config(graph):
    """An intentionally incomplete, non-runnable template: no invented defaults."""
    return dict(format_version=CONFIG_VERSION, task_weights={t['id']:None for t in graph['tasks']},
        probabilities=dict(by_type={k:dict(value=None,origin='synthetic_assumption',source_refs=[])
                                    for k in sorted({e['kind'] for e in graph['edges']})},by_edge={}),
        templates='paper_seven', sampling=dict(method='monte_carlo',samples=1000,seed=20261204,max_exact_groups=16),
        limits=dict(max_search_states=100000,max_chains=10000,max_chain_state_checks=10000000),source_refs=[])

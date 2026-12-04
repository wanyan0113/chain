"""Freeze a selected member network as typed, task-scoped functional relations.

This is an analysis projection, not an FDNA dependency graph or a new planner.
Activity instances remain distinct; physical identities drive member failures.
"""
from collections import defaultdict
from copy import deepcopy
import math

from .contracts import require
from .joint_identity import sha

VERSION = 'member-functional-network-1.0'
ROLE_TYPES = {'insight': 'S', 'coordination': 'D', 'manifestation': 'I'}
RELATIONS = {('S', 'S'): 'information_sharing', ('S', 'D'): 'information_transfer',
             ('D', 'D'): 'decision_coordination', ('D', 'S'): 'information_feedback',
             ('D', 'I'): 'command_execution'}


def physical_id(artifact):
    value = artifact.get('attributes', {}).get('physical_id', artifact['id'])
    require(isinstance(value, str) and value.strip(), 'physical identity must be a nonempty string')
    return value


def _source(report):
    require(report.get('selected_candidate_ids'), 'source has no selected normal network')
    if report.get('organization_mode') == 'primary_standby' and 'source_report' in report:
        from .team_optimization_verify import verify_team_optimization
        check = verify_team_optimization(report, max_reference_combinations=1)
        scene = report['search_scene']
        candidates = report['source_report']['candidates']
        chosen = [(cid, candidates[cid]['task'], candidates[cid]) for cid in report['selected_candidate_ids']]
        kind = 'primary_standby'
    elif 'design_report' in report and 'candidates' in report:
        from .joint_verify import verify_joint
        check = verify_joint(report)
        scene = report['input_snapshot']['scene']
        chosen = [(cid, report['candidates'][cid]['task_id'], report['candidates'][cid]['chain'])
                  for cid in report['selected_candidate_ids']]
        kind = 'joint_planning'
    else:
        raise ValueError('unsupported normal report; use a primary/standby or joint-planning report')
    require(check['status'] == 'passed', 'source verification failed: ' + check.get('reason', ''))
    require(len({task for _, task, _ in chosen}) == len(chosen), 'duplicate selected task')
    require({task for _, task, _ in chosen} == {t['id'] for t in scene['tasks']},
            'selected normal network must cover all source tasks')
    return scene, chosen, kind, check


def compile_selected_network(report, *, interaction_scope):
    """Only selected, already jointly feasible chains are executable routes.

    role_pair: a persistent typed role/route relationship has one state per draw.
    activity_instance: each recorded task interaction is a separate trial.
    Both choices are explicit; no independence is inferred from a drawn arrow.
    """
    require(interaction_scope in ('role_pair', 'activity_instance'), 'declare interaction_scope')
    scene, chosen, source_kind, check = _source(report)
    artifacts = {a['id']: a for a in scene['artifacts']}
    members = defaultdict(list)
    for a in scene['artifacts']:
        members[physical_id(a)].append(a['id'])
    graph = dict(format_version=VERSION, source_kind=source_kind, source_report_sha256=sha(report),
                 source_run_id=report.get('run_id'), source_verification=check,
                 interaction_scope=interaction_scope, nodes=[], edges=[], tasks=[], executable_chains=[],
                 members=[dict(id=key, role_ids=sorted(ids)) for key, ids in sorted(members.items())],
                 constraints=dict(resource_scope='source_selected_joint_network_only',
                                  dependencies=deepcopy(scene.get('dependencies', [])),
                                  resource_groups=deepcopy(scene.get('resource_groups', [])),
                                  network_relations=deepcopy((report.get('network') or {}).get('relations', []))))
    used = set()
    for cid, task, chain in sorted(chosen, key=lambda row: row[1]):
        steps = chain['plan']['steps']
        require(steps, 'selected chain has no activities')
        source, sink = 'target-source-' + sha(task)[:20], 'target-sink-' + sha(task)[:20]
        graph['nodes'] += [dict(id=source, type='T_source', task_id=task, physical_id=None, role_id=None),
                           dict(id=sink, type='T_sink', task_id=task, physical_id=None, role_id=None)]
        task_input = next(t for t in scene['tasks'] if t['id'] == task)
        graph['tasks'].append(dict(id=task, target=task_input.get('target'), source=source, sink=sink,
                                   target_split='same_target_source_and_sink', selected_candidate_id=cid))
        activity_nodes = []
        for index, step in enumerate(steps):
            ids = step.get('members', [step.get('artifact')])
            require(len(ids) == 1 and ids[0] in artifacts,
                    'analysis supports one active member per activity; workload teams require another model')
            role = step['role']
            require(role in ROLE_TYPES, 'activity role has no declared S/D/I mapping: ' + role)
            member = physical_id(artifacts[ids[0]]); used.add(member)
            interval = (chain.get('execution') or {}).get('schedule', [])
            timing = interval[index] if index < len(interval) else step
            require(all(type(timing.get(k)) in (int, float) and math.isfinite(timing[k])
                        for k in ('start_s', 'end_s')), 'source activity timing is missing')
            require(timing['end_s'] >= timing['start_s'] >= 0, 'invalid source timing')
            node = dict(id='activity-' + sha([task, cid, index])[:24], type=ROLE_TYPES[role], task_id=task,
                        physical_id=member, role_id=ids[0], activity=step['activity'], stage_index=index,
                        stage_instance_id=step.get('step_instance_id', step.get('id')),
                        start_s=timing['start_s'], end_s=timing['end_s'],
                        source_candidate_id=cid, required_capabilities=deepcopy(step['required_capabilities']))
            activity_nodes.append(node); graph['nodes'].append(node)
        sequence = [next(n for n in graph['nodes'] if n['id'] == source)] + activity_nodes + [
            next(n for n in graph['nodes'] if n['id'] == sink)]
        edge_ids = []
        for index, (left, right) in enumerate(zip(sequence, sequence[1:])):
            route = []
            if index == 0:
                kind = 'acquisition'
            elif index == len(sequence) - 2:
                kind = 'task_effect'
            else:
                messages = [m for m in chain.get('execution', {}).get('messages', [])
                            if m['stage_index'] == index]
                require(len(messages) <= 1, 'multiple messages per handoff need an explicit analysis mapping')
                route = deepcopy(messages[0]['route'].get('via', [])) if messages else []
                kind = ('internal_handoff' if left['physical_id'] == right['physical_id'] and not route
                        else RELATIONS.get((left['type'], right['type']), 'activity_handoff'))
            require(all(r in artifacts for r in route), 'unknown relay in selected route')
            required = sorted({p for p in (left['physical_id'], right['physical_id']) if p} |
                              {physical_id(artifacts[r]) for r in route})
            used.update(required)
            eid = 'relation-' + sha([task, cid, index, route])[:24]
            # Target-related trials remain target-specific in role-pair mode.
            semantic = [kind, left.get('role_id') or left['id'], right.get('role_id') or right['id'], route]
            group = eid if interaction_scope == 'activity_instance' else 'relation-state-' + sha(semantic)[:24]
            graph['edges'].append(dict(id=eid, **{'from': left['id'], 'to': right['id']}, kind=kind,
                draw_group=group, required_members=required, relay_roles=route,
                source_refs=[dict(candidate_id=cid, task_id=task, handoff_index=index)],
                interpretation=('declared same-member internal handoff; not a separate radio message'
                                if kind == 'internal_handoff' else 'functional relation, not FDNA dependence')))
            edge_ids.append(eid)
        graph['executable_chains'].append(dict(id='source-chain-' + sha([task, cid])[:24], task_id=task,
            node_ids=[n['id'] for n in sequence], edge_ids=edge_ids, source_candidate_id=cid,
            validation='source_selected_joint_constraints', execution_scope='frozen_selected_plan_no_reassignment'))
    graph['used_members'] = sorted(used)
    graph['projection_hash'] = sha(graph)
    return graph

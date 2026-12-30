"""Normal single-active selection and post-selection static backup information.

These are policies of the existing pipeline, not a separate planner or entry.
No failure event, failover, reservation of standby capacity or reliability model.
"""
from copy import deepcopy
import math

from .contracts import require
from .joint_identity import sha
from design.engine import network_conflicts

POLICY = 'single-active-member-1.0'


def enabled(config):
    return config.get('organization_mode') == 'primary_standby'


def validate(config):
    if not enabled(config):
        require('primary_evaluation' not in config and 'standby' not in config,
                'primary/standby options require organization_mode=primary_standby')
        return
    require(config['max_members'] == 1, 'primary/standby has exactly one active member per stage')
    require('primary_evaluation' in config, 'declare member accuracy origin and definition once in primary_evaluation')
    declaration = config['primary_evaluation']
    require(declaration['accuracy_definition'].strip() and all(r.strip() for r in declaration['source_refs']),
            'accuracy definition and source references cannot be blank')
    if 'execution' in config:
        for row in config['execution']['member_metrics']:
            require(type(row.get('accuracy')) in (int, float) and math.isfinite(row['accuracy']) and
                    0 <= row['accuracy'] <= 1, 'primary activity metric needs accuracy in [0,1]')
        require(all(r['duration_s'] == 0 and r['cost']['value'] == 0
                    for r in config['execution']['fusion_metrics']),
                'single-active stages do not add team fusion overhead')


def context(config):
    return {'organization_mode': 'primary_standby'} if enabled(config) else {}


def validate_scene(scene, config):
    if not enabled(config):
        return
    aliases = {}
    for a in scene['artifacts']:
        identity, basis = _physical(a)
        if basis == 'explicit_physical_id':
            aliases.setdefault(identity, set()).add(a['id'])
    groups = [set(g['artifacts']) for g in scene.get('resource_groups', [])]
    require(all(len(nodes) == 1 or any(nodes <= g for g in groups) for nodes in aliases.values()),
            'physical aliases need an explicit shared resource group with declared capacity')


def member_metric(source, stage, *, task_id=None):
    """Read the actual member's activity metric, never invent a group quality."""
    require(len(stage['members']) == 1, 'normal primary stage must be single-active')
    scene, config = source['input_snapshot']['scene'], source['input_snapshot']['config']
    member = stage['members'][0]
    if 'execution' in config:
        from .team_execution import metric
        result = metric(config, stage, member, include_accuracy=True, task_id=task_id)
    else:
        a = next(a for a in scene['artifacts'] if a['id'] == member)
        activities = a.get('activity_metrics', {})
        raw = activities[stage['activity']] if stage['activity'] in activities else a.get('metrics')
        require(isinstance(raw, dict), 'missing member activity metrics')
        result = deepcopy(raw)
        result['source_refs'] = a['source_refs'] or config['primary_evaluation']['source_refs']
    require(type(result.get('accuracy')) in (int, float) and math.isfinite(result['accuracy']) and
            0 <= result['accuracy'] <= 1, 'invalid member accuracy')
    require(type(result.get('duration_s')) in (int, float) and math.isfinite(result['duration_s']) and
            result['duration_s'] > 0 and type(result['cost']['value']) in (int, float) and
            math.isfinite(result['cost']['value']) and result['cost']['value'] >= 0 and
            result['cost']['unit'] == scene['policies']['cost_unit'] and result['source_refs'],
            'invalid member time, cost, unit or sources')
    return result


def fill_registry(source, result):
    from .team_evaluation import plan_keys
    return _fill_registry(source, result,
        ((chain, plan_keys(chain)) for chain in source['candidates'].values()))


def _fill_registry(source, result, keyed_chains):
    """Use identities owned by this preparation call, never a passed-result cache."""
    config = source['input_snapshot']['config']
    declaration = config['primary_evaluation']
    unit = source['input_snapshot']['scene']['policies']['cost_unit']
    result.update(format_version='task-flow-team-evaluation-1.3', policy=POLICY,
                  duration_policy='single_member_activity_v1',
                  chain_quality_policy='product_of_member_activity_quality_v1',
                  quality_assumption='Direct member activity accuracy; serial product is an index, not a validated success probability.',
                  source_refs=deepcopy(declaration['source_refs']))
    records = {r['plan_key']: r for r in result['records']}
    for chain, keys in keyed_chains:
        for stage, key in zip(chain['plan']['steps'], keys):
            row = records[key]
            m = member_metric(source, stage, task_id=chain['task'])
            row['member_metrics'] = {stage['members'][0]: {k: deepcopy(m[k]) for k in ('duration_s', 'cost', 'source_refs')}}
            row['fusion'] = dict(duration_s=0, cost=dict(value=0, unit=unit), source_refs=deepcopy(declaration['source_refs']))
            quality = row['quality']
            quality.update(value=m['accuracy'], origin=declaration['accuracy_origin'],
                           source_refs=deepcopy(m['source_refs']), semantics='quality_score',
                           definition=declaration['accuracy_definition'], evaluation_method='direct_member_activity_metric',
                           population='declared-normal-task-inputs', comparison_scale_id='member-activity-quality-v1')
            quality['execution_conditions']['description'] = 'Single active member for the bound activity and source inputs; no group fusion or fault guarantee.'
    return result


def _stage_signature(stage):
    return {k: stage[k] for k in ('step_instance_id', 'activity', 'role', 'required_capabilities',
                                  'min_level', 'members', 'capability_assignments', 'hub')}


def _physical(artifact):
    value = artifact['attributes'].get('physical_id')
    if value is not None:
        require(isinstance(value, str) and value.strip(), 'physical_id must be a nonempty string')
        return value, 'explicit_physical_id'
    return artifact['id'], 'artifact_identity_only'


def static_roles(report):
    """Annotate a selected normal network; never change its selection/scores."""
    source = report['source_report']
    config = source['input_snapshot']['config']
    require(enabled(config) and report['selected_candidate_ids'], 'static roles require a selected primary-mode network')
    scene = report['search_scene']
    artifacts = {a['id']: a for a in scene['artifacts']}
    source_candidates = source['candidates']
    scores = report['evaluation']['candidates']
    raw = report['raw_metrics']
    selected_ids = report['selected_candidate_ids']
    selected = [source_candidates[c] for c in selected_ids]
    policy = config.get('standby', {})
    limit, budget = policy.get('limit', 3), policy.get('max_checks', 100000)
    checks = 0
    result = dict(format_version='normal-primary-static-standby-1.0',
                  source_input_hash=source['input_hash'], evaluation_context_hash=report['evaluation']['evaluation_context_hash'],
                  selected_candidate_ids=list(selected_ids), normal_network_score=report['network']['score'],
                  normal_optimality=report['optimality'], standby_participates_in_normal_selection=False,
                  standby_capacity_reserved=False, failover_verified=False, simultaneous_failures_verified=False,
                  ranking_scope='static normal-state replacements within the frozen generated candidate pool',
                  policy=dict(limit=limit, max_checks=budget), stages=[])

    def view(c):
        return dict(c, id=c['candidate_id'], metrics=raw[c['candidate_id']]['metrics'], **scores[c['candidate_id']])

    for primary_chain in selected:
        primary_id = primary_chain['candidate_id']
        stages = primary_chain['plan']['steps']
        peers = [c for cid, c in sorted(source_candidates.items()) if c['task'] == primary_chain['task'] and
                 c['flow_id'] == primary_chain['flow_id'] and len(c['plan']['steps']) == len(stages) and cid != primary_id]
        for index, stage in enumerate(stages):
            require(len(stage['members']) == 1, 'primary mode cannot annotate a multi-active stage')
            primary = stage['members'][0]
            physical, basis = _physical(artifacts[primary])
            row = dict(task_id=primary_chain['task'], flow_id=primary_chain['flow_id'],
                       selected_candidate_id=primary_id, stage_index=index, step_instance_id=stage['step_instance_id'],
                       activity=stage['activity'], role=stage['role'], required_capabilities=stage['required_capabilities'],
                       primary=dict(artifact=primary, physical_id=physical, identity_basis=basis),
                       standby=[], checked_candidates=0, feasible_replacements=0,
                       complete=limit != 0, status='complete' if limit else 'not_requested')
            best_by_member = {}
            if limit:
                for replacement in peers:
                    if checks >= budget:
                        row.update(complete=False, status='partial')
                        break
                    checks += 1
                    row['checked_candidates'] += 1
                    proposed = replacement['plan']['steps']
                    if any(_stage_signature(a) != _stage_signature(b) for i, (a, b) in enumerate(zip(stages, proposed)) if i != index):
                        continue
                    change = proposed[index]
                    if len(change['members']) != 1:
                        continue
                    # Flow and stage semantics stay unchanged; only this provider changes.
                    if any(change[k] != stage[k] for k in ('step_instance_id', 'activity', 'role', 'required_capabilities', 'min_level')):
                        continue
                    member = change['members'][0]
                    if member == primary:
                        continue
                    identity, identity_basis = _physical(artifacts[member])
                    if identity == physical:
                        continue
                    chosen = [replacement if c['candidate_id'] == primary_id else c for c in selected]
                    if network_conflicts([view(c) for c in chosen], scene):
                        continue
                    row['feasible_replacements'] += 1
                    network_score = sum(scores[c['candidate_id']]['score'] for c in chosen) / len(chosen)
                    item = dict(artifact=member, physical_id=identity, identity_basis=identity_basis,
                                replacement_candidate_id=replacement['candidate_id'],
                                replacement_chain_score=scores[replacement['candidate_id']]['score'],
                                replacement_network_score=network_score, metrics=deepcopy(raw[replacement['candidate_id']]['metrics']))
                    key = (-network_score, member, replacement['candidate_id'])
                    if member not in best_by_member or key < best_by_member[member][0]:
                        best_by_member[member] = (key, item)
            ordered = sorted(best_by_member.values(), key=lambda p: p[0])
            row['standby'] = [dict(item, rank=i+1) for i, (_, item) in enumerate(ordered[:limit])]
            result['stages'].append(row)
    result['checks'] = checks
    result['complete'] = all(r['complete'] for r in result['stages'])
    result['source_candidate_search_complete'] = source['candidate_search_complete']
    result['payload_hash'] = sha(result)
    return result


def verify_roles(report):
    require(report.get('organization_mode') == 'primary_standby', 'missing organization mode')
    if report['selected_candidate_ids']:
        require(report.get('primary_standby') == static_roles(report), 'primary/static standby data changed')
    else:
        require('primary_standby' not in report, 'unselected network cannot declare primary roles')


def summary_lines(report):
    if not report.get('primary_standby'):
        return []
    def escaped(value):
        return str(value).replace('|', '\\|').replace('\n', ' ')
    result = ['', '## Normal primary and static standby', '',
              '| Task | Stage | Primary | Static standby order | Check status |',
              '|---|---|---|---|---|']
    for r in report['primary_standby']['stages']:
        order = ' → '.join(x['artifact'] for x in r['standby']) or '—'
        result.append('| ' + ' | '.join(escaped(x) for x in
                      (r['task_id'], r['step_instance_id'], r['primary']['artifact'], order, r['status'])) + ' |')
    result += ['', 'This order describes normal-state static replacement only; it is not a fault switch guarantee.', '']
    return result

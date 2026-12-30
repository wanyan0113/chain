"""Project direct values or declared simulation parameters after role inference.

No role inference, default coefficients, routes, resources or mutable caches.
Bindings must come from the caller's separately verified capability inference.
"""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from design.sequences import ACTIVITY_ROLES
from fdna.structure import digest
from .contracts import require

INPUT = 'equipment-activity-metrics-1.0'
OUTPUT = 'equipment-activity-metric-projection-1.0'
RULE = 'direct_activity_task_selector_v1'
DISTANCE_RULE = 'declared_distance_model_v1'
_ROW = json.loads(Path(__file__).with_name('team_execution.schema.json').read_text(encoding='utf-8'))['properties']['member_metrics']['items']
# Only the equipment entry accepts simulation inputs. Native execution accepts resolved values.
_MODEL = dict(type='object',additionalProperties=False,
    required=['distance_unit','time_per_distance_s','accuracy_loss_per_distance','cost_per_distance'],
    properties=dict(distance_unit=dict(type='string',minLength=1),
        time_per_distance_s=dict(type='number',minimum=0),
        accuracy_loss_per_distance=dict(type='number',minimum=0,maximum=1),
        cost_per_distance=dict(type='number',minimum=0)))
_MODEL['properties']['base'] = dict(type='object', additionalProperties=False,
    required=['duration_s','accuracy','cost'],
    properties={k:_ROW['properties'][k] for k in ('duration_s','accuracy','cost')})
_PARAMETER_ROW = dict(_ROW, required=['artifact','activity','source_refs','distance_model'],
    properties={**{k:v for k,v in _ROW['properties'].items() if k not in ('duration_s','accuracy','cost')},
                'distance_model':_MODEL})


def _distance_for(contexts, task_id, physical_id, role):
    if contexts is None:
        return None
    if isinstance(contexts, dict):
        context = contexts.get((task_id, physical_id))
    else:
        matches = []
        for ctx in contexts:
            if ctx['task'] != task_id:
                continue
            target = ctx['artifact']
            if isinstance(target, dict):
                if target['physical_id'] != physical_id or target.get('scope',role) != role:
                    continue
            elif target != physical_id:
                continue
            matches.append(ctx)
        require(len(matches) <= 1, 'ambiguous distance context')
        context = matches[0] if matches else None
    if context is None:
        return None
    value = context.get('attributes', {}).get('target_distance')
    if not isinstance(value, dict) or type(value.get('value')) not in (int, float):
        return None
    return value


def _apply_distance_model(row, distance):
    model = row.get('distance_model')
    if model is None:
        return {k: deepcopy(v) for k, v in row.items() if k != 'task_id'}
    require(distance is not None, 'distance model requires task target_distance')
    require(distance.get('unit') == model['distance_unit'], 'distance model unit mismatch')
    require(0 <= distance['value'] and isfinite(distance['value']), 'invalid target distance')
    value = Decimal(str(distance['value']))
    base = model.get('base',row)
    output = {k: deepcopy(v) for k, v in row.items() if k not in ('task_id', 'distance_model')}
    duration = Decimal(str(base['duration_s'])) + Decimal(str(model['time_per_distance_s'])) * value
    output['duration_s'] = float(duration.quantize(Decimal('0.001'), rounding=ROUND_HALF_UP))
    output['accuracy'] = max(0.0, float(Decimal(str(base['accuracy'])) - Decimal(str(model['accuracy_loss_per_distance'])) * value))
    output['cost'] = dict(base['cost'])
    output['cost']['value'] = float(Decimal(str(base['cost']['value'])) + Decimal(str(model['cost_per_distance'])) * value)
    require(output['duration_s'] > 0 and isfinite(output['duration_s']) and isfinite(output['cost']['value']),
            'invalid calculated activity duration or cost')
    return output


def _assign_row(row, by_role, *, distance=None):
    member = by_role.get((row['artifact'], ACTIVITY_ROLES[row['activity']]))
    if member is None:
        return None
    output = _apply_distance_model(row, distance)
    output['artifact'] = member
    return output


def map_legacy_rows(rows, members):
    """Compatibility adapter: old callers retain their existing validation order."""
    by_role = {(row['physical_id'], row['role']): name for name, row in members.items()}
    result = []
    for row in rows:
        assigned = _assign_row(row, by_role)
        if assigned is not None: result.append(assigned)
    return result


def validate_inputs(document, equipment_ids, members, task_ids, cost_unit):
    """Format/identity contract only; no assignment or scope resolution here."""
    require(isinstance(document, dict) and set(document) == {'format_version', 'member_metrics', 'source_refs'}
            and document['format_version'] == INPUT, 'invalid equipment activity metric input')
    digest([document, equipment_ids, members, task_ids, cost_unit])
    require(isinstance(equipment_ids, list) and equipment_ids
            and all(type(s) is str and s.strip() == s and s for s in equipment_ids)
            and len(set(equipment_ids)) == len(equipment_ids), 'invalid equipment identities')
    require(isinstance(task_ids, list) and task_ids
            and all(type(s) is str and s.strip() == s and s for s in task_ids)
            and len(set(task_ids)) == len(task_ids), 'invalid task identities')
    require(type(cost_unit) is str and cost_unit.strip() == cost_unit and cost_unit, 'invalid metric cost unit')
    require(isinstance(members, dict) and members, 'proven member bindings required')
    pairs = set()
    for name, row in members.items():
        require(type(name) is str and name and isinstance(row, dict) and set(row) == {'physical_id', 'role'}
                and row['physical_id'] in equipment_ids and type(row['role']) is str
                and row['role'] in set(ACTIVITY_ROLES.values()), 'invalid proven member binding')
        pair = row['physical_id'], row['role']
        require(pair not in pairs, 'ambiguous equipment role binding'); pairs.add(pair)
    refs = document['source_refs']
    require(isinstance(refs, list) and refs and all(type(s) is str and s.strip() for s in refs), 'metric input source missing')
    rows = document['member_metrics']
    require(isinstance(rows, list), 'member_metrics must be a list')
    seen = set()
    validator = Draft202012Validator(_ROW)
    parameter_validator = Draft202012Validator(_PARAMETER_ROW)
    for row in rows:
        require(isinstance(row, dict), 'metric row must be an object')
        basic = {k: v for k, v in row.items() if k != 'task_id'}
        if 'distance_model' in basic:
            require(isinstance(basic['distance_model'],dict), 'invalid distance model')
            if 'base' not in basic['distance_model']:
                # Compatibility with the initial flat simulation declarations.
                basic = deepcopy(basic)
                basic['distance_model']['base'] = {k:basic.pop(k) for k in ('duration_s','accuracy','cost') if k in basic}
            errors = list(parameter_validator.iter_errors(basic))
        else:
            errors = list(validator.iter_errors(basic))
        require(not errors, 'invalid equipment activity metric: ' + '; '.join(e.message for e in errors[:3]))
        require(row['artifact'] in equipment_ids, 'metric references unknown equipment')
        base = basic['distance_model']['base'] if 'distance_model' in basic else basic
        require(base['cost']['unit'] == cost_unit, 'metric cost unit mismatch')
        require('task_id' not in row or row['task_id'] in task_ids, 'metric references unknown task')
        selector = row['artifact'], row['activity'], tuple(sorted(row['capabilities'])) if 'capabilities' in row else None
        key = row.get('task_id'), selector
        require(key not in seen, 'duplicate scoped metric selector'); seen.add(key)
        if 'distance_model' in row:
            model = row['distance_model']
            require(all(type(v) in (int,float) and isfinite(v) for v in (
                base['duration_s'],base['accuracy'],base['cost']['value'],model['time_per_distance_s'],
                model['accuracy_loss_per_distance'],model['cost_per_distance'])), 'invalid model parameter')
            require(model['distance_unit'].strip() == model['distance_unit'], 'invalid distance model unit')
            require(all(key in base for key in ('duration_s', 'accuracy', 'cost')),
                    'distance model requires base duration, accuracy and cost')


def prepare(document, *, equipment_ids, members, task_ids, cost_unit, task_contexts=None):
    """Per selector, a task-specific row replaces its global counterpart.

Other capability selectors remain distinct, in source order. Existing downstream
exact-capability-before-default lookup remains authoritative. No missing values
are invented, and unproven roles are reported as not applicable.
"""
    validate_inputs(document, equipment_ids, members, task_ids, cost_unit)
    rows = document['member_metrics']
    by_role = {(row['physical_id'], row['role']): name for name, row in members.items()}
    def selector(row):
        return row['artifact'], row['activity'], tuple(sorted(row['capabilities'])) if 'capabilities' in row else None
    tasks, trace, excluded = [], [], []
    for task in task_ids:
        overrides = {selector(row) for row in rows if row.get('task_id') == task}
        metrics = []
        for index, row in enumerate(rows):
            if 'task_id' in row and row['task_id'] != task: continue
            if 'task_id' not in row and selector(row) in overrides:
                excluded.append(dict(task_id=task, input_index=index, reason='task_specific_same_selector'))
                continue
            role = ACTIVITY_ROLES[row['activity']]
            distance = None
            if 'distance_model' in row and (row['artifact'],role) in by_role:
                distance = _distance_for(task_contexts, task, row['artifact'],role)
            output = _assign_row(row, by_role, distance=distance)
            if output is None:
                excluded.append(dict(task_id=task, input_index=index, reason='no_proven_member_for_activity'))
                continue
            member = output['artifact']
            metrics.append(output)
            trace.append(dict(task_id=task, input_index=index, output_index=len(metrics)-1,
                physical_id=row['artifact'], member_id=member, activity=row['activity'],
                scope='task' if 'task_id' in row else 'global', source_refs=deepcopy(row['source_refs']),
                rule=DISTANCE_RULE if distance is not None else RULE))
            if distance is not None:
                trace[-1].update(role=role,target_distance=deepcopy(distance))
        tasks.append(dict(task_id=task, member_metrics=metrics))
    result = dict(format_version=OUTPUT, rule=RULE,
        binding=dict(input_sha256=digest(document), equipment_sha256=digest(equipment_ids),
            members_sha256=digest(members), task_ids=deepcopy(task_ids), cost_unit=cost_unit),
        tasks=tasks, assignments=trace, not_applicable=excluded,
        source_refs=deepcopy(document['source_refs']),
        coverage='only declared rows; required-stage completeness remains a downstream check',
        derivation=(DISTANCE_RULE if any('distance_model' in row for row in rows)
                    else 'direct_values_only; no numerical formula or missing-value estimation'))
    if result['derivation']==DISTANCE_RULE:
        result['binding']['contexts_sha256']=digest(task_contexts if isinstance(task_contexts,list) else
            [[a,b,v] for (a,b),v in sorted((task_contexts or {}).items())])
    result['result_sha256'] = digest(result)
    return result

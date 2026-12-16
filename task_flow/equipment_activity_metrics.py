"""Direct equipment/activity metrics to proven member bindings, per task.

No role inference, numerical estimation, routes, resources or mutable caches.
Bindings must come from the caller's separately verified capability inference.
"""
from copy import deepcopy
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from design.sequences import ACTIVITY_ROLES
from fdna.structure import digest
from .contracts import require

INPUT = 'equipment-activity-metrics-1.0'
OUTPUT = 'equipment-activity-metric-projection-1.0'
RULE = 'direct_activity_task_selector_v1'
_ROW = json.loads(Path(__file__).with_name('team_execution.schema.json').read_text(encoding='utf-8'))['properties']['member_metrics']['items']


def _assign_row(row, by_role):
    member = by_role.get((row['artifact'], ACTIVITY_ROLES[row['activity']]))
    if member is None:
        return None
    output = {k: deepcopy(v) for k, v in row.items() if k != 'task_id'}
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
    for row in rows:
        require(isinstance(row, dict), 'metric row must be an object')
        basic = {k: v for k, v in row.items() if k != 'task_id'}
        errors = list(validator.iter_errors(basic))
        require(not errors, 'invalid equipment activity metric: ' + '; '.join(e.message for e in errors[:3]))
        require(row['artifact'] in equipment_ids, 'metric references unknown equipment')
        require(row['cost']['unit'] == cost_unit, 'metric cost unit mismatch')
        require('task_id' not in row or row['task_id'] in task_ids, 'metric references unknown task')
        selector = row['artifact'], row['activity'], tuple(sorted(row['capabilities'])) if 'capabilities' in row else None
        key = row.get('task_id'), selector
        require(key not in seen, 'duplicate scoped metric selector'); seen.add(key)


def prepare(document, *, equipment_ids, members, task_ids, cost_unit):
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
            output = _assign_row(row, by_role)
            if output is None:
                excluded.append(dict(task_id=task, input_index=index, reason='no_proven_member_for_activity'))
                continue
            member = output['artifact']
            metrics.append(output)
            trace.append(dict(task_id=task, input_index=index, output_index=len(metrics)-1,
                physical_id=row['artifact'], member_id=member, activity=row['activity'],
                scope='task' if 'task_id' in row else 'global', source_refs=deepcopy(row['source_refs']), rule=RULE))
        tasks.append(dict(task_id=task, member_metrics=metrics))
    result = dict(format_version=OUTPUT, rule=RULE,
        binding=dict(input_sha256=digest(document), equipment_sha256=digest(equipment_ids),
            members_sha256=digest(members), task_ids=deepcopy(task_ids), cost_unit=cost_unit),
        tasks=tasks, assignments=trace, not_applicable=excluded,
        source_refs=deepcopy(document['source_refs']),
        coverage='only declared rows; required-stage completeness remains a downstream check',
        derivation='direct_values_only; no numerical formula or missing-value estimation')
    result['result_sha256'] = digest(result)
    return result

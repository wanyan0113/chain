"""Diagnose scalar flat input against frozen member-scoped OWL evidence.

Ambiguous fields are never resolved by taking a maximum, last row, or union.
Alternative scalar assignments are separate hypothetical diagnostic probes,
never promoted to a valid production case or sent to scoring.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
import hashlib
from itertools import product
from pathlib import Path

from design.capability_identity import load_capability_ontology
from design.knowledge import knowledge_context, knowledge_path, read_knowledge_json
from design.owl_scene import reason_scene, scene_uri
from design.vocabulary import KW
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from task_flow.contracts import require
from task_flow.physical_candidates import SCHEMA
from task_flow.planning_input import run, verify


def choices(rows, field):
    """Retain distinct declared scalar facts, including missing/null facts."""
    result, seen = [], set()
    for row in rows:
        value = row['attributes'].get(field)
        identity = digest(value)
        if identity not in seen:
            seen.add(identity); result.append(deepcopy(value))
    return result


def prepare(scene, subject_type, extra_ontology, max_combinations):
    groups = defaultdict(list)
    for row in scene['artifacts']:
        require(isinstance(row['attributes'].get('physical_id'), str), '必须明确物理装备归属')
        groups[row['attributes']['physical_id']].append(row)
    knowledge = deepcopy(scene['knowledge'])
    if extra_ontology not in knowledge['ontology_files']:
        knowledge['ontology_files'].append(extra_ontology)
    mapping = read_knowledge_json(knowledge_path(knowledge['fact_mappings_file'], '.json').read_text(encoding='utf-8-sig'))
    fields = list(dict.fromkeys(row['field'] for row in mapping['mappings'] if row['kind'] == 'artifact'))
    require(fields, '没有声明装备属性映射')
    template = dict(format_version='physical-candidate-input-1.0', knowledge=knowledge,
        tasks=[{k: deepcopy(v) for k, v in task.items() if k != 'start_s'} for task in scene['tasks']],
        equipment=[], source_refs=['flat-projection-diagnostic-not-production-acceptance'])
    alternatives, conflicts, bindings, counts = [], [], {}, {}
    for pid, rows in groups.items():
        signature = {digest({k: r[k] for k in ('capacity', 'inventory', 'consumable', 'cooldown_s')}) for r in rows}
        require(len(signature) == 1, '同装备资源声明冲突，不能自动合并')
        values = [choices(rows, field) for field in fields]
        count = 1
        for options in values:
            count *= len(options)
        require(count <= max_combinations, '诊断组合超过声明预算：' + pid)
        counts[pid] = count
        # Platform health is the same explicit all-platforms-healthy synthetic
        # baseline used for the preceding component comparison. Component state
        # conflicts are reported separately, never treated as platform health.
        base = dict(id=pid, attributes={}, available=True, ontology_types=[subject_type],
            source_refs=sorted({ref for r in rows for ref in r['source_refs']}), blocking_issue_ids=[],
            **{k: deepcopy(rows[0][k]) for k in ('capacity', 'inventory', 'consumable', 'cooldown_s')})
        for field, options in zip(fields, values):
            if len(options) > 1:
                conflicts.append(dict(physical_id=pid, field=field,
                    observations=[dict(original_member=r['id'], value=deepcopy(r['attributes'].get(field))) for r in rows]))
            # Keep a genuinely unresolved field unknown in the 15-equipment
            # attempt, not a guessed value selected for a desired result.
            base['attributes'][field] = deepcopy(options[0]) if len(options) == 1 else None
        template['equipment'].append(base)
        for index, combination in enumerate(product(*values)):
            alternative = deepcopy(base)
            alternative['id'] = 'flat-probe-' + digest([pid, index, combination])[:24]
            alternative['attributes'] = dict(zip(fields, deepcopy(combination)))
            alternatives.append(alternative)
            bindings[alternative['id']] = pid
    return template, alternatives, bindings, conflicts, counts


def inferred_capabilities(owl, identifier):
    subject = str(scene_uri('artifact', identifier))
    return sorted({o for s, p, o in owl['facts'] if s == subject and p == str(KW.hasCapability)})


def compare(scene, template, alternatives, bindings, counts):
    with knowledge_context(scene) as (prepared, _):
        original = reason_scene(prepared, load_capability_ontology())
    expected = defaultdict(set)
    for row in scene['artifacts']:
        expected[row['attributes']['physical_id']].update(inferred_capabilities(original, row['id']))
    request = dict(format_version='planning-input-1.0', input_mode='equipment_only', operation='preview', data=template)
    attempt = run(request); check = verify(attempt)
    require(check['status'] == 'passed', '扁平入口推理核验失败')
    own = attempt['engine_report']['owl_reasoning']
    rows = [dict(physical_id=e['id'], expected=sorted(expected[e['id']]), actual=inferred_capabilities(own, e['id']))
            for e in template['equipment']]
    probes, reports = [], []
    # Batch limit is the existing flat input schema's supported input bound.
    batch_size = SCHEMA['properties']['equipment']['maxItems']
    for start in range(0, len(alternatives), batch_size):
        document = deepcopy(template); document['equipment'] = alternatives[start:start + batch_size]
        payload = dict(format_version='planning-input-1.0', input_mode='equipment_only', operation='preview', data=document)
        result = run(payload); audit = verify(result)
        require(audit['status'] == 'passed', '反例探针的实际OWL核验失败')
        reports.append(dict(result=result, verification=audit))
        for row in document['equipment']:
            pid = bindings[row['id']]
            actual = inferred_capabilities(result['engine_report']['owl_reasoning'], row['id'])
            target = sorted(expected[pid])
            probes.append(dict(id=row['id'], physical_id=pid, attributes=row['attributes'], capabilities=actual,
                expected=target, extra=sorted(set(actual) - set(target)), missing=sorted(set(target) - set(actual)), matches=actual == target))
    matches = {p: sum(row['matches'] for row in probes if row['physical_id'] == p) for p in counts}
    return dict(original_owl=original, flat_attempt=attempt, flat_verification=check, attempts=rows,
        probe_reports=reports, probes=probes, matching_assignments=matches,
        unrepresentable=[p for p, n in matches.items() if n == 0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', type=Path, required=True)
    parser.add_argument('--ontology-file', required=True)
    parser.add_argument('--subject-type', required=True)
    parser.add_argument('--max-combinations', type=int, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output_dir.exists(), '请使用全新诊断目录，不覆盖历史结果')
    require(args.max_combinations > 0, '诊断预算必须大于0')
    original_bytes = args.scene.read_bytes()
    scene = read_knowledge_json(original_bytes.decode('utf-8-sig'))
    template, alternatives, bindings, conflicts, counts = prepare(scene, args.subject_type, args.ontology_file, args.max_combinations)
    write_bundle(args.output_dir / 'input', {'scene_backup.json': original_bytes.decode('utf-8-sig'),
        'flat_attempt.json': dumps(dict(format_version='planning-input-1.0', input_mode='equipment_only', operation='preview', data=template)),
        'conflicts.json': dumps(conflicts), 'probe_assignments.json': dumps(alternatives)})
    result = compare(scene, template, alternatives, bindings, counts)
    write_bundle(args.output_dir / 'evidence', {k + '.json': dumps(v) for k, v in result.items()})
    unchanged = args.scene.read_bytes() == original_bytes
    require(unchanged, '源输入发生变化')
    summary = dict(status='not_equivalent' if result['unrepresentable'] else 'capabilities_representable_only',
        actual_flat_entry_run=True, input_equipment=len(template['equipment']), conflicting_mapped_fields=len(conflicts),
        scalar_assignments_checked=len(alternatives), matching_assignments=result['matching_assignments'],
        unrepresentable_equipment=result['unrepresentable'], source_unchanged=unchanged,
        source_sha256=hashlib.sha256(original_bytes).hexdigest(),
        chain_scoring_selection_dependency_comparison='not_run_because_capability_equivalence_not_established',
        removal_condition_met=False, component_entry_removed=False,
        scope='existing scalar fields, current declared OWL predicates, and existing field values only; not a claim that all flat schemas are impossible',
        assumptions=['Same synthetic healthy-platform baseline; no automatic merge of component health.',
            'Neutral non-role subject type enables the already declared attribute capability conditions.',
            'Alternative scalar assignments are hypothetical diagnostic probes, not accepted production data.'])
    write_bundle(args.output_dir / 'summary', {'comparison.json': dumps(summary)})
    print(dumps(summary), flush=True)


if __name__ == '__main__':
    main()

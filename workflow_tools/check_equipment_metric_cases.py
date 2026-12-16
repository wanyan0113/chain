"""Development case comparison for B1 metric allocation, never full planning."""
from pathlib import Path
import argparse,json,hashlib
from copy import deepcopy
from unittest.mock import patch
from task_flow.physical_candidates import verify as verify_candidates
from task_flow.equipment_activity_metrics import prepare
from task_flow.equipment_activity_metrics_verify import verify_projection
from design.sequences import ACTIVITY_ROLES
from fdna.workflow_common import dumps,write_bundle


def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def run(case,output):
    case=Path(case).resolve();output=Path(output).resolve()
    if output.exists():raise ValueError('Use a new output directory')
    raw=read(case/'input/equipment_input.json');evidence=read(case/'evidence/inference.json')
    if evidence['input_snapshot']!=raw:raise ValueError('Evidence input mismatch')
    with patch('design.knowledge.ROOT',case),patch('design.knowledge.KNOWLEDGE_ROOT',case/'knowledge'):
        owl_check=verify_candidates(evidence)
    members={r['id']:dict(physical_id=r['physical_id'],role=r['role']) for r in evidence['role_entries']}
    deferred=0
    if (case/'input/planning_request.json').exists():
        data=read(case/'input/planning_request.json')['data']
        source_metrics=deepcopy(data['config']['execution']['member_metrics'])
        unit=data['scene']['policies']['cost_unit']
    else:
        source_metrics=[]
        for row in read(case/'input/activity_and_relay_metrics.json'):
            if row['metric_category']!='member_metrics':deferred+=1;continue
            scopes={'observe':'sensor','assess':'sensor','decide':'processor','act':'effector'}
            if row['functional_scope']!=scopes[row['activity']]:raise ValueError('Activity functional scope mismatch')
            m={k:deepcopy(v) for k,v in row.items() if k not in ('physical_uid','functional_scope','task_identity','metric_category')}
            m.update(artifact=row['physical_uid'],task_id=row['task_identity']);source_metrics.append(m)
        # Cost unit is declared in the frozen original scenario; no conversion.
        scenes=list((case/'reference-only/original-inputs').rglob('scene.json'))
        units={read(p)['policies']['cost_unit'] for p in scenes}
        if len(units)!=1:raise ValueError('Different task cost units require separate batches')
        unit=units.pop()
    doc=dict(format_version='equipment-activity-metrics-1.0',member_metrics=source_metrics,
        source_refs=sorted({r for m in source_metrics for r in m['source_refs']}))
    ctx=dict(equipment_ids=[e['id'] for e in raw['equipment']],members=members,
        task_ids=[t['id'] for t in raw['tasks']],cost_unit=unit)
    projected=prepare(doc,**ctx);audit=verify_projection(projected,doc,**ctx)
    # Only now read withheld aliases / original-member records, for comparison.
    expected=read(case/'reference-only/expected_members.json')
    if isinstance(expected,dict):names={cid:r['original_id'] for cid,r in expected.items()}
    else:names={r['generated_member']:r['original_member'] for r in read(case/'comparison/member_comparison.json')}
    comparisons=[]
    original_root=case/'reference-only/original-inputs'
    if (original_root/'scene.json').exists():
        old=read(original_root/'config.json')['execution']['member_metrics']
        original={t['id']:old for t in read(original_root/'scene.json')['tasks']}
    else:
        original={}
        for p in original_root.iterdir():
            if p.is_dir() and (p/'scene.json').exists():original[read(p/'scene.json')['tasks'][0]['id']]=read(p/'config.json')['execution']['member_metrics']
    for task in projected['tasks']:
        actual=[]
        for m in task['member_metrics']:
            n=deepcopy(m);n['artifact']=names[n['artifact']];actual.append(n)
        same=actual==original[task['task_id']]
        if not same:raise AssertionError('Metric values/order mismatch for '+task['task_id'])
        comparisons.append(dict(task_id=task['task_id'],metrics=len(actual),same_values_units_sources_selectors_and_order=same))
    # Check the private fixture has not been modified by preparation or checks.
    root=case.parent;manifest=read(root/'file_hashes.json')
    checked=0
    for name,h in manifest.items():
        if Path(name).parts[0] == case.name:
            if hashlib.sha256((root/name).read_bytes()).hexdigest()!=h:raise AssertionError('Frozen case changed')
            checked+=1
    if checked == 0:raise AssertionError('No frozen case files checked')
    summary=dict(status='passed',case=str(case),tasks=len(comparisons),assignments=len(projected['assignments']),
        owl_replay=owl_check,allocation_audit=audit,comparison=comparisons,role_bindings=len(members),
        deferred_relay_rows=deferred,frozen_case_files_checked=checked,original_member_ids_used_for_allocation=False,
        fields='direct values, exact/default selectors, units, source refs, and original row order',
        full_planning='not_run',communication='not_adapted_B2',capacity='not_changed',numerical_estimation='not_run')
    write_bundle(output,{'equipment_metrics.json':dumps(doc),'member_bindings.json':dumps(members),
        'context.json':dumps(ctx),'projection.json':dumps(projected),'verification.json':dumps(audit),'comparison.json':dumps(summary)})
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True)
    a=p.parse_args();print(dumps(run(a.case,a.output_dir)))
if __name__=='__main__':main()

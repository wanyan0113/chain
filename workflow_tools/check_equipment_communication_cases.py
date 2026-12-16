"""Prepare frozen-case declarations; the production mapper never reads answers."""
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import argparse,json,hashlib
from task_flow.physical_candidates import verify as verify_candidates
from task_flow.equipment_communication import prepare
from task_flow.equipment_communication_verify import verify
from task_flow.transport_services import generate,verify as verify_services
from fdna.workflow_common import dumps,write_bundle


def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def run(case,out):
    case=Path(case).resolve();out=Path(out).resolve()
    if out.exists():raise ValueError('Use a fresh comparison output')
    raw=read(case/'input/equipment_input.json');evidence=read(case/'evidence/inference.json')
    registry={r['id']:dict(physical_id=r['physical_id'],scope=r['role']) for r in evidence['role_entries']}
    service_rules=[]
    if (case/'input/activity_and_relay_metrics.json').exists():
        service_rules=[dict(id='declared-forwarding-fixture-v1',entailed_type='urn:partial-equipment-attributes:v1:ForwardingDevice',scope='forwarding',
            attribute_fields={'source_capability':'forwarding_source_capability','target_types':'forwarding_target_types'},source_refs=['synthetic-role-free-fixture-v1'])]
    with patch('design.knowledge.ROOT',case),patch('design.knowledge.KNOWLEDGE_ROOT',case/'knowledge'):
        owl=verify_candidates(evidence)
        services,service_bindings,service_trace=generate(raw,evidence,service_rules)
        service_check=verify_services(raw,evidence,service_rules,services,service_bindings,service_trace)
    registry.update(service_bindings)
    # Preparing a fixture is explicitly separate from production mapping.
    # Original row IDs are converted to equipment/scope declarations here only.
    original=case/'reference-only/original-inputs'
    paths=[original] if (original/'scene.json').exists() else sorted(p for p in original.iterdir() if p.is_dir())
    task_rows=[];original_tasks={};expected_names={}
    answer=read(case/'reference-only/expected_members.json')
    if isinstance(answer,dict):expected_names={cid:r['original_id'] for cid,r in answer.items()}
    else:
        pairs={(r['physical_id'],r['kind']):r['original_member'] for r in read(case/'comparison/member_comparison.json')}
        for name,binding in registry.items():expected_names[name]=pairs[binding['physical_id'],{'insight':'R','coordination':'D','manifestation':'A','forwarding':'C'}[binding['scope']]]
    by_task={}
    for path in paths:
        scene=read(path/'scene.json');execution=read(path/'config.json')['execution']
        by_old={a['id']:a for a in scene['artifacts']}
        known={value for value in expected_names.values()}
        def endpoint(name):
            a=by_old[name];scope='forwarding' if a['attributes'].get('source_role')=='C' else a['role']
            return dict(physical_id=a['attributes']['physical_id'],scope=scope)
        links=[]
        for row in scene['links']:
            if row['from'] in known and row['to'] in known:
                copy=deepcopy(row);copy.update({'from':endpoint(row['from']),'to':endpoint(row['to'])});links.append(copy)
        routing=deepcopy(execution['routing'])
        for route in routing['routes']:
            route['from']=endpoint(route['from']);route['to']=endpoint(route['to'])
            for p in route['paths']:p['via']=[endpoint(n) for n in p['via']]
        relay=deepcopy(execution['relay_metrics'])
        for row in relay:row['artifact']=endpoint(row['artifact'])
        for task in scene['tasks']:
            item=dict(task_id=task['id'],links=deepcopy(links),routing=deepcopy(routing),relay_metrics=deepcopy(relay))
            for key in ('local_handoffs','declared_routes_only'):
                if key in execution:
                    item[key]=deepcopy(execution[key])
                    if key=='local_handoffs':
                        for row in item[key]:row['artifact']=endpoint(row['artifact'])
            by_task[task['id']]=item
            expected=dict(task_id=task['id'],links=[r for r in scene['links'] if r['from'] in known and r['to'] in known],routing=execution['routing'],relay_metrics=execution['relay_metrics'])
            for key in ('local_handoffs','declared_routes_only'):
                if key in execution:expected[key]=execution[key]
            original_tasks[task['id']]=expected
    task_rows=[by_task[t['id']] for t in raw['tasks']]
    document=dict(format_version='equipment-communication-1.0',tasks=task_rows,source_refs=['frozen-case-communication-projection'])
    ctx=dict(equipment_ids=[e['id'] for e in raw['equipment']],members=registry,relay_members=list(service_bindings),
        task_ids=[t['id'] for t in raw['tasks']],cost_unit=read(paths[0]/'scene.json')['policies']['cost_unit'])
    result=prepare(document,**ctx);audit=verify(result,document,**ctx)
    def restore(value):
        if isinstance(value,str):return expected_names.get(value,value)
        if isinstance(value,list):return [restore(v) for v in value]
        if isinstance(value,dict):return {k:restore(v) for k,v in value.items()}
        return value
    comparisons=[]
    for task in result['tasks']:
        expected=original_tasks[task['task_id']]
        if restore(task)!=expected:raise AssertionError('Communication mismatch '+task['task_id'])
        comparisons.append(dict(task_id=task['task_id'],links=len(task['links']),routes=len(task['routing']['routes']),
            empty_routes=sum(not r['paths'] for r in task['routing']['routes']),relay_metrics=len(task['relay_metrics']),same=True))
    manifest=read(case.parent/'file_hashes.json');checked=0
    for name,h in manifest.items():
        if Path(name).parts[0]==case.name:
            if hashlib.sha256((case.parent/name).read_bytes()).hexdigest()!=h:raise AssertionError('Frozen case changed')
            checked+=1
    if not checked:raise AssertionError('No frozen files checked')
    summary=dict(status='passed',case=str(case),tasks=len(comparisons),comparison=comparisons,owl=owl,transport=service_check,
        links=sum(c['links'] for c in comparisons),routes=sum(c['routes'] for c in comparisons),
        empty_routes=sum(c['empty_routes'] for c in comparisons),relay_metrics=sum(c['relay_metrics'] for c in comparisons),
        new_allocation_uses_original_member_ids=False,frozen_files_unchanged=checked,full_planning='not_run',numeric_derivation='not_run')
    write_bundle(out,{'equipment_communication.json':dumps(document),'context.json':dumps(ctx),'projection.json':dumps(result),
        'verification.json':dumps(audit),'comparison.json':dumps(summary),'transport_services.json':dumps(services)})
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',type=Path,required=True);p.add_argument('--output-dir',type=Path,required=True)
    a=p.parse_args();summary=run(a.case,a.output_dir);print(dumps({k:v for k,v in summary.items() if k!='comparison'}))
if __name__=='__main__':main()

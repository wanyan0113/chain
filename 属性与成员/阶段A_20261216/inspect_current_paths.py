"""Development-only phase-A inspection. No planner/optimizer or production edits."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import json,hashlib,ast
from copy import deepcopy
from collections import Counter
from unittest.mock import patch
from design.owl_scene import scene_uri
from design.vocabulary import KW
from design.plans import resource_conflicts
from fdna.structure import digest
from task_flow.physical_candidates import infer,verify as verify_candidates,candidate_id
from task_flow.planning_input import run,verify,compile_members
from task_flow.flat_native_input import validate as validate_flat
from task_flow.team_execution import metric,validate_config
from workflow_tools.property_case_common import load_source

OUT=Path(__file__).resolve().parent
BASE=OUT.parent/'案例准备_20261216'
SMALL=BASE/'三任务十五装备';LARGE=BASE/'十五任务六十装备'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def write(name,v):
    (OUT/name).write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def local(case):
    from contextlib import ExitStack
    stack=ExitStack();stack.enter_context(patch('design.knowledge.ROOT',case));stack.enter_context(patch('design.knowledge.KNOWLEDGE_ROOT',case/'knowledge'));return stack
def fail(call):
    try:call()
    except (ValueError,KeyError) as e:return dict(type=type(e).__name__,message=str(e))
    raise AssertionError('Expected rejection did not occur')
def facts(r):
    return {(e['physical_id'],e['role']):tuple(e['proven_capabilities']) for e in r['role_entries']}

def main():
    production=['task_flow/planning_input.py','task_flow/flat_native_input.py','task_flow/physical_candidates.py','task_flow/physical_chains.py','task_flow/physical_optimization.py','task_flow/team_execution.py','task_flow/team_execution.schema.json','task_flow/team_verify.py','task_flow/primary_standby.py','task_flow/capacity_execution.py','design/plans.py','design/sequences.py','design/fact_mapping.py','design/knowledge.py','excel_entry/physical_candidates_lab.py']
    original_sources=[]
    for case in (SMALL,LARGE):
        ref=read(case/'reference-only/original_hashes.json')
        for n,h in ref['files'].items():
            p=ROOT/ref['root']/n;assert sha(p)==h;original_sources.append((p,h))
    hashes={name:sha(ROOT/name) for name in production}
    functions={}
    for name in production:
        if name.endswith('.py'):
            tree=ast.parse((ROOT/name).read_text(encoding='utf-8-sig'))
            functions[name]=[dict(name=n.name,line=n.lineno) for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef))]
    write('source_inventory.json',dict(hashes=hashes,definitions=functions,original_input_files_checked=len(original_sources)))

    print('Small: actual production unified preview and independent value oracle',flush=True)
    payload=read(SMALL/'input/planning_request.json');payload['operation']='preview'
    with local(SMALL):r=run(payload);audit=verify(r)
    assert audit['status']=='passed'
    compiled=r['engine_report']['compiled_input'];data=payload['data'];oracle=read(SMALL/'reference-only/expected_members.json')
    original=load_source(SMALL/'reference-only/original-inputs')
    originals={a['id']:a for a in original['scene']['artifacts']}
    generated={a['id']:a for a in compiled['scene']['artifacts']}
    assert set(generated)==set(oracle)
    attributes=0
    for cid,orig in oracle.items():
        g=generated[cid];a=originals[orig['original_id']]
        assert g['attributes']['physical_id']==a['attributes']['physical_id'] and g['available']==a['available']
        for field in data['attribute_projections'][g['role']]['fields']:
            assert g['attributes'][field]==a['attributes'][field];attributes+=1
    def normalized_metric(row):
        q=deepcopy(row);q['artifact']=oracle[row['artifact']]['original_id'];return q
    actual_metrics=[normalized_metric(m) for m in compiled['config']['execution']['member_metrics']]
    expected_metrics=[m for m in original['config']['execution']['member_metrics'] if m['artifact'] in {x['original_id'] for x in oracle.values()}]
    assert actual_metrics==expected_metrics
    actual_links=[]
    for row in compiled['scene']['links']:
        q=deepcopy(row);q['from']=oracle[q['from']]['original_id'];q['to']=oracle[q['to']]['original_id'];actual_links.append(q)
    expected_links=[x for x in original['scene']['links'] if x['from'] in {a['original_id'] for a in oracle.values()} and x['to'] in {a['original_id'] for a in oracle.values()}]
    assert actual_links==expected_links
    unknown=deepcopy(data);unknown['physical_input']['equipment'][0]['attributes']['unused_extension_note']='not-an-input-to-capability-rules'
    # Validation establishes that an unused extension is not a schema-wide failure.
    validate_flat(unknown)
    owners=[a['id'] for a in generated.values() if a['attributes']['physical_id']=='physical-33']
    overlapping=[dict(plan=dict(resource_usage=[dict(artifact=n,start_s=0,end_s=2,capacity=1,inventory=0)])) for n in owners]
    conflicts=resource_conflicts(overlapping,compiled['scene']);assert any(x['code']=='PHYSICAL_CAPACITY' for x in conflicts)
    write('small_production_preview.json',r)
    write('small_production_audit.json',audit)
    small=dict(status='passed',actual_unified_entry=True,operation='preview',equipment=15,generated_members=len(generated),attribute_values_compared=attributes,metrics_compared=len(actual_metrics),links_compared=len(actual_links),original_inactive_placeholders=3,unused_extension_validation='accepted',shared_capacity_conflict='detected',independent_oracle='direct comparison against frozen original records; does not call production compiler to produce expected values',caveat='production verify itself recompiles with shared compile_input; oracle here is development evidence only',full_planning='not_run')

    print('Metric selectors: exact/default/missing/ambiguous and current error timing',flush=True)
    cfg=deepcopy(compiled['config']);base=deepcopy(cfg['execution']['member_metrics'][0]);cid=base['artifact'];activity=base['activity']
    cfg['execution']['member_metrics']=[base,dict(deepcopy(base),capabilities=['urn:phase-a:selector'],duration_s=base['duration_s']+1)]
    stage=dict(activity=activity,required_capabilities=['urn:phase-a:selector'])
    exact=metric(cfg,stage,cid,include_accuracy=True);assert exact['duration_s']==base['duration_s']+1
    stage2=dict(activity=activity,required_capabilities=['urn:phase-a:other'])
    default=metric(cfg,stage2,cid,include_accuracy=True);assert default['duration_s']==base['duration_s']
    cfg['execution']['member_metrics']=[]
    missing=fail(lambda:metric(cfg,stage,cid,include_accuracy=True))
    cfg['execution']['member_metrics']=[base,deepcopy(base)]
    duplicate=fail(lambda:validate_config(cfg))
    ambiguous=fail(lambda:metric(cfg,stage2,cid,include_accuracy=True))
    selector=dict(exact_precedes_default=True,default_allowed_without_exact=True,missing=missing,duplicate_validation=duplicate,ambiguous_low_level_lookup=ambiguous,missing_metric_timing='flat preview compilation does not check every planned stage coverage; lookup later fails, and complete-empty list fails execution schema earlier',no_result_reuse=True)

    print('Large: original declared-member compile versus current flat route restriction',flush=True)
    raw=read(LARGE/'input/equipment_input.json');src=load_source(LARGE/'reference-only/original-inputs/T1')
    declared=dict(format_version='declared-members-input-1.0',equipment=[dict(id=e['id'],available=e['available'],source_refs=e['source_refs']) for e in raw['equipment']],**{k:src[k] for k in ('jobs','scene','mapping','config')},max_network_nodes=100000,max_reference_combinations=100000,metrics=None)
    original_compiled=compile_members(declared)
    assert original_compiled['scene']==src['scene']
    proposed=deepcopy(data)
    proposed.update(physical_input=raw,config=src['config'],jobs=src['jobs'],mapping=src['mapping'],scene={k:deepcopy(v) for k,v in src['scene'].items() if k not in ('artifacts','knowledge','tasks','ontology_relations')},task_starts={t['id']:0 for t in raw['tasks']})
    rejection=fail(lambda:validate_flat(proposed))
    assert '直连' in rejection['message'],rejection
    with local(LARGE):
        preview=run(dict(format_version='planning-input-1.0',input_mode='equipment_only',operation='preview',data=raw))
    assert preview['verification']['status']=='passed'
    assert len(preview['engine_report']['role_entries'])==76
    write('large_production_capability_preview.json',preview)
    base_facts=facts(preview['engine_report'])
    renamed=deepcopy(raw);rename={e['id']:'phase-a-equipment-'+str(i) for i,e in enumerate(raw['equipment'])}
    for e in renamed['equipment']:e['id']=rename[e['id']]
    with local(LARGE):
        fresh=infer(renamed);rename_audit=verify_candidates(fresh)
    assert facts(fresh)=={(rename[pid],role):v for (pid,role),v in base_facts.items()}
    original_types=preview['engine_report']['owl_reasoning']['types'];new_types=fresh['owl_reasoning']['types']
    for pid,n in rename.items():
        assert ('urn:partial-equipment-attributes:v1:ForwardingDevice' in original_types.get(str(scene_uri('artifact',pid)),[]))==('urn:partial-equipment-attributes:v1:ForwardingDevice' in new_types.get(str(scene_uri('artifact',n)),[]))
    write('large_renamed_replay_audit.json',rename_audit)
    generated_large=read(LARGE/'generated/members.json')
    scope_by_kind={'R':'sensor','D':'processor','A':'effector','C':'forwarding'}
    valid={(a['physical_id'],scope_by_kind[a['kind']]) for a in generated_large}
    metrics=read(LARGE/'input/activity_and_relay_metrics.json');routes=read(LARGE/'input/allowed_routes.json')
    assert all((m['physical_uid'],m['functional_scope']) in valid for m in metrics)
    path_nodes=[]
    for route in routes:
        path_nodes.extend([route['from_endpoint'],route['to_endpoint']])
        for path in route['allowed_paths']:path_nodes.extend(path['via'])
    assert all((n['physical_uid'],n['functional_scope']) in valid for n in path_nodes)
    # Inspect declarations only. Do not expand paths or implement B2.
    codes=src['scene']['policies']['multi_role_capacity']['role_codes']
    new_ids={a['id'] for a in generated_large}
    stale=sorted(set(codes)-new_ids);assert len(stale)==88
    ids={a['id'] for a in src['scene']['artifacts']}
    task_stats=[]
    for taskdir in sorted((LARGE/'reference-only/original-inputs').iterdir()):
        if not taskdir.is_dir():continue
        scene=read(taskdir/'scene.json');execution=read(taskdir/'config.json')['execution']
        task_stats.append(dict(task=taskdir.name,member_metrics=len(execution['member_metrics']),relay_metrics=len(execution['relay_metrics']),routes=len(execution['routing']['routes']),empty_routes=sum(not r['paths'] for r in execution['routing']['routes']),local_handoffs=len(execution.get('local_handoffs',[])),resource_groups=len(scene['resource_groups']),capacity_role_codes=len(scene['policies']['multi_role_capacity']['role_codes'])))
    large=dict(status='inspected_not_integrated',original_declared_member_compile='passed',capability_only_production_preview='passed',generated_RDA_members=76,experimental_transport_services=12,transport_production_planning_adapter='not_implemented',current_flat_native_rejection=rejection,activity_and_relay_rows=len(metrics),metric_categories=dict(Counter(m['metric_category'] for m in metrics)),task_scopes=len({m['task_identity'] for m in metrics}),equipment_scope_endpoints_resolve='all in generated semantic identity set; diagnostic only',allowed_route_rows=len(routes),empty_allowed_route_rows=sum(not r['allowed_paths'] for r in routes),local_handoffs_preserved_in_originals=sum(r['local_handoffs'] for r in task_stats),stable_interface_identity='not found in current production contract or either fixture; functional_scope is not an independent interface id',original_role_code_keys_need_remap=len(stale),task_rows=task_stats,renamed_60_equipment_OWL='passed; RDA facts and forwarding classifications preserved',production_new_task_adapter='not_run_not_implemented',known_fixture_loss='allowed_routes projection excludes local_handoffs, control-link evidence and interface identities; originals retain existing facts',full_planning='not_run')
    checks={}
    for case in (SMALL,LARGE):
        before=read(case/'file_hashes.json') if (case/'file_hashes.json').exists() else None
        refs=read(case/'reference-only/original_hashes.json')
        checks[case.name]=all(sha(ROOT/refs['root']/n)==h for n,h in refs['files'].items())
    assert all(checks.values())
    assert hashes=={n:sha(ROOT/n) for n in production}
    result=dict(phase='A',production_code_changed=False,formal_15_task_run=False,small=small,metric_selectors=selector,large=large,production_source_hashes_unchanged=True,original_inputs_unchanged=checks,full_planning='not_run',performance='not_measured_not_an_optimization_acceptance')
    write('inspection_results.json',result)
    print(json.dumps(dict(small=small,large_summary={k:v for k,v in large.items() if k!='task_rows'},production_unchanged=True),ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()

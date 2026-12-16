"""Explicit experiment preprocessor: infer selected equipment, retain other members.

This is not a new production planning-input mode. Human-readable member names
are publication aliases applied only after independently replayed OWL inference.
Neither aliases nor withheld expected answers are inputs to the reasoner.
"""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from fdna.workflow_common import dumps
from task_flow.physical_candidates import infer,verify,physical_scene
from design.knowledge import knowledge_outputs
from design.vocabulary import KW
from task_flow.contracts import require

def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(dumps(value),encoding='utf-8')
def caps(report,pid):
    from design.owl_scene import scene_uri
    return sorted({o for s,p,o in report['owl_reasoning']['facts'] if s==str(scene_uri('artifact',pid)) and p==str(KW.hasCapability)})

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--experiment',type=Path,required=True)
    args=parser.parse_args();spec=read(args.experiment);baseline=read(ROOT/spec['baseline_config'])
    out=ROOT/spec['experiment_directory'];require(not out.exists(),'Use a new experiment directory')
    source=ROOT/baseline['inputs'];tasks=baseline['tasks'];scenes={t:read(source/t/'scene.json') for t in tasks}
    first=scenes[tasks[0]];selected=set(spec['selected_equipment']);original={a['id']:a for a in first['artifacts']}
    selected_rows=[a for a in first['artifacts'] if a['attributes']['physical_id'] in selected]
    require(set(a['attributes']['physical_id'] for a in selected_rows)==selected,'Unknown selected equipment')
    require(all(a['attributes']['source_role'] in ('R','D','A') for a in selected_rows),'Relay intake is outside this experimental protocol')
    hashes={str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for t in tasks for p in (source/t).glob('*.json')}
    hashes.update({str(p.relative_to(ROOT)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in [ROOT/'arcane_ontology.ttl',ROOT/'knowledge/formation-moonwell-v1.ttl']})
    out.mkdir(parents=True)
    for t in tasks:shutil.copytree(source/t,out/'original-backup'/t)
    knowledge=deepcopy(first['knowledge']);knowledge['ontology_files'].append(spec['ontology_file']);knowledge['fact_mappings_file']=spec['fact_mappings_file']
    raw=dict(format_version='physical-candidate-input-1.0',knowledge=knowledge,
        tasks=[{k:deepcopy(v) for k,v in scenes[t]['tasks'][0].items() if k!='start_s'} for t in tasks],equipment=[],source_refs=['partial-equipment-attributes-experiment'])
    aliases={};expected={};projections={}
    for pid in sorted(selected):
        rows=[a for a in selected_rows if a['attributes']['physical_id']==pid];firstrow=rows[0]
        attrs=deepcopy(spec['selected_equipment'][pid]);public_keys={'physical_id','source_role'}
        for row in rows:
            role=row['role'];prefix=spec['field_prefixes'][role];cap=spec['capabilities'][role]
            aliases.setdefault(pid,{})[cap]=row['id']
            expected.setdefault(pid,[]).append(cap)
            projection=projections.setdefault(role,{})
            for name,value in row['attributes'].items():
                if name in public_keys:continue
                qualified=prefix+'_'+name;attrs[qualified]=deepcopy(value);projection[name]=qualified
        raw['equipment'].append(dict(id=pid,attributes=attrs,**{k:deepcopy(firstrow[k]) for k in
            ('available','capacity','consumable','inventory','cooldown_s','source_refs','blocking_issue_ids')}))
    # Runtime artifacts below do not include the withheld expected-capability file.
    write(out/'input/physical_input.json',raw)
    write(out/'input/publication_aliases.json',dict(semantics='names only, applied after OWL; never capability premises',aliases=aliases))
    write(out/'input/business_projections.json',projections)
    write(out/'reference-only/expected_capabilities.json',expected)
    write(out/'reference-only/original_hashes.json',hashes)
    print('Inferring capabilities from three neutral equipment records',flush=True)
    evidence=infer(read(out/'input/physical_input.json'));audit=verify(evidence)
    require(audit['status']=='passed','Independent physical OWL replay failed')
    write(out/'inference/report.json',evidence);write(out/'inference/verification.json',audit)
    for name,value in knowledge_outputs(physical_scene(raw),evidence).items():
        (out/'inference'/name).write_text(value,encoding='utf-8')
    inference_rows=[]
    for pid in sorted(selected):
        actual=caps(evidence,pid)
        require(actual==sorted(expected[pid]),'Capability comparison differs for '+pid)
        inference_rows.append(dict(physical_id=pid,actual_capabilities=actual,expected_capabilities=sorted(expected[pid]),same=True))
    # Negative controls run the reasoner again with unchanged publication aliases.
    controls=[]
    for index,control in enumerate(spec['negative_controls']):
        probe=deepcopy(raw);unit=next(e for e in probe['equipment'] if e['id']==control['equipment'])
        unit['attributes'][control['field']]=control['replacement']
        result=infer(probe);check=verify(result);actual=caps(result,control['equipment'])
        require(control['must_lose'] not in actual and check['status']=='passed','Attribute-negative control failed')
        write(out/f'negative-controls/{index+1}/input.json',probe);write(out/f'negative-controls/{index+1}/report.json',result)
        write(out/f'negative-controls/{index+1}/verification.json',check)
        controls.append(dict(**control,actual_capabilities=actual,status='passed',publication_aliases_unchanged=True))
    # Only the proven entries can publish a member, even if a name was reserved.
    generated={}
    for entry in evidence['role_entries']:
        pid=entry['physical_id'];role=entry['role'];proven=entry['proven_capabilities']
        require(len(proven)==1 and proven[0] in aliases[pid],'Unsupported capability/name binding')
        name=aliases[pid][proven[0]];unit=next(u for u in raw['equipment'] if u['id']==pid)
        attrs={k:deepcopy(unit['attributes'][field]) for k,field in projections[role].items()}
        attrs.update(physical_id=pid,source_role={'insight':'R','coordination':'D','manifestation':'A'}[role])
        # Keep the appropriate input facts on the published member so native
        # HermiT verification independently proves the same capability from them.
        prefix=spec['field_prefixes'][role]
        attrs.update({k:deepcopy(v) for k,v in unit['attributes'].items() if k.startswith(prefix+'_') and k not in projections[role].values()})
        generated[name]=dict(id=name,role=role,ontology_types=[str(KW.Artifact)],attributes=attrs,metrics=None,
            **{k:deepcopy(unit[k]) for k in ('available','capacity','consumable','inventory','cooldown_s','source_refs','blocking_issue_ids')})
    require(set(generated)=={a['id'] for a in selected_rows},'Generated member set differs')
    for t in tasks:
        target=out/'native-inputs'/t;shutil.copytree(source/t,target)
        scene=scenes[t];require(all(a==original[a['id']] for a in scene['artifacts']),'Task member attributes differ before intake')
        scene['artifacts']=[deepcopy(generated[a['id']]) if a['id'] in generated else a for a in scene['artifacts']]
        scene['knowledge']=deepcopy(knowledge)
        write(target/'scene.json',scene)
        for filename in ['catalog.json','config.json','jobs.json','mapping.json','request.json']:
            require((source/t/filename).read_bytes()==(target/filename).read_bytes(),'Unexpected settings change')
    rules=read(ROOT/baseline['rules']);rules['id']=spec['experiment_id'];rules['scope']['input_scope']=spec['input_scope']
    rules['approval']=dict(status='approved_assumption',reviewed_by='user_requested_partial_equipment_comparison',date='2026-12-16',
        basis=spec['downstream_assumptions'],source_refs=['current_user_request_partial_equipment_rerun'])
    write(out/'analysis_rules.json',rules)
    config=deepcopy(baseline);config.update(experiment_id=spec['experiment_id'],input_scope=spec['input_scope'],
        inputs=(out/'native-inputs').relative_to(ROOT).as_posix(),rules=(out/'analysis_rules.json').relative_to(ROOT).as_posix(),run_directory=spec['run_directory'])
    write(out/'controller.json',config)
    require(all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in hashes.items()),'Original input or ontology changed')
    summary=dict(status='prepared_with_fresh_OWL_and_independent_replay',selected_equipment=sorted(selected),
        inferred_member_count=len(generated),retained_member_count=len(original)-len(generated),input_equipment_has_roles=False,
        input_equipment_has_member_ids=False,production_code_changed=False,
        compatibility_names='Original names applied only after capability inference to retain communication/metric references; not OWL premises.',
        supplement_origin=spec['supplement_origin'],new_protocol=spec['ontology_file'],capability_comparison=inference_rows,
        negative_controls=controls,original_hashes_unchanged=True,controller=str(out/'controller.json'),run_directory=spec['run_directory'],
        full_pipeline='not_run_yet',figure2_reuse='not_determined_until_selected_network_comparison')
    write(out/'preparation_summary.json',summary)
    print(dumps(summary),flush=True)
if __name__=='__main__':main()

"""Prepare a new scoped experiment from public equipment input and prior settings.

Only isolated copies are made. Native inputs are exported by the public checked
exporter, not reconstructed from historical member answers.
"""
import argparse
from copy import deepcopy
from pathlib import Path
import hashlib,json,shutil
from datetime import datetime
from fdna.workflow_common import dumps
from fdna.formation_source import file_hash
from task_flow.task_scoped_export import prepare_native

ROOT=Path(__file__).resolve().parents[1]


def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))


def prepare(source,case,baseline,output,run_directory,input_scope,basis):
    output=Path(output).resolve();case=Path(case).resolve()
    if output.exists() or not output.is_relative_to(ROOT/'generated'):raise ValueError('Use a fresh generated experiment directory')
    payload=read(source);payload['operation']='preview';raw=payload['data']['physical_input']
    if file_hash(case/'arcane_ontology.ttl')!=file_hash(ROOT/'arcane_ontology.ttl'):raise ValueError('Base ontology differs; no implicit replacement')
    knowledge=raw['knowledge'];names=[*knowledge['ontology_files'],knowledge['fact_mappings_file']]
    content={name:file_hash(case/'knowledge'/name) for name in names}
    namespace='experiments/equipment-intake-'+hashlib.sha256(dumps(content).encode()).hexdigest()[:16]
    for name in names:
        original=(case/'knowledge'/name).resolve()
        if not original.is_relative_to(case/'knowledge'):raise ValueError('Knowledge name escapes case')
        dest=ROOT/'knowledge'/namespace/name;dest.parent.mkdir(parents=True,exist_ok=True)
        if dest.exists():
            if file_hash(dest)!=content[name]:raise ValueError('Private knowledge destination changed')
        else:shutil.copy2(original,dest)
    knowledge['ontology_files']=[namespace+'/'+name for name in knowledge['ontology_files']]
    knowledge['fact_mappings_file']=namespace+'/'+knowledge['fact_mappings_file']
    # No monkeypatch of knowledge roots; the normal production entry reads
    # project-relative, content-checked isolated knowledge like any other input.
    print('Fresh public equipment inference and native input export',flush=True)
    native=output/'native-inputs';result,audit,export=prepare_native(payload,native,parallel_reasoning=True)
    config=read(baseline)
    # Per-task native budgets are authoritative. Do not carry an unrelated
    # example's duplicate assertion into newly generated controller settings.
    config.pop('candidate_cap',None)
    if set(config['tasks'])!=set(export['tasks']):raise ValueError('Baseline task set differs; separate experiment design required')
    rules=read(ROOT/config['rules'])
    if set(rules['scope']['tasks'])!={t['id'] for t in raw['tasks']}:raise ValueError('Analysis task approval differs')
    rules['id']=input_scope
    rules['scope']['input_scope']=input_scope
    rules['approval']=dict(status='approved_assumption',reviewed_by='user_authorized_stage_D_existing_case_comparison',
        date=datetime.now().astimezone().date().isoformat(),basis=basis,
        source_refs=['user_request_continue_stage_D','prior_analysis_protocol:'+config['rules']])
    (output/'analysis_rules.json').write_text(dumps(rules),encoding='utf-8')
    config.update(experiment_id=input_scope,input_scope=input_scope,inputs=native.relative_to(ROOT).as_posix(),
        rules=(output/'analysis_rules.json').relative_to(ROOT).as_posix(),run_directory=run_directory)
    (output/'controller.json').write_text(dumps(config),encoding='utf-8')
    summary=dict(status='prepared',public_entry_verification=audit['status'],native_export=export,
        original_source_sha256=file_hash(source),private_knowledge_namespace=namespace,private_knowledge_hashes=content,
        raw_member_numbers_required=False,controller=(output/'controller.json').relative_to(ROOT).as_posix(),
        synthetic_attributes=True,empirical_validation=False,run_directory=run_directory,full_pipeline='not_run_yet')
    (output/'preparation.json').write_text(dumps(summary),encoding='utf-8')
    print(dumps(summary),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('source','case','baseline','output'):p.add_argument('--'+name,type=Path,required=True)
    for name in ('run-directory','input-scope','basis'):p.add_argument('--'+name,required=True)
    a=p.parse_args();prepare(a.source,a.case,a.baseline,a.output,a.run_directory,a.input_scope,a.basis)


if __name__=='__main__':main()

"""Production collection, joint selection and source-package exports.

Native generation and score acceptance use the existing real-OWL verifiers.
No formula, input file, candidate identity or capacity policy is changed here.
"""
from copy import deepcopy
from pathlib import Path
import hashlib
import shutil
import zipfile

from fdna.formation_source import parse, file_hash, require, load_bundle, capacity_binding, consumer_verification
from fdna.formation_publication import publish, inspect_archive
from fdna.workflow_common import dumps, write_bundle


def shared_scene(scenes,mappings,budget):
    """Preserve per-task mappings; only communication direction is joint input."""
    require(scenes and len(scenes)==len(mappings),'empty/mismatched scene batch')
    scene=deepcopy(scenes[0]);scene['tasks']=[];scene['contexts']=[];links={}
    for doc,mapping in zip(scenes,mappings):
        variable={'tasks','contexts','links'}
        require({k:v for k,v in doc.items() if k not in variable}=={k:v for k,v in scenes[0].items() if k not in variable},
                'task inputs disagree on shared resource scene')
        # Catalog/mapping identities legitimately differ between tasks. They have
        # already been checked in each native stage and are not optimizer inputs.
        require(mapping['communication_model']==mappings[0]['communication_model'],'communication direction differs')
        scene['tasks'].extend(doc['tasks']);scene['contexts'].extend(doc.get('contexts',[]))
        for link in doc['links']:
            key=link['from'],link['to']
            require(key not in links or links[key]==link,'conflicting task communication links')
            links[key]=link
    scene['links']=[links[k] for k in sorted(links)]
    require(len({t['id'] for t in scene['tasks']})==len(scene['tasks']),'duplicate merged task')
    require(type(budget) is int and 1<=budget<=1000000,'invalid joint search budget')
    return scene,dict(communication_model=mappings[0]['communication_model'])


class PublishedNativeVerifier:
    """Same-run byte-bound handoff; not authentication against the local owner.

    Publication damage blocks scoring. Absent or outdated acceptance falls back
    to full fresh verification. No inferred version compatibility or cross-run cache.
    """
    def __init__(self,native,*,consumer_output=None,_loaded_report=None,production_fast=False):
        self.production_fast=production_fast
        self.native=Path(native).resolve()
        self.consumer_output=Path(consumer_output).resolve() if consumer_output is not None else None
        self.records=[]
        self._loaded_report=_loaded_report

    def __call__(self,source):
        from task_flow.team_verify import verify_teams
        from task_flow.joint_identity import sha
        from workflow_tools.formation_runtime import VERSION
        from workflow_tools.run_formation_analysis import ROOT,code,environment
        from fdna.formation_publication import verify
        from fdna.formation_source import within
        revision=self.native.parent
        acceptance_path=revision/'acceptance.json'
        reason='no_committed_native_acceptance'
        if acceptance_path.is_file():
            acceptance=parse(acceptance_path.read_bytes())
            stage=acceptance['stage']
            require(stage.startswith('task/') and stage.endswith('/native') and len(stage.split('/'))==3,
                'not a native task acceptance')
            root=revision
            for _ in range(len(Path(acceptance['revision']).parts)):root=root.parent
            require(within(root,acceptance['revision'])==revision,'native revision identity differs')
            authority=root/'commit.json'
            if authority.is_file():
                commit=parse(authority.read_bytes());pointer=commit['stages'].get(stage)
                if pointer and pointer['revision']==acceptance['revision']:
                    require(acceptance['run_id']==commit['run_id'],'native run identity differs')
                    require(file_hash(revision/'publication_manifest.json')==pointer['publication_sha256'],
                        'native publication identity changed')
                    publication=verify(revision,['acceptance.json',*pointer['required']])
                    require(acceptance['signature']==pointer['signature'] and acceptance['required']==pointer['required']
                        and acceptance['warnings']==pointer['warnings'] and acceptance['status']==pointer['status'],
                        'native acceptance differs from committed authority')
                    require(self.native==revision/'payload','candidate report differs from published native report')
                    report_digest=publication['files']['payload/team_report.json']['sha256']
                    if self._loaded_report is None:
                        reference=parse((self.native/'team_report.json').read_bytes())
                    else:
                        reference, loaded_digest=self._loaded_report
                        require(loaded_digest==report_digest and source is not reference,
                            'loaded candidate report is not an independent copy of the published input')
                    require(source==reference,'candidate report differs from published native report')
                    require(source['input_hash']==sha(source['input_snapshot']),'native input snapshot differs')
                    signature=acceptance['signature']['inputs']
                    current=code('task_flow','design','adapters')
                    dependencies_match=(all(signature['code'].get(k)==v for k,v in current.items())
                        and bool(signature['files'])
                        and all(within(ROOT,k).is_file() and file_hash(within(ROOT,k))==v for k,v in signature['files'].items())
                        and signature['environment']==environment())
                    evidence=['payload/team_report.json','payload/summary.md']
                    for i in range(1,len(source['analyses'])+1):
                        evidence.extend('payload/analysis-%03d-'%i+n for n in
                            ('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl'))
                    check=source.get('independent_verification',{})
                    if self.production_fast:
                        require(signature['effective_config']['values'].get('mode')=='production_fast'
                                and check.get('status')=='skipped' and check.get('scope')=='production_fast_duplicate_replay',
                                'fast native policy differs')
                    eligible=(acceptance['format_version']==VERSION
                        and (self.consumer_output is None or self.consumer_output.is_relative_to(root/'stages'))
                        and acceptance['status'] in ('completed','completed_with_warnings')
                        and set(evidence)<=set(publication['required'])
                        and bool(source.get('knowledge',{}).get('files'))
                        and all(signature['files'].get(row['path'])==row['sha256'] for row in source['knowledge']['files'])
                        and (self.production_fast or check==dict(status='passed',scope='listed_plans_chains_and_networks_with_fresh_OWL_and_flow_replay',
                            search_coverage_certified=False,optimality='not_run'))
                        and bool(source['analyses'])
                        and all(a['owl_reasoning']['status']=='passed' and a['owl_reasoning']['engine']=='HermiT'
                            for a in source['analyses']))
                    if dependencies_match and eligible:
                        self.records.append(dict(mode='bound_fast_native_input' if self.production_fast else 'reused_committed_native_verification',stage=stage,
                            run_id=commit['run_id'],revision=pointer['revision'],
                            publication_sha256=pointer['publication_sha256'],
                            native_report_sha256=report_digest,
                            scope='publication and input binding only' if self.production_fast else 'fresh OWL and planning replay performed in native stage, not repeated in scoring'))
                        return deepcopy(check)
                    reason='native_dependencies_or_verifier_contract_changed'
        require(not self.production_fast,'fast scoring requires a current native publication: '+reason)
        self.records.append(dict(mode='fresh_verification',reason=reason))
        return verify_teams(source)


def _export_execution_view(chain, raw, scored):
    """Short-lived serialization projection of locally parsed, owned input.

    Nested values are borrowed for synchronous dumps only. Never return this
    projection from a public API or pass it to search/verification callbacks.
    The public execution_view continues to provide full copy isolation.
    """
    view=dict(chain)
    view.update(id=chain['candidate_id'],metrics=raw['metrics'],**scored)
    view['plan']=dict(chain['plan'])
    roles={s['role'] for s in chain['plan']['steps']}
    view['plan']['members']={r:sorted({m for s in chain['plan']['steps'] if s['role']==r for m in s['members']}) for r in roles}
    if 'execution' in chain:
        view['plan']['members']['relay']=sorted({n for m in chain['execution']['messages'] for n in m['route']['via']})
    return view


def score(native, output, *, reuse_native_verification=False,compact_json=False,mode='development'):
    skip_verification = mode == 'production_fast'
    require(not skip_verification or reuse_native_verification, 'fast scoring requires native publication')
    from task_flow.team_optimization import run_team_optimization, execution_view
    from task_flow.team_optimization_verify import verify_team_optimization
    report_path=Path(native)/'team_report.json'
    report_bytes=report_path.read_bytes()
    report_digest=hashlib.sha256(report_bytes).hexdigest()
    report=parse(report_bytes)
    del report_bytes
    require(report['input_snapshot']['config'].get('organization_mode')=='primary_standby',
            'first controller requires explicit primary-member scoring')
    # Optimization owns a deep copy. Keep the original parsed object private as
    # the equality reference for both source checks.
    verifier=PublishedNativeVerifier(native,consumer_output=output,
        _loaded_report=(report,report_digest), **({'production_fast':True} if skip_verification else {})) if reuse_native_verification else None
    from contextlib import nullcontext
    from task_flow.team_evaluation import paired_registry_checks
    require(mode in ('development','production','production_fast'),'invalid scoring mode')
    checks = paired_registry_checks() if mode == 'production' else nullcontext(lambda role: nullcontext())
    with checks as phase:
        with phase('generation'):
            result=run_team_optimization(report,source_verifier=verifier, **({'production_fast':True} if skip_verification else {}))
        with phase('verification'):
            audit=(verify_team_optimization(result, max_reference_combinations=1,source_verifier=verifier)
                   if not skip_verification else dict(status='skipped', scope='production_fast_duplicate_replay',
                   reason='optimization replay disabled by production fast mode'))
    require(audit['status']==('skipped' if skip_verification else 'passed') and 'evaluation' in result,'score verification failed')
    evaluation=result['evaluation']; raw=result['raw_metrics']
    pool=[_export_execution_view(c,raw[cid],evaluation['candidates'][cid]) for cid,c in report['candidates'].items()]
    require(pool and len(pool)==len({c['id'] for c in pool}),'empty or duplicate candidate pool')
    write_bundle(Path(output),{'candidates.json':dumps(pool,compact=compact_json),'evaluation.json':dumps(evaluation,compact=compact_json),
        'raw_metrics.json':dumps(raw,compact=compact_json),'member-metrics.json':dumps(result['registry']),
        'verification.json':dumps(audit),'source_binding.json':dumps(dict(
            native_report_sha256=file_hash(Path(native)/'team_report.json'),
            fresh_owl_verification=not verifier or all(r['mode']=='fresh_verification' for r in verifier.records),
            native_verification_handoff=verifier.records if verifier else [dict(mode='fresh_verification')],
            candidate_count=len(pool),candidate_search_complete=report['candidate_search_complete']))})


def joint(tasks, native_dirs, score_dirs, output, budget, *, resource_check='stateless', native_publications=None,
          search_strategy='depth_first', search_quantum=15000, search_time_budget=None,
          search_priority='score'):
    from task_flow.joint_network import optimize, network
    from task_flow.capacity_execution import reference_attachment, validate_policy, enabled
    from task_flow.capacity_ledger import evaluate, derive_demands
    from task_flow.capacity_reference import reconstruct, reference_evaluate
    from design.engine import network_conflicts
    scenes=[]; mappings=[]; groups=[]; source_rows=[]
    # Read only native snapshots/analyses one task at a time.
    for task,native,scored in zip(tasks,native_dirs,score_dirs):
        report_path=Path(native)/'team_report.json'
        report_hash=None
        if native_publications is not None and 'payload/joint_native_index.json' in native_publications[task]['required']:
            pointer=native_publications[task]
            manifest_path=Path(native).parent/'publication_manifest.json'
            raw=manifest_path.read_bytes()
            require(hashlib.sha256(raw).hexdigest()==pointer['publication_sha256'],'native index publication changed')
            manifest=parse(raw)['files']
            raw=(Path(native)/'joint_native_index.json').read_bytes()
            require(hashlib.sha256(raw).hexdigest()==manifest['payload/joint_native_index.json']['sha256'],'native index changed')
            index=parse(raw)
            report_hash=file_hash(report_path)
            require(index['task']==task and index['report_sha256']==report_hash==manifest['payload/team_report.json']['sha256'],
                'native index report binding differs')
            require(len(index['candidates'])==len(set(index['candidates'])),'duplicate indexed native candidate')
            report=index
        else:
            report=parse(report_path.read_bytes())
        snapshot=report['input_snapshot']; scene=snapshot['scene']
        require(len(scene['tasks'])==1 and scene['tasks'][0]['target']==task,'native target mismatch')
        require(not scene.get('dependencies'),'cross-task precedence collection not supported by first adapter')
        pool=parse((Path(scored)/'candidates.json').read_bytes())
        binding=parse((Path(scored)/'source_binding.json').read_bytes())
        require(binding['native_report_sha256']==(report_hash or file_hash(report_path)),'score source changed')
        require({c['id'] for c in pool}==set(report['candidates']),'scored pool coverage differs')
        source_rows.append(dict(target=task,candidate_count=len(pool),candidate_search_complete=report['candidate_search_complete']))
        scenes.append(deepcopy(scene)); mappings.append(snapshot['mapping']); groups.append(pool)
        del report
    scene,mapping=shared_scene(scenes,mappings,budget)
    if enabled(scene):validate_policy(scene)
    search_scene=deepcopy(scene)
    search_scene['policies']['max_network_search_nodes']=budget
    search_scene['policies']['joint_search_strategy']=search_strategy
    search_scene['policies']['joint_search_quantum']=search_quantum
    search_scene['policies']['joint_search_time_budget_seconds']=search_time_budget
    search_scene['policies']['joint_search_priority']=search_priority
    resource_diagnostics={}
    best,stats=optimize(groups,search_scene,mapping,resource_check=resource_check,
        resource_diagnostics=resource_diagnostics)
    require(best is not None,'no feasible joint network found within declared budget')
    _,chosen,value,_=best
    require(len(chosen)==len(tasks) and len({c['task'] for c in chosen})==len(tasks),'joint task coverage differs')
    require(not network_conflicts(chosen,scene),'selected network conflicts')
    if enabled(scene):
        works=[]
        for c in chosen:
            expected=reference_attachment(c['task'],c['plan']['steps'],c['execution'],scene)
            require(expected==c['execution']['capacity_ledger'],'selected capacity attachment changed')
            works.extend(expected['works'])
        config=scene['policies']['multi_role_capacity']
        demands=derive_demands(config['resources'],works,config['rules'])
        reference_demands=reconstruct(config['resources'],works,config['rules'])
        audit=evaluate(config['resources'],works,demands)
        reference=reference_evaluate(config['resources'],works,reference_demands)
        require(audit==reference and audit['feasible'],'independent joint capacity failed')
    else:
        from task_flow.joint_resources_verify import audit_legacy_resources
        audit=audit_legacy_resources(chosen,scene)
        require(audit['feasible'],'independent joint capacity failed')
    net=network(chosen,value,scene)
    for row,c in zip(source_rows,chosen):row['selected_joint_candidate_id']=c['id']
    write_bundle(Path(output),{'selected_network.json':dumps(dict(format_version='formation-multicap-selected-network-1.0' if enabled(scene) else 'formation-selected-network-1.0',
        targets=tasks,network=net,network_search=stats,joint_search_budget=budget,global_optimality='not_proven')),
        'selected_chains.json':dumps(dict(format_version='formation-multicap-selected-chains-1.0' if enabled(scene) else 'formation-selected-chains-1.0',chains={c['id']:c for c in chosen})),
        'resource_scene.json':dumps(scene),'search_config.json':dumps(dict(max_network_search_nodes=budget,
            resource_check=resource_check,resource_policy_unchanged=True,search_policies={k:search_scene['policies'][k] for k in
                ('max_network_search_nodes','max_network_combinations','network_search_method','article_table10') if k in search_scene['policies']})),
        'resource_check_diagnostics.json':dumps(resource_diagnostics),
        'capacity_audit.json':dumps(audit),'index.json':dumps(dict(targets=source_rows)),
        'verification.json':dumps(dict(status='passed',selected_task_coverage=True,
            capacity_reference_match=True,optimality_verified=False,network_search=stats))})
    return stats


def package(tasks, native_dirs, score_dirs, joint_dir, input_hashes, program_hashes, output, workspace, *, input_scope,
            native_run=None,listing_records=None,production_fast=False):
    output=Path(output); require(not output.exists(),'source package output must be new')
    output.mkdir(parents=True)
    required=[]
    def write(name,value):
        path=output/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(dumps(value),encoding='utf-8');required.append(name)
    for name in ('selected_network.json','selected_chains.json','resource_scene.json','capacity_audit.json','search_config.json'):
        dest=output/'joint'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(Path(joint_dir)/name,dest);required.append('joint/'+name)
    rows=parse((Path(joint_dir)/'index.json').read_bytes())['targets']
    for task,native,scored,row in zip(tasks,native_dirs,score_dirs,rows):
        require(row['target']==task,'package task index order changed')
        directory=output/task;directory.mkdir()
        # Current controller may list already accepted outputs without decoding
        # every candidate again; standalone calls retain the report path.
        from workflow_tools.formation_archive_inputs import archive_inputs,verify_archived_inputs
        selection=archive_inputs(native,task=task,run=native_run,consumer_output=output)
        names=selection.names
        if listing_records is not None:
            listing_records.append(dict(task=task,mode=selection.mode,outputs=list(names),
                publication_sha256=selection.publication_sha256,fallback_reason=selection.fallback_reason))
        with zipfile.ZipFile(directory/'evidence.zip','w',zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
            for name in names:archive.write(Path(native)/name,'feasibility/'+name)
            for name in ('evaluation.json','raw_metrics.json','member-metrics.json','verification.json','source_binding.json'):
                archive.write(Path(scored)/name,'score/'+name)
        entries=inspect_archive(directory/'evidence.zip')
        verify_archived_inputs(selection,entries)
        for name in names:require(entries['feasibility/'+name]['sha256']==file_hash(Path(native)/name),'native archive differs')
        write(task+'/storage_manifest.json',dict(original_entries=entries))
        required.append(task+'/evidence.zip')
        row['files']=dict(evidence=task+'/evidence.zip')
    write('index.json',dict(format_version='formation-multicap-index-1.0',targets=rows))
    write('input_hashes.json',input_hashes);write('program_hashes.json',program_hashes)
    require(isinstance(input_scope,str) and input_scope.strip(),'source package requires explicit input scope')
    write('input_scope.json',dict(id=input_scope,input_hashes_sha256=file_hash(output/'input_hashes.json')))
    write('integrity_report.json',dict(status='pending_current_consumer_recheck',
        scope='native generation and score verification bound by stage publications; package rechecked before consumption'))
    publish(output,required)
    selected_files={}
    def write_selected(name,value):
        data=dumps(value,compact=True).encode('utf-8')
        path=output/name
        with path.open('xb') as stream:
            stream.write(data)
        selected_files[name]=dict(sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    bundle=load_bundle(output,workspace,selected_record_sink=write_selected)
    accepted_capacity=capacity_binding(bundle)
    publication_path=output/'publication_manifest.json'
    publication=parse(publication_path.read_bytes())
    require(not set(selected_files)&set(publication['files']), 'duplicate selected native publication')
    publication['files'].update(selected_files)
    publication['required'].extend(selected_files)
    publication_path.write_text(dumps(publication),encoding='utf-8')
    audit=consumer_verification(bundle,output,'source_package_outer_acceptance')
    if production_fast:
        snapshot = output.parent / 'accepted_projection_input.json'
        snapshot.write_text(dumps(dict(bundle=bundle,capacity=accepted_capacity),compact=True),encoding='utf-8')
        audit['accepted_input_sha256'] = file_hash(snapshot)
    audit['scope']='This run outer source-package acceptance by actual load_bundle and independent capacity reconstruction'
    return audit


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['score'])
    parser.add_argument('--native',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--reuse-native-verification',action='store_true',
        help='Validate and inherit same-run committed native verification; fall back to fresh checks if outdated')
    parser.add_argument('--mode',choices=('development','production','production_fast'),default='development')
    parser.add_argument('--compact-json',action='store_true',help='Lossless compact candidate and scoring business JSON')
    args=parser.parse_args()
    score(args.native,args.output,reuse_native_verification=args.reuse_native_verification,compact_json=args.compact_json,mode=args.mode)
    return 0


if __name__=='__main__':raise SystemExit(main())

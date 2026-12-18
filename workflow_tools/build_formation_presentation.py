"""Build a read-only presentation from committed run evidence, never rerun it."""
import argparse
from pathlib import Path
from datetime import datetime
from copy import deepcopy
from fdna.formation_source import parse,file_hash,within,require
from fdna.structure import digest
from fdna.workflow_common import dumps,write_bundle

ROLE_NAMES={'R':'侦察','D':'决策','A':'执行','C':'通信'}


class Evidence:
    def __init__(self,root):
        self.root=Path(root).resolve();self.sources={}
        self.commit=self.read(self.root/'commit.json')
        pointer=self.commit['final'];manifest=within(self.root,pointer['path'])
        require(file_hash(manifest)==pointer['sha256'],'final run manifest changed')
        self.final=self.read(manifest)
        require(self.final['stages']==self.commit['stages'],'final stage authority changed')
        integrity=self.final['execution_integrity']
        require(integrity['required_stages_complete'] and integrity['evidence_verified'] and not integrity['blockers'],
                'presentation requires a complete accepted run')

    def read(self,path):
        path=Path(path);self.sources[str(path)]=file_hash(path)
        return parse(path.read_bytes())

    def stage(self,name,relative):
        row=self.commit['stages'][name];directory=within(self.root,row['revision'])
        publication=directory/'publication_manifest.json'
        require(file_hash(publication)==row['publication_sha256'],'stage publication changed')
        manifest=self.read(publication);path=within(directory,relative)
        require(relative in manifest['files'] and relative in manifest['required'],'unpublished presentation source')
        expected=manifest['files'][relative]
        require(file_hash(path)==expected['sha256'] and path.stat().st_size==expected['bytes'],'presentation source changed')
        return self.read(path)


def history(root,label):
    evidence=Evidence(root);owner=evidence.read(evidence.root/'lock_owner.json')
    require(owner['state']=='released','historical writer not released')
    seconds=(datetime.fromisoformat(owner['released'])-datetime.fromisoformat(owner['acquired'])).total_seconds()
    return dict(label=label,seconds=seconds,basis='writer_lock_interval',run=evidence.root.name,
                run_id=evidence.commit['run_id'],sources=evidence.sources)


def build(run,workspace,output,baseline=None,two=None,interactive=False):
    output=Path(output);workspace=Path(workspace).resolve()
    require(not output.exists(),'use a fresh presentation directory')
    e=Evidence(run);config=e.stage('input_preflight','payload/effective_config.json')
    inputs=within(workspace,config['inputs'])
    export_manifest=e.read(inputs/'manifest.json');intake_path=inputs/'intake/report.json'
    require(file_hash(intake_path)==export_manifest['intake/report.json'],'equipment intake export changed')
    intake=e.read(intake_path);engine=intake['engine_report']
    require(intake['result_sha256']==digest({k:v for k,v in intake.items() if k!='result_sha256'})
            and engine['verification']['status']=='passed','invalid checked equipment intake report')
    raw=engine['input_snapshot']['physical_input'];emitted={r['task_id']:r['compiled_input'] for r in engine['compiled_tasks']}
    joint=e.stage('joint_network','payload/selected_chains.json')['chains']
    scene=e.stage('joint_network','payload/resource_scene.json')
    codes=scene['policies']['multi_role_capacity']['role_codes']
    members={a['id']:dict(id=a['id'],uid=a['attributes']['physical_id'],code=codes[a['id']],
                         role=ROLE_NAMES[codes[a['id']]],available=a['available']) for a in scene['artifacts']}
    equipment_names={}
    kinds={'R':'侦察机','D':'决策中心','A':'战斗机','C':'通信中继节点','DR':'预警指挥机',
           'AD':'指挥打击平台','AR':'察打一体机','CD':'通信指挥中心','CR':'侦察中继机','CDR':'预警指挥机'}
    for unit in raw['equipment']:
        key=''.join(sorted({m['code'] for m in members.values() if m['uid']==unit['id']}))
        suffix=unit['id'][4:] if unit['id'].startswith('uid-') else unit['id']
        equipment_names[unit['id']]=kinds.get(key,'多功能作战平台')+'-'+suffix
    for row in members.values():row['name']=equipment_names[row['uid']]
    def member(name):return members[name]
    side=e.stage('task_output_structure','payload/sidecar.json')
    network=e.stage('task_output_structure','payload/network.json')
    counts=e.stage('se_generation','payload/generation_report.json')['counts']
    fits=e.stage('fit_and_publish','payload/comparison.json')
    sweep=e.stage('dependency_scan','sweep_audit.json')
    sample_audit=e.stage('se_generation','sample_audit.json')
    curves=e.stage('dependency_scan','payload/curves.json')
    nodes={n['id']:dict(id=n['id'],task=n['task_id'],member=n['artifact_id'],uid=n['physical_id'],
        role=n['role'],capability=n['capability_uri'],shared_id=n['shared_capability_candidate_id']) for n in side['outputs']}
    index=e.stage('joint_network','payload/index.json')['targets'];by_target={r['target']:r for r in index}
    metrics={};tasks=[];files={}
    for target in config['tasks']:
        original=e.read(inputs/target/'scene.json');tid=original['tasks'][0]['id'];native=emitted[tid]
        require(native['scene']==original,'presentation intake differs from executed native scene')
        request=e.read(inputs/target/'request.json')
        require(request==native['jobs'][0]['request'],'presentation task request changed')
        for key in ('mapping','config'):
            require(e.read(inputs/target/(key+'.json'))==native[key],'presentation intake native config changed')
        pool=e.stage('task/'+target+'/score','payload/candidates.json')
        require(len(pool)==by_target[target]['candidate_count'],'candidate count changed')
        selected_id=by_target[target]['selected_joint_candidate_id'];selected=joint[selected_id]
        require(selected['task']==tid,'selected task mismatch')
        metrics[tid]=native['config']['execution']['member_metrics']
        rows=[]
        for candidate in pool:
            rows.append(dict(id=candidate['id'],selected=candidate['id']==selected_id,score=candidate['score'],
                metrics=candidate['metrics'],members=[m for step in candidate['plan']['steps'] for m in step['members']],
                normalized=candidate['normalized']))
        rows.sort(key=lambda r:(-r['score'],r['id']))
        files['candidates-'+target+'.json']=dumps(rows)
        messages=[]
        for message in selected['execution']['messages']:
            path=[message['from_member'],*message['route']['via'],message['to_member']]
            kind='中继' if message['route']['via'] else '内部交接' if len({member(n)['uid'] for n in path})==1 else '直连'
            messages.append(dict(path=path,kind=kind,start=message['start_s'],end=message['end_s']))
        tasks.append(dict(id=tid,target=target,start_s=original['tasks'][0]['start_s'],attributes=original['tasks'][0]['attributes'],
            initial_state=request['initial_state'],goal=request['goal'],required_activities=request.get('required_activities',[]),
            contexts=original.get('contexts',[]),candidate_count=len(rows),
            top=rows[:5],selected=dict(id=selected_id,score=selected['score'],metrics=selected['metrics'],
            steps=selected['plan']['steps'],schedule=selected['execution']['schedule'],messages=messages,
            capacity_passed=selected['execution']['capacity_ledger']['feasible'])))
        del pool
    useful=[]
    for row in curves['series']:
        source=nodes[row['source']];target=nodes[row['target']]
        if source['role']!='manifestation' and target['role']=='manifestation' and source['task']==target['task']:
            useful.append(row)
    facts=engine['candidate_report']['owl_reasoning']['facts']
    from design.owl_scene import scene_uri
    equipment=[]
    for unit in raw['equipment']:
        uri=str(scene_uri('artifact',unit['id']))
        proof=[f for f in facts if f[0]==uri and f[1].endswith('hasCapability')]
        own=[m['id'] for m in members.values() if m['uid']==unit['id']]
        equipment.append(dict(id=unit['id'],name=equipment_names[unit['id']],available=unit['available'],attributes=unit['attributes'],
            capacity=unit['capacity'],inventory=unit['inventory'],cooldown_s=unit['cooldown_s'],
            members=own,capability_facts=proof,service_proofs=[r for r in engine['communication']['transport_trace'] if r['physical_id']==unit['id']],source_refs=unit['source_refs']))
    performance=[]
    if baseline:performance.append(history(baseline,'最初运行'))
    if two:performance.append(history(two,'仅本周两项优化'))
    timing=e.final['timing'];integrity=e.final['execution_integrity']
    data=dict(format_version='formation-presentation-1.0',run_id=e.commit['run_id'],run_name=e.root.name,
        targets=config['tasks'],tasks=tasks,equipment=equipment,members=members,activity_metrics=metrics,
        weights=scene['weights'],nodes=list(nodes.values()),edges=network['edges'],
        simulation=counts,fits=[r for r in fits['metrics'] if r['split']=='holdout' and r['prediction']=='recursive'],
        curves=dict(grid_x=curves['grid_x'],series=useful),sample_audit=sample_audit,sweep_audit=sweep,
        summary=dict(tasks=len(tasks),equipment=len(equipment),members=len(members),candidates=sum(t['candidate_count'] for t in tasks),
                     outputs=len(nodes),identities=len({n['shared_id'] for n in nodes.values()}),edges=len(network['edges'])),
        stages=[dict(name=r['stage'],seconds=r['wall_seconds'],status=r['status']) for r in timing['stages']],
        wall_seconds=timing['invocation_wall_seconds'],integrity=dict(status=integrity['status'],
            complete=integrity['required_stages_complete'],verified=integrity['evidence_verified'],blockers=integrity['blockers']),
        warnings=integrity['warnings'],performance=performance,
        scope=dict(data_kind='synthetic',view='accepted_result_replay',relay_degradation=False,global_optimum_claimed=False))
    if interactive:
        bindings=e.stage('dependency_scan','payload/input_bindings.json');jobs=[]
        for binding in bindings:
            mode,group=binding['model'],binding['group']
            require(mode in ('base','free_delta'),'unsupported interactive fitted model protocol')
            fitted=e.stage('fit_and_publish',f'payload/{mode}/fitted_models/{group}.json')
            model_path=e.root/e.commit['stages']['fit_and_publish']['revision']/f'payload/{mode}/fitted_models/{group}.json'
            require(file_hash(model_path)==binding['model_sha256'],'interactive fitted binding changed')
            extension=e.stage('fit_and_publish',f'payload/{mode}/extensions/{group}.json') if mode=='free_delta' else None
            jobs.append(dict(model=mode,group=group,fitted_model=fitted,extension=extension,
                training_predictor_ranges=binding['training_predictor_ranges']))
        snapshot=dict(format_version='fdna-interactive-1.0',run_id=e.commit['run_id'],baseline_policy='all_exogenous_roots_100',nodes=list(nodes.values()),jobs=jobs)
        from fdna.interactive_propagation import InteractivePropagation
        InteractivePropagation(snapshot,e.commit['run_id'])
        files['interactive-model.json']=dumps(snapshot)
        data.pop('curves');data['interactive']=dict(mode='on_demand',point='/presentation/point',curve='/presentation/curve')
    files['data.json']=dumps(data)
    files['sources.json']=dumps(dict(run=str(e.root),run_id=e.commit['run_id'],files=e.sources,
        intake_binding='checked export manifest plus executed native input comparison; intake report is not itself among controller task input signatures'))
    write_bundle(output,files)
    print(dumps(dict(status='built',output=str(output),summary=data['summary'],curve_series=len(useful))))
    return data


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('run','workspace','output'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--baseline',type=Path);p.add_argument('--two',type=Path)
    p.add_argument('--interactive',action='store_true',help='预载已验收模型，按需计算单点和当前任务曲线')
    a=p.parse_args();build(a.run,a.workspace,a.output,a.baseline,a.two,a.interactive)


if __name__=='__main__':main()

"""One ordinary isolated case invocation; no production default modification."""
from pathlib import Path
from copy import deepcopy
from datetime import datetime
from time import perf_counter
import argparse,hashlib,json,subprocess,sys
ROOT=Path(__file__).resolve().parents[3];OUT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT))
from observe import Observer
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def invoke(command,workspace,label,directory):
    begin=perf_counter()
    with (directory/(label+'.log')).open('xb') as log:
        process=subprocess.Popen(command,cwd=workspace,stdout=log,stderr=subprocess.STDOUT)
        observer=Observer(process.pid);observer.start();status=process.wait();observation=observer.finish()
    elapsed=perf_counter()-begin;save(directory/(label+'-resources.json'),observation)
    return dict(phase=label,seconds=elapsed,exit_code=status)
def main():
    p=argparse.ArgumentParser();p.add_argument('case',choices=['small','fifteen']);p.add_argument('mode',choices=['batch','pipeline'])
    p.add_argument('--label');p.add_argument('--fault-stage');p.add_argument('--resume',action='store_true');a=p.parse_args()
    frozen=read(OUT/'frozen.json');workspace=Path(frozen['workspaces'][a.mode]);manifest=read(OUT/(a.mode+'-files.json'))
    assert all(sha(workspace/n)==h for n,h in manifest.items())
    label=a.label or a.case+'-'+a.mode
    resultdir=OUT/label;resultdir.mkdir(exist_ok=a.resume)
    context=read(workspace/'experiments/pipeline_gate2_context.json')
    generated=workspace/'generated'/('gate2-'+label);run=Path(context['allowed_run_parent'])/label
    source=Path('属性与成员/阶段C_20261217')/('三任务统一输入.json' if a.case=='small' else '十五任务统一输入.json')
    case=Path('属性与成员/案例准备_20261216')/('三任务十五装备' if a.case=='small' else '十五任务六十装备')
    clock=perf_counter();started=datetime.now().astimezone().isoformat();phases=[]
    if not a.resume:
        assert not generated.exists() and not run.exists()
        config_source=(ROOT/'优化时间/运行产物清理_20261218/保留配置/generated/three-task-fifteen-equipment-fixed-20261218/prepared/controller.json'
            if a.case=='small' else ROOT/'generated/equipment-intake-compact-business-20261218/controller.json')
        cfg=read(config_source);cfg.pop('candidate_cap',None)
        rules=read(workspace/'docs/task-flow/formation-output-rules-v1.json')
        scope='gate2_'+label.replace('-','_')+'_20261218'
        bootstrap=workspace/'generated'/('bootstrap-'+label);bootstrap.mkdir(parents=True)
        if a.case=='small':
            raw=read(workspace/source)['data']['physical_input']
            cfg.pop('interactive_query',None)
            rules.update(id=scope,scope=dict(scenario=cfg['scenario'],tasks=[t['id'] for t in raw['tasks']],input_scope=scope),
                approval=dict(status='approved_assumption',reviewed_by='user_authorized_gate2_existing_small_planning_only',date='2026-12-18',
                    basis='Planning-only compatibility and controlled recovery; no downstream FDNA approval or new resource semantics.',source_refs=['user_gate2_authorization']))
        cfg['rules']=(bootstrap/'rules.json').relative_to(workspace).as_posix();cfg['compact_business_json']=True
        cfg['task_parallelism']['scheduler']='pipeline_v1' if a.mode=='pipeline' else 'batch_v1'
        save(bootstrap/'rules.json',rules);save(bootstrap/'baseline.json',cfg)
        save(resultdir/'experiment.json',dict(case=a.case,mode=a.mode,workspace=str(workspace),run=str(run),
            source_sha256=sha(workspace/source),fault_stage=a.fault_stage,full_fresh_input=True,
            requested_scope='through_joint_network' if a.case=='small' else 'interactive_initialization_and_one_point'))
        print('Starting '+label+' fresh equipment entry',flush=True)
        phase=invoke([sys.executable,'-B','-m','workflow_tools.prepare_equipment_end_to_end','--source',source.as_posix(),
            '--case',case.as_posix(),'--baseline',str(bootstrap/'baseline.json'),'--output',str(generated),'--run-directory',run.as_posix(),
            '--input-scope',scope,'--basis','User authorized gate-two isolated batch/pipeline equivalence; unchanged existing case semantics and settings.'],workspace,'prepare',resultdir)
        phases.append(phase);print(phase,flush=True)
        if phase['exit_code']:
            save(resultdir/'timing.json',dict(status='failed',phases=phases,failed_phase='prepare'));return phase['exit_code']
        cfg=read(generated/'controller.json')
        if a.case=='small':
            scoped=read(workspace/cfg['rules']);scoped['approval']=deepcopy(rules['approval']);save(workspace/cfg['rules'],scoped)
        files=workspace/cfg['inputs'];save(resultdir/'native-inputs.json',{p.relative_to(files).as_posix():sha(p) for p in files.rglob('*.json')})
    else:assert generated.exists() and run.exists()
    command=[sys.executable,'-B','-m','experiments.run_gate2_controller','--config',str(generated/'controller.json')]
    if a.case=='small':command.extend(['--until','joint_network'])
    if a.fault_stage:command.extend(['--gate2-inject-once',a.fault_stage])
    if a.resume:command.append('--resume')
    phase_name='resume' if a.resume else 'controller'
    print('Starting '+label+' '+phase_name,flush=True);phase=invoke(command,workspace,phase_name,resultdir);phases.append(phase)
    result=dict(status='completed' if phase['exit_code']==0 else 'failed',started=started,finished=datetime.now().astimezone().isoformat(),
        continuous_wall_seconds=perf_counter()-clock,phases=phases,resume_test=a.resume,fault_stage=a.fault_stage,
        requested_scope='through_joint_network' if a.case=='small' else 'interactive_initialization_and_one_point',
        frozen_files_unchanged=all(sha(workspace/n)==h for n,h in manifest.items()),
        production_unchanged=all(sha(ROOT/n)==h for n,h in frozen['production'].items()))
    save(resultdir/('resume-timing.json' if a.resume else 'timing.json'),result)
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    return phase['exit_code']
if __name__=='__main__':raise SystemExit(main())

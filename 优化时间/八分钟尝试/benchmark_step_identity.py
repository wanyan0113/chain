"""Version-bound real native publications, then serial old/new score trials."""
import argparse
from pathlib import Path
import json
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'tmp/step-identity-experiment-20261217'
ARCHIVE=Path('D:/formation-runs/formation-15-equipment-v12-repeat-20261217')
TASKS=('T1','T5')


def read(path):return json.loads(path.read_text(encoding='utf-8'))
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def worker(args):
    workspace=args.workspace.resolve()
    sys.path.insert(0,str(workspace))
    from workflow_tools.run_formation_analysis import code,environment,hashes
    from workflow_tools.formation_runtime import Runtime,run_lock
    from fdna.formation_source import parse
    from workflow_tools.benchmark_formation_native import peak_memory,semantic_projection,digest
    task=args.task
    run=workspace/'generated/score-benchmark-run'
    if args.mode=='prepare':
        runtime=Runtime(run,'step_identity_'+workspace.name,resume=run.exists())
        old_pointer=read(ARCHIVE/'commit.json')['stages']['task/'+task+'/native']
        paths=[workspace/p for p in old_pointer['signature']['inputs']['files']]
        for p in paths:
            if not p.is_file():raise FileNotFoundError(p)
        directory=workspace/'generated/equipment-intake-v12-repeat-20261217/native-inputs'/task
        signature=lambda:dict(code=code('task_flow','design','adapters'),files=hashes(paths),environment=environment())
        def action(revision):
            command=[sys.executable,'-B','-m','task_flow.team_feasibility',
                     *[v for name in ('jobs','scene','mapping','config') for v in ('--'+name,str(directory/(name+'.json')))],
                     '--output-dir',str(revision/'payload')]
            with (revision/'native.log').open('wb') as log:
                subprocess.run(command,cwd=workspace,stdout=log,stderr=subprocess.STDOUT,check=True)
            report=parse((revision/'payload/team_report.json').read_bytes())
            assert report['independent_verification']['status']=='passed'
            assert all(a['owl_reasoning']['status']=='passed' and a['owl_reasoning']['engine']=='HermiT' for a in report['analyses'])
            required=['payload/team_report.json','payload/summary.md','payload/timing.json','native.log']
            for i in range(1,len(report['analyses'])+1):
                required.extend('payload/analysis-%03d-'%i+name for name in ('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl'))
            return required,[]
        started=time.perf_counter()
        with run_lock(run):revision=runtime.stage('task/'+task+'/native',[],signature,action)
        report=parse((revision/'payload/team_report.json').read_bytes())
        original=ARCHIVE/old_pointer['revision']/'payload'
        if digest(semantic_projection(report))!=digest(semantic_projection(parse((original/'team_report.json').read_bytes()))):
            raise ValueError('native output differs from formal baseline')
        save(workspace/(task+'-preparation.json'),dict(seconds=time.perf_counter()-started,status='passed',
             candidates=len(report['candidates']),scope='real native generation, independent replay, Runtime acceptance and publication'))
        return
    from workflow_tools.formation_native import score
    from task_flow import team_evaluation as evaluation
    pointer=read(run/'commit.json')['stages']['task/'+task+'/native']
    native=run/pointer['revision']/'payload'
    label=task+'-'+args.mode+'-'+str(args.trial)
    dest=run/'stages/score_trials'/label/'payload'
    assert not dest.exists()
    counts={}
    if args.mode=='counts':
        from contextlib import ExitStack
        from unittest.mock import patch
        from task_flow import team_optimization_verify as verification
        original=evaluation.plan_keys
        def counted(*a,**kw):
            counts['plan_keys']=counts.get('plan_keys',0)+1
            return original(*a,**kw)
        context=ExitStack()
        context.enter_context(patch.object(evaluation,'plan_keys',counted))
        if hasattr(verification,'plan_keys'):
            context.enter_context(patch.object(verification,'plan_keys',counted))
    else:
        from contextlib import nullcontext
        context=nullcontext()
    started=time.perf_counter()
    with context:score(native,dest,reuse_native_verification=True)
    seconds=time.perf_counter()-started
    peak=peak_memory()
    binding=read(dest/'source_binding.json')
    assert all(r['mode']=='reused_committed_native_verification' for r in binding['native_verification_handoff'])
    # Compare post-measurement, including identity-bearing intermediate fields.
    original=ARCHIVE/read(ARCHIVE/'commit.json')['stages']['task/'+task+'/score']['revision']/'payload'
    names=('candidates.json','evaluation.json','raw_metrics.json','member-metrics.json','verification.json')
    equivalence={name:read(dest/name)==read(original/name) for name in names}
    assert all(equivalence.values()),equivalence
    save(workspace/(label+'.json'),dict(task=task,version=workspace.name,mode=args.mode,trial=args.trial,
         score_seconds=seconds,peak_memory=peak,counts=counts,equivalence=equivalence,
         handoff_modes=[r['mode'] for r in binding['native_verification_handoff']],payload=str(dest)))


def launch(version,mode,task,trial=0):
    workspace=OUT/version
    label=version+'-'+task+'-'+mode+'-'+str(trial)
    log=OUT/(label+'.log')
    attempt=1
    while log.exists():
        attempt+=1
        log=OUT/(label+'-attempt'+str(attempt)+'.log')
    print('Starting '+label,flush=True)
    started=time.perf_counter()
    with log.open('xb') as stream:
        process=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'--worker','--workspace',str(workspace),
             '--mode',mode,'--task',task,'--trial',str(trial)],cwd=workspace,stdout=stream,stderr=subprocess.STDOUT)
    elapsed=time.perf_counter()-started
    if process.returncode:raise RuntimeError('failed '+label+'; see '+str(log))
    if mode!='prepare':
        dest=workspace/(task+'-'+mode+'-'+str(trial)+'.json')
        row=read(dest);row['process_including_postchecks_seconds']=elapsed
        save(dest,row)
        print(label+': scoring %.3fs'%row['score_seconds'],flush=True)
    else:print('Prepared '+label,flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker',action='store_true');parser.add_argument('--workspace',type=Path)
    parser.add_argument('--mode');parser.add_argument('--task');parser.add_argument('--trial',type=int,default=0)
    args=parser.parse_args()
    if args.worker:return worker(args)
    # Preparation excluded from scoring experiment and reported separately.
    for task in TASKS:
        for version in ('old','new'):launch(version,'prepare',task)
    # No profiler, counts or test suite during these independent serial calls.
    for trial in range(1,4):
        for task in TASKS:
            for version in (('old','new') if trial%2 else ('new','old')):
                launch(version,'ordinary',task,trial)
    for task in TASKS:
        for version in ('old','new'):launch(version,'counts',task)
    print('All scoring comparisons passed',flush=True)


if __name__=='__main__':main()

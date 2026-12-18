"""Small real native+score scheduling probe, isolated task authorities."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
BASE=Path('D:/formation-runs/formation-15-score-identity-52c8b2e-20261217')
INPUTS=ROOT/'generated/equipment-intake-score-identity-52c8b2e-20261217/native-inputs'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def worker(task,root):
    from workflow_tools.formation_runtime import Runtime,run_lock
    from workflow_tools.run_formation_analysis import code,environment,hashes,command,bundle_files
    from workflow_tools.formation_native import score
    authority=read(BASE/'commit.json');pointer=authority['stages']['task/'+task+'/native']
    paths=[ROOT/name for name in pointer['signature']['inputs']['files']]
    env=environment();runtime=Runtime(root,'parallel_probe_'+task)
    signature=lambda:dict(code=code('task_flow','design','adapters'),files=hashes(paths),environment=env)
    def native_action(r):
        directory=INPUTS/task
        log=command(r,'task_flow.team_feasibility',[*[v for n in ('jobs','scene','mapping','config') for v in ('--'+n,directory/(n+'.json'))],
             '--output-dir',r/'payload'])
        report=read(r/'payload/team_report.json');assert report['independent_verification']['status']=='passed'
        assert all(a['owl_reasoning']['status']=='passed' and a['owl_reasoning']['engine']=='HermiT' for a in report['analyses'])
        required=['payload/team_report.json','payload/summary.md','payload/timing.json',log]
        for i in range(1,len(report['analyses'])+1):
            required.extend('payload/analysis-%03d-'%i+n for n in ('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl'))
        return required,[]
    with run_lock(runtime.root):
        native=runtime.stage('task/'+task+'/native',[],signature,native_action)
        def score_action(r):
            log=command(r,'workflow_tools.formation_native',['score','--native',native/'payload','--output',r/'payload','--reuse-native-verification'])
            assert read(r/'payload/verification.json')['status']=='passed'
            modes=read(r/'payload/source_binding.json')['native_verification_handoff']
            assert all(row['mode']=='reused_committed_native_verification' for row in modes)
            return [log,*bundle_files(r/'payload','payload')],[]
        runtime.stage('task/'+task+'/score',['task/'+task+'/native'],signature,score_action)


class Memory(ctypes.Structure):
    _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong),*[(n,ctypes.c_ulonglong) for n in
        ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]]


def available():
    row=Memory();row.length=ctypes.sizeof(row)
    assert ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(row))
    return row.available


def group(tasks,root,concurrent):
    from workflow_tools.formation_process import WindowsJob,_ExtendedLimits,_Accounting,_IOCounters
    class Usage(ctypes.Structure):_fields_=[('basic',_Accounting),('io',_IOCounters)]
    root.mkdir(parents=True,exist_ok=False);pending=list(tasks);active=[];done=[]
    floor=1536*1024**2;start=time.perf_counter();minimum=available()
    def snapshot(job):
        limits=_ExtendedLimits();usage=Usage()
        assert job.kernel.QueryInformationJobObject(job.handle,9,ctypes.byref(limits),ctypes.sizeof(limits),None)
        assert job.kernel.QueryInformationJobObject(job.handle,8,ctypes.byref(usage),ctypes.sizeof(usage),None)
        return dict(peak_committed_bytes=limits.peak_job_memory,user_cpu_seconds=usage.basic.user_time/1e7,
                    kernel_cpu_seconds=usage.basic.kernel_time/1e7,processes=usage.basic.total_processes,
                    read_transfer_bytes=usage.io.read_bytes,write_transfer_bytes=usage.io.write_bytes)
    try:
        while pending or active:
            minimum=min(minimum,available())
            if minimum<floor:raise RuntimeError('Available physical memory crossed experimental floor')
            while pending and len(active)<concurrent:
                task=pending.pop(0);job=WindowsJob();stream=(root/(task+'.log')).open('xb')
                process=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'--worker',task,'--output',str(root/task)],
                    cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,creationflags=0x08000004)
                job.attach(process);job.resume(process.pid);active.append((task,job,process,stream))
            for entry in list(active):
                task,job,process,stream=entry
                if process.poll() is not None:
                    status=process.wait();job.stop_and_drain();metrics=snapshot(job);job.close();stream.close()
                    active.remove(entry);done.append(dict(task=task,exit_code=status,resources=metrics))
                    if status:raise RuntimeError('Worker failed: '+task)
            if active:time.sleep(.2)
    finally:
        for task,job,process,stream in active:
            try:job.stop_and_drain();process.wait()
            finally:job.close();stream.close()
    result=dict(wall_seconds=time.perf_counter()-start,workers=concurrent,minimum_available_physical_bytes=minimum,
                tasks=done,scope='worker+native+OWL adapter+Java+score process trees; job memory is commit, not physical RSS; IO transfers are not physical disk waits')
    save(root/'timing.json',result);return result


def main():
    p=argparse.ArgumentParser();p.add_argument('--worker');p.add_argument('--output',type=Path,required=True)
    p.add_argument('--tasks',nargs='+',default=['T1','T5','T12']);a=p.parse_args()
    if a.worker:return worker(a.worker,a.output)
    a.output.mkdir(parents=True,exist_ok=False)
    assert available()>3072*1024**2,'Insufficient physical memory for three-task probe'
    serial=group(a.tasks,a.output/'serial',2);print('Two workers %.3fs'%serial['wall_seconds'],flush=True)
    parallel=group(a.tasks,a.output/'parallel',3);print('Three workers %.3fs'%parallel['wall_seconds'],flush=True)
    # Strict checks happen after both timing groups.
    from workflow_tools.benchmark_formation_native import semantic_projection,digest
    original=read(BASE/'commit.json');checks=[]
    for task in a.tasks:
        baseline=BASE/original['stages']['task/'+task+'/native']['revision']/'payload'
        expected=digest(semantic_projection(read(baseline/'team_report.json')))
        for mode in ('serial','parallel'):
            run=a.output/mode/task;authority=read(run/'commit.json')
            native=run/authority['stages']['task/'+task+'/native']['revision']/'payload'
            scored=run/authority['stages']['task/'+task+'/score']['revision']/'payload'
            assert digest(semantic_projection(read(native/'team_report.json')))==expected
            old_score=BASE/original['stages']['task/'+task+'/score']['revision']/'payload'
            assert all(read(scored/name)==read(old_score/name) for name in
                       ('candidates.json','evaluation.json','raw_metrics.json','member-metrics.json','verification.json'))
            checks.append(dict(task=task,mode=mode,status='passed'))
    save(a.output/'summary.json',dict(status='passed',serial=serial,parallel=parallel,checks=checks,
        speedup=serial['wall_seconds']/parallel['wall_seconds'],same_authority=False,
        integration_boundary='probe uses separate task authorities; production must retain one controller writer'))
    print('All native and scoring equivalence checks passed',flush=True)


if __name__=='__main__':main()

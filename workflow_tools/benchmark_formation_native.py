"""Fresh-process native generation/verification benchmark; never a full study.

Use identical inputs/repetitions before and after a change. Nested inclusive
timers must not be added. Writes only to a new explicitly chosen directory.
"""
import argparse
from contextlib import ExitStack
import gzip
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def semantic_projection(report):
    # Explicit pre-existing observational variability, never candidate content.
    value=dict(report);value.pop('run_id',None)
    value['planning']=[]
    for row in report['planning']:
        row=dict(row);row['search']=dict(row['search']);row['search']['statistics']=dict(row['search']['statistics'])
        row['search']['statistics'].pop('elapsed_ms',None)
        value['planning'].append(row)
    return value


def peak_memory():
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD),
                *[(n,ctypes.c_size_t) for n in ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage',
                    'QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]]
        kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.GetCurrentProcess.restype=wintypes.HANDLE
        api=ctypes.WinDLL('psapi',use_last_error=True).GetProcessMemoryInfo
        api.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
        counters=Counters();counters.cb=ctypes.sizeof(counters)
        if api(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
            return dict(bytes=counters.PeakWorkingSetSize,scope='parent process lifetime peak working set; excludes reasoner children')
    return dict(bytes=None,scope='not measured on this platform')


def worker(inputs,output,save_report):
    from task_flow.contracts import read_json
    import task_flow.team_feasibility as native
    import task_flow.team_verify as verifier
    import task_flow.team_execution as execution
    import adapters.owl_infer as owl
    import design.plans as plans
    times={}
    def wrap(label,fn):
        def measured(*args,**kwargs):
            start=time.perf_counter()
            try:return fn(*args,**kwargs)
            finally:
                row=times.setdefault(label,dict(calls=0,seconds=0.0));row['calls']+=1;row['seconds']+=time.perf_counter()-start
        return measured
    manifest=read_json(inputs/'jobs.json')
    jobs=[dict(task_id=j['task_id'],catalog=read_json(inputs/j['catalog_file']),request=read_json(inputs/j['request_file'])) for j in manifest['jobs']]
    scene,mapping,config=[read_json(inputs/(n+'.json'),allow_finite_floats=True) for n in ('scene','mapping','config')]
    with ExitStack() as stack:
        for module,name,label in [(native,'run_teams','generation'),(native,'generate_chains','chain_construction'),
            (native,'stage_plans','stage_plans'),(native,'reason_scene','generation_scene_reasoning'),
            (verifier,'verify_teams','verification'),(verifier,'reason_scene','verification_scene_reasoning'),
            (verifier,'_plan','individual_plan_verification'),(execution,'verify_execution','individual_execution_verification'),
            (execution,'materialize','execution_materialization'),(owl,'infer_owl','owl_adapter')]:
            stack.enter_context(patch.object(module,name,wrap(label,getattr(module,name))))
        # Optional new preparation functions retain the same benchmark protocol.
        for module,name in [(execution,'prepare_indexes'),(verifier,'prepare_plan_indexes'),(plans,'prepare_resource_indexes')]:
            if hasattr(module,name):stack.enter_context(patch.object(module,name,wrap(name,getattr(module,name))))
        report=native.run_teams(jobs,scene,mapping,config)
        check=verifier.verify_teams(report)
    start=time.perf_counter();encoded=json.dumps(report,ensure_ascii=False,indent=2);serialization=time.perf_counter()-start
    semantic=semantic_projection(report)
    result=dict(timings=times,serialization_seconds=serialization,candidates=len(report['candidates']),
        verification=check,semantic_sha256=digest(semantic),candidate_order_sha256=digest(list(report['candidates'])),
        candidates_sha256=digest(report['candidates']),report_bytes=len(encoded.encode('utf-8')),peak_memory=peak_memory(),
        rejections=[a.get('rejected_chains',a.get('chain_rejections',{})) for a in report['analyses']],
        budget=report['budget'],python=sys.version)
    if save_report:
        with gzip.open(output.with_suffix('.report.json.gz'),'wt',encoding='utf-8') as f:f.write(encoded)
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if check['status']!='passed':raise RuntimeError('independent verification failed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--repetitions',type=int,default=5);parser.add_argument('--reference',type=Path)
    parser.add_argument('--worker',action='store_true');parser.add_argument('--save-report',action='store_true')
    args=parser.parse_args();inputs=args.inputs.resolve();output=args.output.resolve()
    if args.worker:return worker(inputs,output,args.save_report)
    if args.repetitions<1 or output.exists() or inputs.is_relative_to(output) or output.is_relative_to(inputs):
        raise ValueError('use positive repetitions and a new output directory separate from inputs')
    from workflow_tools.run_formation_analysis import environment
    observed_environment=environment()
    def input_hashes():
        return {p.relative_to(inputs).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs.rglob('*.json')}
    bound_inputs=input_hashes()
    reference=json.loads(args.reference.read_text(encoding='utf-8')) if args.reference else None
    if reference and reference['input_hashes']!=bound_inputs:raise ValueError('reference input bytes differ')
    if reference and 'environment' in reference and reference['environment']!=observed_environment:
        raise ValueError('reference Python/reasoner environment differs')
    output.mkdir(parents=True)
    rows=[]
    for i in range(args.repetitions):
        dest=output/f'trial-{i+1:02d}.json';start=time.perf_counter()
        command=[sys.executable,'-B',str(Path(__file__).resolve()),'--worker','--inputs',str(inputs),'--output',str(dest)]
        if i==0:command.append('--save-report')
        subprocess.run(command,check=True,cwd=ROOT)
        row=json.loads(dest.read_text(encoding='utf-8'));row['worker_wall_seconds']=time.perf_counter()-start
        if input_hashes()!=bound_inputs:raise AssertionError('input bytes changed during benchmark')
        rows.append(row);print(json.dumps(dict(trial=i+1,generation=row['timings']['generation'],verification=row['timings']['verification'])),flush=True)
    keys=('semantic_sha256','candidate_order_sha256','candidates_sha256','candidates','verification','budget')
    if not all(all(r[k]==rows[0][k] for k in keys) for r in rows):raise AssertionError('nondeterministic semantic result')
    if reference and not all(reference['trials'][0][k]==rows[0][k] for k in keys):raise AssertionError('reference semantics differ')
    values={name:[r['timings'][name]['seconds'] for r in rows] for name in rows[0]['timings']}
    values['serialization']=[r['serialization_seconds'] for r in rows]
    result=dict(scope='fresh-process isolated native task benchmark; nested inclusive timers; not full formal acceptance',
        semantic_exclusions=['run_id (new invocation UUID)','planning[*].search.statistics.elapsed_ms (observed wall time)'],
        inputs=str(inputs),repetitions=args.repetitions,reference=str(args.reference) if args.reference else None,
        environment=observed_environment,
        reference_environment_verified=bool(reference and 'environment' in reference),
        equivalent_to_reference=True if reference else None,
        input_hashes=bound_inputs,
        implementation_hashes={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ('task_flow','design','adapters') for p in (ROOT/folder).glob('*.py')},
        summary={k:dict(median=statistics.median(v),minimum=min(v),maximum=max(v)) for k,v in values.items()},trials=rows)
    (output/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result['summary'],ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':main()

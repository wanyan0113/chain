"""Compare fixed code directories in balanced serial fresh-process trials.

No production switches or case-specific constants: each directory supplies its
own native worker. Output bytes, order, budgets and verification must all agree.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from workflow_tools.formation_process import run_supervised
from workflow_tools.run_formation_analysis import environment


def hashes(paths,root):
    return {str(p.relative_to(root).as_posix()):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def compare(variants,inputs,output,repetitions):
    if repetitions<1 or output.exists():raise ValueError('positive repetitions and new output directory required')
    if inputs.is_relative_to(output) or output.is_relative_to(inputs):raise ValueError('output overlaps inputs')
    for source in variants.values():
        if output.is_relative_to(source) or source.is_relative_to(output):raise ValueError('output overlaps code directory')
    code={name:hashes([p for area in ('task_flow','design','adapters','workflow_tools','knowledge')
        for p in (source/area).rglob('*') if p.is_file() and '__pycache__' not in p.parts]+[source/'arcane_ontology.ttl'],source)
        for name,source in variants.items()}
    bound_inputs=hashes(list(inputs.rglob('*.json')),inputs)
    observed_environment=environment();output.mkdir(parents=True)
    rows={name:[] for name in variants};order=list(variants);baseline=None
    keys=('semantic_sha256','candidate_order_sha256','candidates_sha256','candidates','verification','budget','rejections')
    for trial in range(repetitions):
        sequence=order[trial%len(order):]+order[:trial%len(order)]
        for name in sequence:
            source=variants[name];folder=output/f'trial-{trial+1:02d}';folder.mkdir(exist_ok=True)
            target=folder/(name+'.json');log=folder/(name+'.log');journal=folder/(name+'.process.json')
            command=[sys.executable,'-B',str(source/'workflow_tools/benchmark_formation_native.py'),
                '--worker','--inputs',str(inputs),'--output',str(target)]
            if trial==0:command.append('--save-report')
            start=time.perf_counter();status=run_supervised(command,log,journal,cwd=source)
            if status:raise RuntimeError('benchmark worker failed; see '+str(log))
            row=json.loads(target.read_text(encoding='utf-8'));row['worker_wall_seconds']=time.perf_counter()-start
            if baseline is None:baseline={k:row[k] for k in keys}
            if any(row[k]!=baseline[k] for k in keys):raise AssertionError('business output differs: '+name)
            if hashes(list(inputs.rglob('*.json')),inputs)!=bound_inputs:raise AssertionError('input bytes changed')
            if hashes([source/p for p in code[name]],source)!=code[name]:raise AssertionError('code/knowledge changed during trial')
            rows[name].append(row)
            print(json.dumps(dict(trial=trial+1,variant=name,candidates=row['candidates'],
                generation_seconds=row['timings']['generation']['seconds'],verification_seconds=row['timings']['verification']['seconds'])),flush=True)
    summary={}
    for name,values in rows.items():
        metrics={k:[row['timings'][k]['seconds'] for row in values] for k in values[0]['timings']}
        metrics['serialization_seconds']=[row['serialization_seconds'] for row in values]
        metrics['worker_wall_seconds']=[row['worker_wall_seconds'] for row in values]
        peak=[r['peak_memory']['bytes'] for r in values if r['peak_memory']['bytes'] is not None]
        summary[name]=dict(code_directory=str(variants[name]),
            measurements={k:dict(median=statistics.median(v),minimum=min(v),maximum=max(v)) for k,v in metrics.items()},
            peak_parent_working_set_bytes=dict(minimum=min(peak),maximum=max(peak)) if peak else None,trials=values)
    result=dict(scope='isolated native task comparison; nested inclusive timings, not full workflow acceptance',
        variants=summary,repetitions=repetitions,all_business_outputs_equal=True,business_reference=baseline,
        initial_variant_order=order,rotation='trial index rotates serial variant order',environment=observed_environment,
        input_hashes=bound_inputs,code_and_knowledge_hashes=code,
        excluded_business_fields=['run_id','planning[*].search.statistics.elapsed_ms'])
    (output/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    files={p.relative_to(output).as_posix():dict(bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        for p in output.rglob('*') if p.is_file()}
    (output/'manifest.json').write_text(json.dumps(dict(files=files),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant',action='append',required=True,help='NAME=code-directory; first variant is reference')
    parser.add_argument('--inputs',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--repetitions',type=int,default=5);args=parser.parse_args();variants={}
    for item in args.variant:
        name,path=item.split('=',1)
        if not re.fullmatch(r'[A-Za-z0-9_-]+',name) or name in variants:raise ValueError('unique safe variant labels required')
        variants[name]=Path(path).resolve()
    compare(variants,args.inputs.resolve(),args.output.resolve(),args.repetitions)


if __name__=='__main__':main()

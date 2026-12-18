"""Freeze same computation code; modify controllers only inside isolated roots."""
from pathlib import Path
import hashlib,json,shutil,subprocess
ROOT=Path(__file__).resolve().parents[3];OUT=Path(__file__).resolve().parent
SNAP=ROOT/'tmp/pipeline-gate2-v2-20261218'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
OLD_LOOP="""        if workers==1:
            for target in config['tasks']:
                n=stage(*native_spec(target));natives.append(n/'payload')
                s=stage(*score_spec(target,n));scores.append(s/'payload')
        else:
            for offset in range(0,len(config['tasks']),workers):
                tasks=config['tasks'][offset:offset+workers]
                revisions=batch([native_spec(t) for t in tasks])
                natives.extend(n/'payload' for n in revisions)
                scored=batch([score_spec(t,n) for t,n in zip(tasks,revisions)])
                scores.extend(s/'payload' for s in scored)"""
PIPELINE_LOOP="""        if workers==3 and config['task_parallelism'].get('scheduler')=='pipeline_v1':
            from experiments.pipeline_gate2 import run_pipeline
            pairs=run_pipeline(runtime,config['tasks'],native_spec,score_spec,stage_spec,
                memory_floor=config['task_parallelism']['min_available_memory_bytes'],workspace=ROOT)
            natives.extend(n/'payload' for n,s in pairs)
            scores.extend(s/'payload' for n,s in pairs)
        else:
"""+'\n'.join('    '+line for line in OLD_LOOP.splitlines())
def main():
    require_new=not SNAP.exists()
    assert require_new,'use a new frozen experiment root'
    files=set()
    for folder in ('task_flow','design','adapters','fdna','workflow_tools','source_data','knowledge','experiments','tests','docs'):
        files.update(p for p in (ROOT/folder).rglob('*') if p.is_file() and p.suffix in ('.py','.json','.ttl','.owl','.rdf') and '__pycache__' not in p.parts and 'generated' not in p.relative_to(ROOT/folder).parts)
    for case in ('三任务十五装备','十五任务六十装备'):
        base=ROOT/'属性与成员/案例准备_20261216'/case
        files.add(base/'arcane_ontology.ttl');files.update(p for p in (base/'knowledge').rglob('*') if p.is_file())
    for filename in ('三任务统一输入.json','十五任务统一输入.json'):files.add(ROOT/'属性与成员/阶段C_20261217'/filename)
    files.update(p for p in ROOT.glob('*.py'));files.add(ROOT/'arcane_ontology.ttl')
    assert shutil.disk_usage(ROOT).free>2*sum(p.stat().st_size for p in files)+256*1024**2
    manifests={}
    for mode in ('batch','pipeline'):
        dest=SNAP/mode;dest.mkdir(parents=True)
        for p in files:
            target=dest/p.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,target)
        path=dest/'workflow_tools/run_formation_analysis.py';text=path.read_text(encoding='utf-8')
        text=text.replace("require(isinstance(parallel,dict) and set(parallel)=={'workers','min_available_memory_bytes','basis'},'invalid task parallelism policy')",
            "require(isinstance(parallel,dict) and {'workers','min_available_memory_bytes','basis'}<=set(parallel)<={'workers','min_available_memory_bytes','basis','scheduler'},'invalid task parallelism policy')\n        require(parallel.get('scheduler','batch_v1') in ('batch_v1','pipeline_v1'),'unsupported isolated scheduler')")
        marker="    if until is not None:definition['until']=until"
        assert marker in text;text=text.replace(marker,marker+"\n    definition['task_scheduler']=config.get('task_parallelism',{}).get('scheduler','batch_v1')")
        marker='def code(*areas):\n';assert marker in text
        text=text.replace(marker,marker+"    areas=(*areas,'experiments/pipeline_gate1.py','experiments/pipeline_gate2.py','experiments/pipeline_gate2_context.json','experiments/gate2_metrics.py','experiments/run_gate2_controller.py')\n")
        if mode=='pipeline':
            assert text.count(OLD_LOOP)==1;text=text.replace(OLD_LOOP,PIPELINE_LOOP)
        compile(text,str(path),'exec');path.write_text(text,encoding='utf-8')
        save(dest/'experiments/pipeline_gate2_context.json',dict(mode=mode,workspace=dest.as_posix(),
            allowed_run_parent='D:/formation-runs/pipeline-gate2-v2-20261218',scope='isolated_gate2_only'))
        manifest={p.relative_to(dest).as_posix():sha(p) for p in dest.rglob('*') if p.is_file()}
        save(OUT/(mode+'-files.json'),manifest);manifests[mode]=manifest
    differences=[n for n,h in manifests['batch'].items() if manifests['pipeline'][n]!=h]
    assert set(differences)=={'workflow_tools/run_formation_analysis.py','experiments/pipeline_gate2_context.json'}
    save(OUT/'frozen.json',dict(base_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        workspaces={m:(SNAP/m).as_posix() for m in manifests},different_files=differences,
        production={p.relative_to(ROOT).as_posix():sha(p) for p in files if p.is_relative_to(ROOT/'workflow_tools') or p.is_relative_to(ROOT/'task_flow') or p.is_relative_to(ROOT/'fdna')}))
    print('Frozen batch/pipeline roots; production controller unchanged')
if __name__=='__main__':main()

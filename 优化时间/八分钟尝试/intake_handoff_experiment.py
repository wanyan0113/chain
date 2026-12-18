"""Frozen old/new equipment-entry calls; observation separate from wall time."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'tmp/intake-handoff-fdd0957-20261218'
SOURCE=Path('属性与成员/阶段C_20261217/十五任务统一输入.json')
CASE=Path('属性与成员/案例准备_20261216/十五任务六十装备')
BASELINE=Path('generated/equipment-intake-parallel-planning-20261218/controller.json')
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def freeze(version):
    OUT.mkdir(exist_ok=True,parents=True);dest=OUT/version;assert not dest.exists()
    files=set()
    for folder in ('task_flow','design','adapters','fdna','workflow_tools','source_data','knowledge'):
        files.update(p for p in (ROOT/folder).rglob('*') if p.is_file() and p.suffix in ('.py','.json','.ttl','.rdf','.owl')
                     and '__pycache__' not in p.parts and 'generated' not in p.relative_to(ROOT/folder).parts)
    files.update(p for p in (ROOT/CASE).rglob('*') if p.is_file() and p.suffix in ('.json','.ttl'))
    files.update((ROOT/SOURCE,ROOT/BASELINE,ROOT/read(ROOT/BASELINE)['rules'],ROOT/'arcane_ontology.ttl'))
    assert shutil.disk_usage(OUT).free>sum(p.stat().st_size for p in files)+64*1024**2
    dest.mkdir();manifest={}
    for p in files:
        relative=p.relative_to(ROOT);target=dest/relative;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(p,target);manifest[relative.as_posix()]=sha(p)
    save(OUT/(version+'-files.json'),manifest);print('Frozen',version,len(files),flush=True)


def worker(args):
    workspace=OUT/args.version;sys.path.insert(0,str(workspace))
    from workflow_tools.benchmark_formation_native import peak_memory
    from unittest.mock import patch
    from task_flow import physical_candidates,task_scoped_input
    counts={}
    def observed(label,fn):
        def call(*a,**kw):
            frame=sys._getframe(1);caller=frame.f_globals.get('__name__','')+'.'+frame.f_code.co_name;del frame
            start=time.perf_counter()
            try:return fn(*a,**kw)
            finally:
                row=counts.setdefault(label+'@'+caller,dict(calls=0,seconds=0.0))
                row['calls']+=1;row['seconds']+=time.perf_counter()-start
        return call
    label=args.mode+'-'+str(args.trial)
    output=workspace/'generated/intake-trials'/label
    output.parent.mkdir(parents=True,exist_ok=True)
    sys.argv=['workflow_tools.prepare_equipment_end_to_end','--source',str(SOURCE),'--case',str(CASE),'--baseline',str(BASELINE),
        '--output',str(output),'--run-directory',str(output/'not-run-controller'),'--input-scope','intake_handoff_experiment',
        '--basis','Entry-only old/new software comparison of the already approved fifteen-task case; no controller or FDNA execution.']
    with ExitStack() as stack:
        if args.mode=='observed':
            compilation_name='_verify_compilation' if hasattr(task_scoped_input,'_verify_compilation') else 'verify_compilation'
            for module,name in ((physical_candidates,'reason_scene'),(task_scoped_input,compilation_name)):
                stack.enter_context(patch.object(module,name,observed(name,getattr(module,name))))
        start=time.perf_counter()
        try:runpy.run_module('workflow_tools.prepare_equipment_end_to_end',run_name='__main__')
        except SystemExit as exc:
            if exc.code not in (None,0):raise
        seconds=time.perf_counter()-start
        peak=peak_memory()
    save(workspace/(label+'.json'),dict(version=args.version,mode=args.mode,trial=args.trial,seconds=seconds,
         peak_memory=peak,counts=counts,output=str(output),scope='whole preparation call including real inference/replay, mapping checks, export and settings; imports/worker startup excluded'))


def launch(version,mode,trial):
    label=version+'-'+mode+'-'+str(trial);print('Starting '+label,flush=True)
    with (OUT/(label+'.log')).open('xb') as log:
        subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),'worker','--version',version,'--trial',str(trial),
            '--observation',mode],cwd=OUT/version,stdout=log,stderr=subprocess.STDOUT,check=True)
    print(label,read(OUT/version/(mode+'-'+str(trial)+'.json'))['seconds'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['freeze','worker','observe','benchmark'])
    p.add_argument('--version');p.add_argument('--trial',type=int,default=0);p.add_argument('--observation',default='ordinary')
    a=p.parse_args()
    if a.mode=='freeze':freeze(a.version)
    elif a.mode=='worker':a.mode=a.observation;worker(a)
    elif a.mode=='observe':launch(a.version,'observed',0)
    else:
        for version in ('old','new'):
            manifest=read(OUT/(version+'-files.json'))
            assert all(sha(OUT/version/name)==value for name,value in manifest.items())
        assert shutil.disk_usage(OUT).free>1024**3,'Experimental disk headroom required'
        for trial in range(1,4):
            for version in (('old','new') if trial%2 else ('new','old')):launch(version,'ordinary',trial)

"""Fresh equipment intake -> two-worker controller -> joint selection only."""
from pathlib import Path
from datetime import datetime
import hashlib
import json
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    baseline='generated/equipment-intake-score-identity-52c8b2e-20261217/controller.json'
    generated='generated/equipment-intake-handoff-planning-20261218'
    run='D:/formation-runs/formation-15-intake-handoff-planning-20261218'
    assert not (ROOT/generated).exists() and not Path(run).exists()
    old=read(ROOT/baseline);assert shutil.disk_usage(Path(run).parent).free>=old['resources']['startup_min_free_bytes']
    before={p.relative_to(ROOT).as_posix():sha(p) for folder in ('task_flow','design','adapters','workflow_tools','fdna','source_data')
            for p in (ROOT/folder).glob('*') if p.suffix in ('.py','.json')}
    spec=dict(source='属性与成员/阶段C_20261217/十五任务统一输入.json',case='属性与成员/案例准备_20261216/十五任务六十装备',
              baseline_controller=baseline,experiment_directory=generated,run_directory=run,
              workers=2,until='joint_network',code=before,git_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
              note='Call-local intake handoff plus existing bounded-parallel controller; hashes identify measured source. Same fifteen-task approved assumptions and budgets; no downstream FDNA.')
    save(OUT/'experiment.json',spec)
    command=[sys.executable,'-B','-m','workflow_tools.prepare_equipment_end_to_end','--source',spec['source'],'--case',spec['case'],
             '--baseline',baseline,'--output',generated,'--run-directory',run,'--input-scope','intake_handoff_planning_20261218',
             '--basis','User authorized controlled two-task parallelism and its controller integration for the existing fifteen-task case; preserve all business facts, rules and budgets; timing through joint selection only.']
    started=datetime.now().astimezone().isoformat();clock=time.perf_counter();phases=[]
    for label in ('prepare','planning'):
        begin=time.perf_counter();print('Starting '+label,flush=True)
        if label=='planning':command=[sys.executable,'-B','-m','workflow_tools.run_formation_analysis','--config',str(ROOT/generated/'controller.json'),'--until','joint_network']
        with (OUT/(label+'.log')).open('xb') as log:
            status=subprocess.call(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        row=dict(phase=label,seconds=time.perf_counter()-begin,exit_code=status)
        phases.append(row);save(OUT/(label+'_timing.json'),row)
        print(label+' %.3fs exit=%d'%(row['seconds'],status),flush=True)
        if status:break
        if label=='prepare':
            config=read(ROOT/generated/'controller.json')
            config['task_parallelism']=dict(workers=2,min_available_memory_bytes=2*1024**3,
                basis='Two-task process-tree probe plus real single-writer integration passed; two workers only; available-RAM admission floor, not a measured or guaranteed peak.')
            save(ROOT/generated/'controller.json',config)
            previous=ROOT/old['inputs'];current=ROOT/config['inputs']
            old_files={p.relative_to(previous).as_posix():sha(p) for p in previous.rglob('*.json')}
            new_files={p.relative_to(current).as_posix():sha(p) for p in current.rglob('*.json')}
            same=old_files==new_files;save(OUT/'input_comparison.json',dict(equal=same,files=len(old_files)))
            if not same:raise ValueError('Prepared inputs changed')
    elapsed=time.perf_counter()-clock
    result=dict(status='completed' if len(phases)==2 and all(p['exit_code']==0 for p in phases) else 'failed',
        started=started,finished=datetime.now().astimezone().isoformat(),continuous_wall_seconds=elapsed,phases=phases,
        nonphase_seconds=elapsed-sum(p['seconds'] for p in phases),until='joint_network',fdna='not_requested',
        production_source_unchanged=all(sha(ROOT/name)==value for name,value in before.items()))
    save(OUT/'timing.json',result);print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    return 0 if result['status']=='completed' and result['production_source_unchanged'] else 1


if __name__=='__main__':raise SystemExit(main())

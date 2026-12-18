"""Fresh equipment input through all FDNA stages and final publication."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    baseline='generated/equipment-intake-three-worker-20261218/controller.json'
    generated='generated/equipment-intake-fdna-compact-20261218'
    run='D:/formation-runs/formation-15-fdna-compact-20261218'
    assert not (ROOT/generated).exists() and not Path(run).exists()
    old=read(ROOT/baseline)
    assert shutil.disk_usage(Path(run).parent).free>=old['resources']['startup_min_free_bytes']
    code={p.relative_to(ROOT).as_posix():sha(p) for folder in ('task_flow','design','adapters','workflow_tools','fdna','source_data')
        for p in (ROOT/folder).glob('*') if p.suffix in ('.py','.json')}
    source='属性与成员/阶段C_20261217/十五任务统一输入.json'
    spec=dict(source=source,case='属性与成员/案例准备_20261216/十五任务六十装备',baseline_controller=baseline,
        historical_full_controller='generated/equipment-intake-score-identity-52c8b2e-20261217/controller.json',
        experiment_directory=generated,run_directory=run,requested_scope='full_from_equipment_input_through_final_report',
        workers=3,code=code,git_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        source_sha256=sha(ROOT/source),scope='Full fresh run; includes FDNA, no --until and no resume. Local storage optimization identified by source hashes.')
    save(OUT/'experiment.json',spec)
    commands=[('prepare',[sys.executable,'-B','-m','workflow_tools.prepare_equipment_end_to_end','--source',source,'--case',spec['case'],
        '--baseline',baseline,'--output',generated,'--run-directory',run,'--input-scope','fdna_compact_full_20261218',
        '--basis','User requested continued use of the fifteen-task case and every formal repeat to cover equipment input, network selection, full FDNA analysis and report. Compact complete fitting report JSON only; compression restored to level 6; same approved synthetic facts, protocol, seeds, samples, fitting starts/budgets and sweep grid.']),
        ('controller',[sys.executable,'-B','-m','workflow_tools.run_formation_analysis','--config',str(ROOT/generated/'controller.json')])]
    clock=time.perf_counter();started=datetime.now().astimezone().isoformat();phases=[];failure=None
    for phase,command in commands:
        begin=time.perf_counter();print('Starting '+phase,flush=True)
        with (OUT/(phase+'.log')).open('xb') as log:
            status=subprocess.call(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        row=dict(phase=phase,seconds=time.perf_counter()-begin,exit_code=status);phases.append(row)
        save(OUT/(phase+'_timing.json'),row);print(phase+' %.3fs exit=%d'%(row['seconds'],status),flush=True)
        if status:failure=phase;break
        if phase=='prepare':
            cfg=read(ROOT/generated/'controller.json');assert cfg['task_parallelism']['workers']==3
            previous=ROOT/old['inputs'];current=ROOT/cfg['inputs']
            expected={p.relative_to(previous).as_posix():sha(p) for p in previous.rglob('*.json')}
            actual={p.relative_to(current).as_posix():sha(p) for p in current.rglob('*.json')}
            save(OUT/'input_comparison.json',dict(equal=expected==actual,files=len(expected)))
            if actual!=expected:failure='input_comparison';break
    total=time.perf_counter()-clock
    result=dict(status='failed' if failure else 'completed',failed_phase=failure,started=started,
        finished=datetime.now().astimezone().isoformat(),continuous_wall_seconds=total,phases=phases,
        nonphase_seconds=total-sum(p['seconds'] for p in phases),requested_scope='full',fdna='requested',
        production_source_unchanged=all(sha(ROOT/p)==v for p,v in code.items()),source_unchanged=sha(ROOT/source)==spec['source_sha256'])
    save(OUT/'timing.json',result);print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    return 0 if not failure and result['production_source_unchanged'] and result['source_unchanged'] else 1

if __name__=='__main__':raise SystemExit(main())

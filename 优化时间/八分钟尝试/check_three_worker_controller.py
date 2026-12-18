"""Real three-task, one-authority controller smoke through joint selection."""
from pathlib import Path
import json
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from workflow_tools.benchmark_formation_native import semantic_projection,digest
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def main():
    output=ROOT/'generated/three-worker-controller-smoke-20261218';output.mkdir(exist_ok=False)
    config=read(ROOT/'generated/equipment-intake-score-identity-52c8b2e-20261217/controller.json')
    baseline=Path(config['run_directory']);old=read(baseline/'commit.json')
    config.update(tasks=['T1','T5','T12'],experiment_id='three_worker_controller_smoke_20261218',
        input_scope='three_worker_controller_smoke_20261218',run_directory=(output/'run').relative_to(ROOT).as_posix(),
        task_parallelism=dict(workers=3,min_available_memory_bytes=3*1024**3,
            basis='Three-task measured process-tree probe; snapshot admission floor only, not guaranteed peak memory.'))
    config['report']={}
    rules=read(ROOT/config['rules']);rules['id']=config['input_scope']
    rules['scope'].update(tasks=['job-T1','job-T5','job-T12'],input_scope=config['input_scope'])
    rules['approval']['basis']='User-authorized three-task scheduling test restricted to the existing fifteen-task case; no downstream model run or new empirical claim.'
    save(output/'rules.json',rules);config['rules']=(output/'rules.json').relative_to(ROOT).as_posix()
    # This small test is far smaller than retained full runs; use a documented
    # test-only disk allowance rather than silently changing formal case policy.
    config['resources']=dict(startup_min_free_bytes=1024**3,stage_min_free_bytes=256*1024**2,
                            basis='Isolated three-task integration smoke allowance; not full fifteen-task policy or measured peak')
    save(output/'config.json',config)
    started=time.perf_counter()
    with (output/'controller.log').open('xb') as log:
        subprocess.run([sys.executable,'-B','-m','workflow_tools.run_formation_analysis','--config',str(output/'config.json'),
                        '--until','joint_network'],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
    seconds=time.perf_counter()-started
    run=ROOT/config['run_directory'];authority=read(run/'commit.json');final=read(run/authority['final']['path'])
    assert len(authority['stages'])==8 and final['stages']==authority['stages']
    assert final['research_conclusion']['downstream_analysis']=='not_requested'
    for task in config['tasks']:
        n=run/authority['stages']['task/'+task+'/native']['revision']/'payload'
        previous=baseline/old['stages']['task/'+task+'/native']['revision']/'payload'
        assert digest(semantic_projection(read(n/'team_report.json')))==digest(semantic_projection(read(previous/'team_report.json')))
        s=run/authority['stages']['task/'+task+'/score']['revision']/'payload'
        prior=baseline/old['stages']['task/'+task+'/score']['revision']/'payload'
        assert all(read(s/name)==read(prior/name) for name in ('candidates.json','evaluation.json','raw_metrics.json','member-metrics.json','verification.json'))
        handoff=read(s/'source_binding.json')['native_verification_handoff']
        assert all(r['mode']=='reused_committed_native_verification' and r['run_id']==authority['run_id'] for r in handoff)
    assert final['execution_integrity']['required_stages_complete'] and final['execution_integrity']['evidence_verified']
    assert not final['execution_integrity']['blockers']
    save(output/'check.json',dict(status='passed',controller_call_seconds=seconds,stages=8,single_authority=True,
         native_and_score_equivalent=True,final_capacity_audit=True,downstream='not_requested',
         timing=final['timing'],scope='three-task integration only; not fifteen-task timing'))
    print('Real controller integration passed, %.3fs'%seconds,flush=True)


if __name__=='__main__':main()

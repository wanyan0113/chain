"""Real three-task/fifteen-equipment entry, serial/three-worker comparison."""
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from workflow_tools.prepare_equipment_end_to_end import prepare
from workflow_tools.compare_equipment_native_runs import compare,signatures

OUT=ROOT/'优化时间/八分钟尝试/三任务十五装备_通用兼容修复_20261218'
WORK=ROOT/'generated/three-task-fifteen-equipment-fixed-20261218'
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    assert not WORK.exists();WORK.mkdir(parents=True);OUT.mkdir(exist_ok=False)
    source=ROOT/'属性与成员/阶段C_20261217/三任务统一输入.json'
    case=ROOT/'属性与成员/案例准备_20261216/三任务十五装备'
    raw=read(source)['data']['physical_input'];targets=[r['target'] for r in raw['tasks']]
    assert len(raw['equipment'])==15 and len(targets)==3
    binding={p.relative_to(ROOT).as_posix():sha(p) for p in [source,*case.rglob('*.json'),*case.rglob('*.ttl')]}
    save(OUT/'input_binding.json',binding)
    config=read(ROOT/'generated/equipment-intake-three-worker-20261218/controller.json')
    scope='small_case_resource_protocol_fix_20261218'
    rules=read(ROOT/config['rules']);rules['id']=scope
    rules['scope']=dict(scenario='three-task-fifteen-equipment',tasks=[r['id'] for r in raw['tasks']],input_scope=scope)
    rules['approval']=dict(status='approved_assumption',reviewed_by='user_requested_three_task_case_check',date='2026-12-18',
        basis='User requested the existing three-task/fifteen-equipment case after pushing three-worker support. Planning-only compatibility test, no downstream FDNA approval or empirical performance claim.',
        source_refs=['user_request_test_three_task_case','属性与成员/阶段C_20261217/三任务统一输入.json'])
    save(WORK/'rules.json',rules)
    config.update(tasks=targets,experiment_id=scope,input_scope=scope,scenario=rules['scope']['scenario'],
        rules=(WORK/'rules.json').relative_to(ROOT).as_posix(),report={},
        resources=dict(startup_min_free_bytes=1024**3,stage_min_free_bytes=256*1024**2,
            basis='Small 144-candidate compatibility experiment disk allowance; not fifteen-task policy or RAM measurement.'))
    save(WORK/'baseline.json',config)
    prepared=WORK/'prepared';start=time.perf_counter()
    prepare(source,case,WORK/'baseline.json',prepared,str(WORK/'unused'),scope,rules['approval']['basis'])
    preparation=time.perf_counter()-start
    common=read(prepared/'controller.json');assert 'candidate_cap' not in common
    runs={};timing={}
    production={name:sha(ROOT/name) for name in ('workflow_tools/formation_native.py','workflow_tools/run_formation_analysis.py',
        'workflow_tools/prepare_equipment_end_to_end.py','task_flow/joint_resources_verify.py')}
    save(OUT/'production_binding.json',production)
    for workers in (1,3):
        run=Path('D:/formation-runs')/('three-task-fifteen-equipment-fixed-20261218-workers-'+str(workers));cfg=deepcopy(common)
        assert not run.exists()
        cfg.update(experiment_id=scope+'_'+str(workers),run_directory=run.as_posix())
        cfg['task_parallelism']['workers']=workers
        path=WORK/('controller-'+str(workers)+'.json');save(path,cfg)
        start=time.perf_counter()
        with (OUT/('controller-'+str(workers)+'.log')).open('xb') as log:
            subprocess.run([sys.executable,'-B','-m','workflow_tools.run_formation_analysis','--config',str(path),'--until','joint_network'],
                cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
        timing[str(workers)]=time.perf_counter()-start;runs[workers]=run
        print('Workers',workers,'seconds',timing[str(workers)],flush=True)
    def native_path(run,commit,task,stage):return run/commit['stages']['task/'+task+'/'+stage]['revision']/'payload'
    commits={w:read(run/'commit.json') for w,run in runs.items()}
    for task in targets:
        native=[read(native_path(runs[w],commits[w],task,'native')/'team_report.json') for w in (1,3)]
        assert native[0]['input_snapshot']==native[1]['input_snapshot'] and native[0]['candidates']==native[1]['candidates']
        for name in ('candidates.json','evaluation.json','raw_metrics.json','member-metrics.json','verification.json'):
            assert read(native_path(runs[1],commits[1],task,'score')/name)==read(native_path(runs[3],commits[3],task,'score')/name)
    selected=[]
    for w,run in runs.items():
        joint=run/commits[w]['stages']['joint_network']['revision']/'payload'
        selected.append(read(joint/'selected_network.json'))
        audit=read(joint/'capacity_audit.json');assert audit['feasible'] and audit['resource_model']=='existing_reservations'
    assert selected[0]==selected[1]
    historical=read(ROOT/'属性与成员/阶段C_20261217/三任务统一入口实际运行/report.json')['engine_report']
    old_by_task={r['task_id']:r['team_report'] for r in historical['task_reports']}
    counts={};handoffs=[]
    for workers,run in runs.items():
        commit=read(run/'commit.json');final=read(run/commit['final']['path'])
        assert len(final['stages'])==8 and all(r['mode']=='executed' for r in final['timing']['stages'])
        assert final['execution_integrity']['evidence_verified'] and not final['execution_integrity']['blockers']
        assert final['research_conclusion']['downstream_analysis']=='not_requested'
        for task in targets:
            native=run/commit['stages']['task/'+task+'/native']['revision']/'payload'
            report=read(native/'team_report.json');tid=report['input_snapshot']['scene']['tasks'][0]['id']
            def candidates(doc):return Counter(json.dumps({k:v for k,v in row.items() if k!='candidate_id'},sort_keys=True,ensure_ascii=False) for row in doc['candidates'].values())
            assert candidates(report)==candidates(old_by_task[tid])
            counts[task]=len(report['candidates'])
            score=run/commit['stages']['task/'+task+'/score']['revision']/'payload'
            evidence=read(score/'source_binding.json')['native_verification_handoff']
            assert evidence and all(r['mode']=='reused_committed_native_verification' and r['run_id']==commit['run_id'] for r in evidence)
            handoffs.append(dict(workers=workers,task=task,status='passed'))
        if workers==3:
            assert all(len(r['parallel_batch'])==3 for r in final['timing']['stages'] if '/native' in r['stage'] or '/score' in r['stage'])
    assert all(sha(ROOT/p)==value for p,value in binding.items())
    assert all(sha(ROOT/p)==value for p,value in production.items())
    result=dict(status='passed',code_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        tasks=targets,physical_equipment=15,candidates=counts,total_candidates=144,
        preparation_seconds=preparation,controller_seconds=timing,equivalent_to_historical_candidates=True,
        serial_parallel_candidates_scores_network_equal=True,stages_per_run=8,all_stages_fresh=True,
        all_handoffs_current_run=True,input_files_unchanged=True,fdna='not_requested',
        scope='actual three-task/fifteen-equipment case, not three selected tasks from the fifteen-task case')
    save(OUT/'result.json',result);print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()

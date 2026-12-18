"""Re-evaluate existing fifteen-task pools, not a fresh end-to-end timing."""
from copy import deepcopy
from pathlib import Path
import json
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from workflow_tools.formation_native import joint
from workflow_tools.run_formation_analysis import preflight,execute

def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))

def main():
    out=ROOT/'优化时间/八分钟尝试/三任务十五装备_通用兼容修复_20261218'
    small=ROOT/'generated/three-task-fifteen-equipment-fixed-20261218'
    cfg=read(small/'controller-3.json');assert 'candidate_cap' not in cfg
    checked=preflight(cfg);assert not checked['downstream_capacity_supported']
    invalid=deepcopy(cfg);first=read(small/'prepared/native-inputs/T14/config.json')['budgets']['chains_per_task']
    invalid['candidate_cap']=1 if first!=1 else 2
    try:preflight(invalid)
    except ValueError as exc:assert str(exc)=='candidate cap differs from bound input'
    else:raise AssertionError('explicit conflicting cap accepted')
    try:execute(cfg,checked)
    except ValueError as exc:assert 'supports --until joint_network only' in str(exc)
    else:raise AssertionError('unsupported downstream adapter launched')
    run=Path('D:/formation-runs/formation-15-three-worker-planning-20261218')
    commit=read(run/'commit.json');tasks=commit['experiment_definition']['tasks']
    def payload(name):return run/commit['stages'][name]['revision']/'payload'
    natives=[payload('task/'+t+'/native') for t in tasks];scores=[payload('task/'+t+'/score') for t in tasks]
    old=payload('joint_network');settings=read(old/'search_config.json')
    output=ROOT/'generated/fifteen-joint-resource-dispatch-regression-20261218'
    assert not output.exists()
    started=time.perf_counter()
    joint(tasks,natives,scores,output,settings['max_network_search_nodes'],resource_check=settings['resource_check'])
    elapsed=time.perf_counter()-started
    names=['selected_network.json','selected_chains.json','resource_scene.json','search_config.json',
        'capacity_audit.json','index.json','verification.json']
    assert all(read(old/name)==read(output/name) for name in names)
    result=dict(status='passed',legacy_case_optional_budget_preflight=True,explicit_conflicting_budget_rejected=True,
        unsupported_legacy_fdna_rejected_before_work=True,fifteen_task_multicapacity_outputs_equal=names,
        joint_call_seconds=elapsed,scope='existing pools regression only; no new inference or full-run performance claim')
    (out/'protocol_regression.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()

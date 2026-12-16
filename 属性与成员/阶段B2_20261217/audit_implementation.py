from pathlib import Path
import json,hashlib
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
before=read(ROOT/'属性与成员/B1收尾_20261216/统一入口实际运行/report.json')['engine_report']
after=read(OUT/'统一入口实际运行/report.json')['engine_report']
assert before['compiled_tasks']==after['compiled_tasks'],'Direct-case native input changed'
checks=[]
for old,new in zip(before['task_reports'],after['task_reports']):
    a=old['team_report']['candidates'];b=new['team_report']['candidates']
    assert set(a)==set(b),'Direct-case candidate IDs changed'
    for name in a:
        for key in ('plan','execution','task','start_s','end_s','metrics','score','flow_id'):
            if key in a[name] or key in b[name]:assert a[name].get(key)==b[name].get(key),(old['task_id'],name,key)
    checks.append(dict(task_id=old['task_id'],candidates=len(a),same_native_config=True,same_candidate_content=True))
base=ROOT/'属性与成员/案例准备_20261216';manifest=read(base/'file_hashes.json')
assert all(hashlib.sha256((base/n).read_bytes()).hexdigest()==h for n,h in manifest.items())
originals=0
for case in base.iterdir():
    if not case.is_dir():continue
    ref=read(case/'reference-only/original_hashes.json')
    for name,h in ref['files'].items():
        assert hashlib.sha256((ROOT/ref['root']/name).read_bytes()).hexdigest()==h;originals+=1
small=read(OUT/'三任务通信对照/comparison.json');large=read(OUT/'十五任务通信对照/comparison.json')
result=dict(date='2026-12-17',stage='B2',direct_unified_entry='passed',direct_comparison=checks,
    total_direct_candidates=sum(c['candidates'] for c in checks),
    small_communication=dict(tasks=small['tasks'],links=small['links'],routes=small['routes']),
    large_communication=dict(tasks=large['tasks'],links=large['links'],routes=large['routes'],empty_routes=large['empty_routes'],relay_metrics=large['relay_metrics']),
    frozen_case_files_unchanged=len(manifest),original_input_files_unchanged=originals,
    formal_15_task_pipeline='not_run',joint_feasibility='not_checked',advanced_resource_reference_integration='phase C pending')
if (OUT/'完整回归.json').exists():
    result['regression']=read(OUT/'完整回归.json');assert result['regression']['status']=='passed'
(OUT/'实施核对.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))

"""Development acceptance only; never called by the production entry."""
from pathlib import Path
import hashlib,json

ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent


def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def main():
    old=read(ROOT/'属性与成员/阶段B2_20261217/统一入口实际运行/report.json')['engine_report']
    new=read(OUT/'三任务统一入口实际运行/report.json')['engine_report']
    assert old['compiled_tasks']==new['compiled_tasks']
    small=[]
    for a,b in zip(old['task_reports'],new['task_reports']):
        assert a['team_report']['candidates']==b['team_report']['candidates']
        small.append(dict(task_id=b['task_id'],candidates=len(b['team_report']['candidates']),same_complete_native_input_and_candidates=True))
    large=read(OUT/'十五任务集成对照_修正后/comparison.json')
    assert large['status']=='passed' and all(r['candidates']>0 and r['candidates']==r['capacity_ledgers'] for r in large['selected_native_chains'])
    regression=read(OUT/'完整回归.json');assert regression['status']=='passed'
    base=ROOT/'属性与成员/案例准备_20261216';manifest=read(base/'file_hashes.json')
    for name,value in manifest.items():assert hashlib.sha256((base/name).read_bytes()).hexdigest()==value
    originals=0
    for case in base.iterdir():
        if not case.is_dir():continue
        record=read(case/'reference-only/original_hashes.json')
        for name,value in record['files'].items():
            assert hashlib.sha256((ROOT/record['root']/name).read_bytes()).hexdigest()==value;originals+=1
    summary=dict(status='passed',stage='C',small=small,large=large,regression=regression,
                 frozen_case_files_unchanged=len(manifest),original_input_files_unchanged=originals,
                 interface_specific_capacity='unsupported by current native resource protocol; explicitly rejected',
                 formal_15_task_pipeline='not_run',joint_selection='not_run',performance='not_measured')
    (OUT/'集成验收核对.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('large','regression')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()

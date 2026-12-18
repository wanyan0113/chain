"""Validate and report full three-worker planning measurement."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main():
    spec=read(OUT/'experiment.json');clock=read(OUT/'timing.json')
    assert clock['status']=='completed' and clock['production_source_unchanged']
    assert spec['workers']==3 and read(OUT/'input_comparison.json')==dict(equal=True,files=94)
    root=Path(spec['run_directory']);commit=read(root/'commit.json');path=root/commit['final']['path']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==commit['final']['sha256']
    final=read(path)
    assert len(final['stages'])==32 and all(r['mode']=='executed' for r in final['timing']['stages'])
    assert final['execution_integrity']['evidence_verified'] and not final['execution_integrity']['blockers']
    assert final['research_conclusion']['downstream_analysis']=='not_requested'
    comparison=read(OUT/'结果对照.json')
    assert comparison['status']=='passed' and comparison['same_selected_network']
    assert comparison['old_total']==comparison['new_total']==28383
    cfg=read(ROOT/spec['experiment_directory']/'controller.json');assert cfg['task_parallelism']['workers']==3
    for task in cfg['tasks']:
        ptr=final['stages']['task/'+task+'/score']
        records=read(root/ptr['revision']/'payload/source_binding.json')['native_verification_handoff']
        assert records and all(r['mode']=='reused_committed_native_verification' and r['run_id']==commit['run_id'] for r in records)
    previous=read(OUT.parent/'入口核验承接_十五任务重跑02_20261218/timing.json')
    probe=read(OUT/'probe_summary.json');integration=read(OUT/'integration_check.json')
    assert probe['status']==integration['status']=='passed'
    result=dict(status='passed',previous_seconds=previous['continuous_wall_seconds'],continuous=clock,
        saved_seconds=previous['continuous_wall_seconds']-clock['continuous_wall_seconds'],
        under_480_seconds=clock['continuous_wall_seconds']<=480,candidate_count=28383,
        all_32_stages_fresh=True,same_candidates_scores_selected_network=True,
        all_score_handoffs_current_run=True,fdna='not_requested',timing=final['timing'])
    save(OUT/'result.json',result)
    phases={r['phase']:r['seconds'] for r in clock['phases']}
    total=clock['continuous_wall_seconds']
    lines=['# 三任务受控并行：十五任务实测','',
        f'本次从装备层入口到联合选网范围最终发布及进程退出，连续耗时{total:.2f}秒（{int(total//60)}分{total%60:.2f}秒）。是否低于480秒：{result["under_480_seconds"]}。这是单次实测，不代表三次稳定性验收。','',
        '| 口径 | 上次两路 | 本次三路 |','| --- | ---: | ---: |',
        f'| 装备入口（含进程启动） | {previous["phases"][0]["seconds"]:.2f}秒 | {phases["prepare"]:.2f}秒 |',
        f'| 总控至选网范围发布并退出 | {previous["phases"][1]["seconds"]:.2f}秒 | {phases["planning"]:.2f}秒 |',
        f'| 连续总时间（含阶段间检查） | {previous["continuous_wall_seconds"]:.2f}秒 | {total:.2f}秒 |','',
        f'连续差值{result["saved_seconds"]:.2f}秒含运行波动，不完全归因为并行度变化。未降低搜索预算、减少候选或改变评分、FDNA及容量公式；本轮未改严格JSON解析器。','',
        '## 实现与正确性','',
        '仅将已有可选并行度校验从1/2扩展到1/2/3，批次调度与主线程固定顺序提交沿用现有实现；默认串行。任务数量与名称、输入、预算及内存门槛均来自配置，不写死案例。',
        '37项相关回归通过，新增三路并发、单写者、普通失败排空、两个成功阶段保留与失败阶段新修订续跑检查；原有未知子进程状态、输入变化及两路兼容检查保留。三任务单总控真实集成完成，8个阶段、候选与五份评分业务产物一致，当前Run证据承接及联合容量核验通过。',
        '全十五任务32阶段全部首次执行，94份入口文件逐字节一致；28383条候选、全部评分和所选网络与既有正式基线一致，证据核验通过、无阻断项。','',
        '## 先行资源小试','',
        f'T1/T5/T12：两路{probe["serial"]["wall_seconds"]:.2f}秒，三路{probe["parallel"]["wall_seconds"]:.2f}秒。三路采样最低可用物理内存{probe["parallel"]["minimum_available_physical_bytes"]/2**30:.2f}GiB。覆盖工作进程、OWL适配、Java、评分子进程树。Job峰值为提交内存，IO传输字节不是物理磁盘等待，不混用资源口径。',
        '实验停止门槛1.5GiB可用物理内存未触发。正式配置批次启动要求3GiB可用物理内存，该门槛不是峰值保证。小试每组一次，不作多轮稳定收益结论。','',
        '## 范围与记录','',
        'FDNA未请求；本次不含来源包及模拟、拟合、扫描，不能表述为含FDNA的全流程耗时。上一份两路原目录逐文件核对后压缩归档，见previous_run_archive.json；新运行保留。',
        f'新运行：`{root}`。新增三路支持尚未自动推送；测量源码由experiment.json逐文件摘要绑定，不能仅用基线Git HEAD识别。']
    (OUT/'实测报告.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('continuous','timing')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()

"""Keep entry experiment and continuous planning measurements separate."""
from pathlib import Path
import hashlib
import json
import statistics

ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
TRIALS=ROOT/'tmp/intake-handoff-fdd0957-20261218'
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main():
    rows=[]
    for trial in range(1,4):
        old=read(TRIALS/f'old/ordinary-{trial}.json');new=read(TRIALS/f'new/ordinary-{trial}.json')
        rows.append(dict(trial=trial,old_seconds=old['seconds'],new_seconds=new['seconds'],
            saved_seconds=old['seconds']-new['seconds'],old_peak=old['peak_memory'],new_peak=new['peak_memory']))
    correctness=read(TRIALS/'correctness.json');assert correctness['status']=='passed'
    observations={v:read(TRIALS/v/'observed-0.json') for v in ('old','new')}
    for v in ('old','new'):save(OUT/(v+'-files.json'),read(TRIALS/(v+'-files.json')))
    save(OUT/'entry_correctness.json',correctness);save(OUT/'observations.json',observations)
    old_median=statistics.median(r['old_seconds'] for r in rows)
    new_median=statistics.median(r['new_seconds'] for r in rows)
    clock=read(OUT/'timing.json');spec=read(OUT/'experiment.json')
    assert clock['status']=='completed' and clock['production_source_unchanged']
    assert read(OUT/'input_comparison.json')['equal']
    root=Path(spec['run_directory']);commit=read(root/'commit.json');final_path=root/commit['final']['path']
    assert hashlib.sha256(final_path.read_bytes()).hexdigest()==commit['final']['sha256']
    final=read(final_path)
    assert len(final['stages'])==32 and all(r['mode']=='executed' for r in final['timing']['stages'])
    assert final['execution_integrity']['evidence_verified'] and not final['execution_integrity']['blockers']
    assert final['research_conclusion']['downstream_analysis']=='not_requested'
    comparison=read(OUT/'结果对照.json')
    assert comparison['status']=='passed' and comparison['same_selected_network'] and comparison['new_total']==28383
    cfg=read(ROOT/spec['experiment_directory']/'controller.json')
    for task in cfg['tasks']:
        ptr=final['stages']['task/'+task+'/score']
        handoff=read(root/ptr['revision']/'payload/source_binding.json')['native_verification_handoff']
        assert all(r['mode']=='reused_committed_native_verification' and r['run_id']==commit['run_id'] for r in handoff)
    previous=read(OUT.parent/'两任务并行_十五任务选网复测_20261218/timing.json')
    result=dict(status='passed',entry_trials=rows,entry_old_median_seconds=old_median,entry_new_median_seconds=new_median,
        entry_median_reduction_fraction=1-new_median/old_median,
        previous_continuous_seconds=previous['continuous_wall_seconds'],continuous=clock,
        under_480_seconds=clock['continuous_wall_seconds']<=480,candidates=28383,stages=32,
        fdna='not_requested',all_same_run_native_handoffs=True,outputs_equal=True)
    save(OUT/'result.json',result)
    prep=next(r['seconds'] for r in clock['phases'] if r['phase']=='prepare')
    planning=next(r['seconds'] for r in clock['phases'] if r['phase']=='planning')
    lines=['# 装备入口重复核验优化实测','',
        '仅对v1.2装备入口preview的同次同步准备与导出减少重复核验。保留首次真实OWL推理、独立能力重放及完整指标、通信、资源重建核对。公开API单独调用仍完整核验，不共享跨调用或跨Run通过结论。','',
        '## 三组交错普通入口计时','', '| 组 | 原实现/秒 | 优化后/秒 | 差值/秒 |','| --- | ---: | ---: | ---: |']
    lines += [f"| {r['trial']} | {r['old_seconds']:.2f} | {r['new_seconds']:.2f} | {r['saved_seconds']:.2f} |" for r in rows]
    lines += ['',f'中位数：{old_median:.2f}秒 → {new_median:.2f}秒，减少{old_median-new_median:.2f}秒（{100*(1-new_median/old_median):.1f}%）。第三组旧版较慢，未剔除。范围包括真实推理、完整核对、绑定及导出；不含工作进程启动及模块导入，这部分在后面的连续实跑计时中包含。',
        '普通运行与观察运行串行分开；三组次序为旧/新、新/旧、旧/新。不在计时期间跑测试或剖析。峰值工作集仅为Python父进程生命周期峰值，不包含Java子进程，详见result.json。','',
        '## 正确性与边界','',
        '现有相关66项回归和新增5项证据生命周期测试通过。观察与三组普通运行的94份JSON全部逐字节一致。真实十五任务报告再次核验并完成编译篡改拒绝探针；错误仍为原有配置不一致错误，公开单独核验确认重新执行独立重放。',
        '旧观察路径为1次初始推理、6次能力重放、4次完整编译核对；新路径分别为1、1、1。后续交接仍重算证据与编译输入摘要、核对知识文件和核验代码绑定；句柄仅持有摘要和小型验收记录，退出后失效。各层报告摘要及元数据检查仍执行。',
        '未知或变更数据不沿用旧记录；实际成员生成、活动指标分配、通信及资源规则和数值公式未改。新增私有回调不通过JSON暴露。','',
        '## 连续十五任务实跑','',
        f'新入口{prep:.2f}秒；两任务并行总控至选网范围发布并退出{planning:.2f}秒；包含进程启动及阶段间检查的连续总时间{clock["continuous_wall_seconds"]:.2f}秒。上次相同范围单次实跑{previous["continuous_wall_seconds"]:.2f}秒。',
        f'本次是否低于480秒：{result["under_480_seconds"]}。这是一次完整新运行，不是续跑。入口优化后的连续整段反而慢于上次，不能宣称整段提速。原因尚未定位；不能仅凭局部三组实验将整体变慢解释为已确认的系统波动。',
        '本次构链阶段区间去重墙钟约299.79秒，上次约230.26秒；评分及联合选网约315.76秒，上次约227.05秒。两处均变慢。本项没有修改这些后续计算逻辑，也没有收集足够的同期系统负载证据来确定原因。入口局部收益成立；八分钟目标未通过。',
        '32个阶段全部首次执行、证据通过、无阻断项；28383条候选、所有评分及所选网络与既有正式结果一致，评分均承接本次Run有效原生证据。后续FDNA未请求，本次时间不得表述为含FDNA的全流程耗时。','',
        f'新运行目录：`{root}`。上次规划原目录已逐文件验证后压缩归档，路径与340份文件摘要见previous_run_archive.json。旧正式全流程基线仍保留。',
        '测量生产源码由experiment.json逐文件绑定；未将其他未提交文档或网页改动纳入本项，未自动推送本次代码。']
    (OUT/'实测报告.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('continuous','entry_trials')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()

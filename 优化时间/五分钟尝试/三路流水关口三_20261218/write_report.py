"""Build the final report from all six ordinary timings, not the fastest run."""
from pathlib import Path
import json,statistics
HERE=Path(__file__).resolve().parent
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def main():
    state=read(HERE/'status.json');assert state['status']=='completed' and len(state['completed'])==6
    pairs=state['pairs'];assert len(pairs)==3
    resources=[read(HERE/f'pair-{i}-resources.json')['rows'] for i in (1,2,3)]
    assert all(read(HERE/f'pair-{i}-comparison.json')['status']=='passed' for i in (1,2,3))
    for row in state['completed']:
        archived=read(HERE/row['label']/'archive.json');assert archived['verified'] and Path(archived['archive']).is_file()
    table='\n'.join(f"| {p['pair']} | {'→'.join(p['order'])} | {p['batch']:.2f} | {p['pipeline']:.2f} | {p['saved']:.2f} |" for p in pairs)
    stage_table='\n'.join(f"| {i} | {r[0]['task_stage_span_seconds']:.2f} | {r[1]['task_stage_span_seconds']:.2f} | {r[0]['task_stage_span_seconds']-r[1]['task_stage_span_seconds']:.2f} |" for i,r in enumerate(resources,1))
    planning=[r[0]['task_stage_span_seconds']-r[1]['task_stage_span_seconds'] for r in resources]
    evidence=dict(all_three_business_comparisons_passed=True,all_archives_verified=True,
        pairs=pairs,batch_median=state['batch_median'],pipeline_median=state['pipeline_median'],
        paired_median_saved=state['paired_median_saved'],planning_saved=planning,
        planning_median_saved=statistics.median(planning),
        all_full_faster=state['all_pairs_faster'],all_planning_faster=all(t>0 for t in planning),
        production_promoted=False,formal_full_scan=False,under_300=state['all_pipeline_under_300'])
    save=HERE/'acceptance-summary.json';save.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    retained=state['all_pairs_faster'] and all(t>0 for t in planning)
    text=f'''# 三路流水调度关口三：三对完整交错计时

执行日期：2026-12-18至2026-12-19（北京时间）。用户授权推送并继续下一阶段；关口二已推送96bc1a5。关口三按既定三对顺序执行完毕，六次首次完整运行均通过；未改变生产默认调度。

## 结论

{'三对完整耗时及规划阶段均改善，可保留为已验证的实验候选，值得后续通过显式配置集成。' if retained else '收益不够一致，暂不应作为生产优化推广。'}旧版中位数{state['batch_median']:.2f}秒，流水版中位数{state['pipeline_median']:.2f}秒；配对节省中位数{state['paired_median_saved']:.2f}秒，规划跨度节省中位数{statistics.median(planning):.2f}秒。这是一台机器、同一案例、三对有限样本，不构成任意案例的提速保证。

五分钟目标{'已达到' if state['all_pipeline_under_300'] else '尚未达到'}。流水中位数距300秒仍差{max(0,state['pipeline_median']-300):.2f}秒，不能指望本项调度改动解决全部差距。

## 连续首次运行

| 对次 | 顺序 | 旧批次/秒 | 流水/秒 | 配对减少/秒 |
| --- | --- | ---: | ---: | ---: |
{table}

旧版范围{state['batch_range'][0]:.2f}～{state['batch_range'][1]:.2f}秒，流水范围{state['pipeline_range'][0]:.2f}～{state['pipeline_range'][1]:.2f}秒。未丢弃较慢运行，未用续跑或局部窗口替换完整时间。

## 调度对应区间

| 对次 | 旧任务跨度/秒 | 流水任务跨度/秒 | 减少/秒 |
| --- | ---: | ---: | ---: |
{stage_table}

完整时间还包含入口、选网、来源处理及拟合的自然波动，不能将总差全部归因于调度。阶段跨度是墙钟区间；action累计工作进程秒、逐任务等待累计与主线程验收累计不能直接相加或当作墙钟收益。

## 正确性和范围

每轮从原始装备输入开始，到40阶段、全部规划评分及联合选网、来源处理、1440行样本、两模型180次局部拟合和2160起点、T5侦察SE=37.5单点、报告及Run提交结束。沿用已批准交互初始化范围，不是正式全扫描；没有为提速删减本轮约定范围。

三对均核对输入字节、28383候选及其顺序、每任务五份评分和七份联合选网产物一致，模拟样本字节一致，全部拟合参数/预测/起点尝试/诊断按已登记来源身份边界比较一致，单点结果除耗时外一致。没有放宽数值容差。各评分均承接其本次Run已提交原生核验证据。源码冻结与生产文件未变化检查通过，最终证据核验通过、无阻断。

关口二已完成的三任务旧资源模型、34项状态机及适配测试、真实普通失败后排空和显式续跑仍为本候选边界证据；关口三不伪称重新执行了新的故障注入。

## 资源、提交和证据

每轮保留进程树资源采样，流水事件逐行持久化及磁盘重放；三路上限和现有内存准入门槛不变。单写者、父提交身份和证据验收保持。详细资源、action、验收提交、准入情况见各pair-resources.json。采样最大值可能漏掉短命进程，不称为绝对峰值；准入门槛不是资源预留。

逐对差分完成后对完整产物做无损归档，逐文件SHA256与原目录再次核对，确认锁未持有后删除展开目录。六份ZIP及完整文件摘要位于D:/formation-runs/verified-archives/，本目录各运行标签archive.json可查。归档和后验差分在计时之后；最终产物未被删减，只改变留存方式。旧FDNA复制B两份产物也已同法归档，未改变历史结果。

## 后续边界

本轮完成关口三计时与差分，保留实验实现；生产默认仍为批次调度。后续集成应采用通用、显式调度配置和原有资源准入，不写死十五任务数量、名称或路径。拟合并行、来源消费者复用、选网算法及更高并发没有混入本次实验，不以本项通过推定它们已获验证。
'''
    (HERE/'验收报告.md').write_text(text,encoding='utf-8')
    print(json.dumps(evidence,ensure_ascii=False,indent=2))
if __name__=='__main__':main()

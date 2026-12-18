"""Summarize planning-only run; no FDNA or local-task extrapolation."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    spec=read(OUT/'experiment.json');clock=read(OUT/'timing.json')
    assert clock['status']=='completed' and clock['production_source_unchanged']
    assert read(OUT/'input_comparison.json')['equal']
    root=Path(spec['run_directory']);commit=read(root/'commit.json');final_path=root/commit['final']['path']
    assert sha(final_path)==commit['final']['sha256'];final=read(final_path)
    assert final['stages']==commit['stages'] and len(final['stages'])==32
    assert final['research_conclusion']['downstream_analysis']=='not_requested'
    assert final['execution_integrity']['evidence_verified'] and not final['execution_integrity']['blockers']
    assert all(r['mode']=='executed' for r in final['timing']['stages'])
    comparison=read(OUT/'结果对照.json')
    assert comparison['status']=='passed' and comparison['same_selected_network'] and comparison['new_total']==28383
    config=read(ROOT/spec['experiment_directory']/'controller.json')
    modes=[]
    for task in config['tasks']:
        pointer=final['stages']['task/'+task+'/score']
        source=read(root/pointer['revision']/'payload/source_binding.json')
        modes.extend(source['native_verification_handoff'])
    assert all(r['mode']=='reused_committed_native_verification' and r['run_id']==commit['run_id'] for r in modes)
    baseline=read(ROOT/spec['baseline_controller']);old_root=Path(baseline['run_directory']);old_commit=read(old_root/'commit.json')
    old=read(old_root/old_commit['final']['path'])
    old_measure=read(ROOT/'优化时间/八分钟尝试/评分步骤身份_十五任务复测_20261217/测量结果.json')
    old_controller_to_joint=old['timing']['input_to_joint_network_wall_seconds']
    new_controller_to_joint=final['timing']['input_to_joint_network_wall_seconds']
    old_prefix=old_measure['preparation_seconds']+old_measure['interphase_seconds']+old_controller_to_joint
    prep=next(r['seconds'] for r in clock['phases'] if r['phase']=='prepare')
    new_prefix=prep+clock['nonphase_seconds']+new_controller_to_joint
    result=dict(status='passed',requested_scope='fresh equipment intake through accepted joint selection',
        continuous_published_scope_seconds=clock['continuous_wall_seconds'],current_to_joint_stage_estimate_seconds=new_prefix,
        previous_to_joint_stage_estimate_seconds=old_prefix,previous_controller_to_joint_seconds=old_controller_to_joint,
        current_controller_to_joint_seconds=new_controller_to_joint,preparation_seconds=prep,
        planning_run_finalization_additional_seconds=clock['continuous_wall_seconds']-new_prefix,
        candidate_count=28383,stages=32,same_candidates_scores_and_selected_network=True,
        all_handoffs_same_run=True,fdna='not_requested',under_480_seconds=clock['continuous_wall_seconds']<=480,
        timing=final['timing'],source_sha256=spec['code'])
    save=lambda p,v:p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    save(OUT/'result.json',result)
    def fmt(t):return f'{int(t//60)}分{t%60:05.2f}秒'
    lines=['# 两任务受控并行：十五任务选网前实跑','',
        f'本次从装备层输入入口开始连续计时，到选网范围的权威运行记录提交并进程退出，共{fmt(clock["continuous_wall_seconds"])}。不运行后续来源包、FDNA模拟、拟合或扫描。','',
        '| 口径 | 上次串行 | 本次两任务并行 |','| --- | ---: | ---: |',
        f'| 装备入口准备 | {fmt(old_measure["preparation_seconds"])} | {fmt(prep)} |',
        f'| 总控启动计时至联合选网阶段提交 | {fmt(old_controller_to_joint)} | {fmt(new_controller_to_joint)} |',
        f'| 装备入口至选网阶段提交（按阶段记录重建） | 约{fmt(old_prefix)} | 约{fmt(new_prefix)} |',
        f'| 本次选网范围发布完成的连续墙钟 | 上次没有独立截断计时 | {fmt(clock["continuous_wall_seconds"])} |','',
        '阶段重建不含无法单独分离的解释器启动/退出开销；本次连续墙钟还包括选网之后对32阶段的最终复核及运行记录提交。不得拿旧16分13.95秒的全链路时间直接与本次选网范围相比，FDNA部分的省略不算并行收益。','',
        '## 结果','',
        '32个请求阶段均首次执行，证据核验通过、无阻断项。28383条候选、全部评分和所选网络与上次一致。最终联合容量独立核验保留。所有评分均承接同一个本次Run的有效原生核验证据，未回退重做OWL，也未缓存跨Run通过结论。',
        f'本次是否达到包含装备入口及最终提交的480秒门槛：{result["under_480_seconds"]}。单次实测仍包含缓存和系统负载波动，不承诺每次相同。','',
        '## 实现','',
        '可选task_parallelism配置限定1或2个任务；未配置时仍串行。每批先并行原生计算，再并行评分；工作线程仅执行隔离目录中的阶段动作，主线程固定顺序验收、发布及修改commit/状态。失败时等待所有已启动子进程树退出，保留独立成功阶段；子进程状态不确定仍阻断。',
        '阶段计时增加区间去重，避免并行区间累加冒充实际墙钟。配置中的可用物理内存门槛在批次开始时检查，它不是分配额度或峰值保证。',
        '新增--until joint_network选项只结束并发布规划范围，明确标记FDNA未请求；与完整分析使用不同运行目录，避免把部分运行说成全流程完成。','',
        '## 先行验证','',
        'T12/T15真实原生加评分小试：串行79.849秒、两任务50.978秒。资源观测覆盖工作进程、OWL适配、Java和评分子进程树；两任务期间可用物理内存采样最低约4.29GiB，Job峰值为提交内存，不冒充物理RSS。',
        '两任务单权威总控集成检查通过，6个请求阶段，约59.022秒；候选和评分与原正式记录一致。同组小试仅一次，不当作普遍加速保证。',
        '相关控制器、范围绑定、发布、续跑和计时回归58项及新增范围策略测试通过；批次测试覆盖并行重叠、主线程单写者、普通失败/成功保留、重试复用、未知子进程状态优先、依赖拒绝和输入变化拒绝。','',
        '## 编辑器与源码整理','',
        '已新增.vscode/settings.json，排除生成物、临时目录、旧交付包和环境的工作区扫描，新增根目录源码与生成物索引.md。不删除生产源码；编辑器排除本身不计作规划提速。','',
        f'本次目录：`{root}`。参数、日志、代码字节绑定、输入与业务结果对照在本报告同目录。发布提交以Git记录为准；测量时尚未提交，测量实现由experiment.json的逐文件SHA-256识别，不能只用当时的旧Git HEAD识别。']
    (OUT/'复测报告.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('timing','source_sha256')},ensure_ascii=False,indent=2))


if __name__=='__main__':main()

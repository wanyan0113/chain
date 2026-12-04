"""CLI for selected-member functional-network analysis (no special case paths)."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from .contracts import require, read_json, read_report_json
from .member_network import compile_selected_network
from .member_criticality import analyze, draft_config


def _load_report(path, entry):
    if path.suffix.lower() != '.zip':
        require(entry is None, '--report-entry is only used for ZIP reports')
        return read_report_json(path)
    with ZipFile(path) as archive:
        require(entry is not None and entry in archive.namelist(), 'ZIP source requires an explicit --report-entry')
        require(archive.getinfo(entry).file_size <= 128*1024*1024, 'ZIP report exceeds source size limit')
        # No extraction or interpretation of archive filenames as local paths.
        data = archive.read(entry)
    return json.loads(data.decode('utf-8-sig'), parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite JSON: '+value)))


def summary_lines(graph, report, recovery=None):
    baseline = report['baseline'];rows=report['rankings']['paper_member_R']
    lines = ['# 成员网络关键节点与失效分析', '',
             f"状态：{report['status']}；来源：{graph['source_kind']}；使用{len(report['used_members'])}个实际成员。",
             '这是成员功能关系分析，不是FDNA拟合。概率来自单独声明，不从精度、费用或FDNA参数推导。', '',
             '## 第一阶段 独立功能关系抽样', '',
             f"论文结构链：{len(report['structural_chains'])}条；来源已验证执行链：{len(report['frozen_execution_chains'])}条。",
             f"结构搜索完整：{report['search']['complete']}；抽样／枚举状态数：{report['sampling']['realized_states']}。",
             f"论文结构目标效能：{baseline['paper_structure']['weighted_target_effectiveness']:.6f}；固定执行目标效能：{baseline['frozen_execution']['weighted_target_effectiveness']:.6f}。",
             '固定网链少时会出现并列；同一成员在同一条链中承担多个角色，只计一次成员链贡献。', '',
             '| 实际成员 | 角色编号 | 论文成员R排名 | 论文成员R | 固定执行成员R | 固定执行效能损失 |',
             '| --- | --- | ---: | ---: | ---: | ---: |']
    identities={m['id']:m['role_ids'] for m in graph['members']}
    for row in rows:
        m=row['member'];loss=report['removals'][m]['expected_loss']['frozen_execution']['effectiveness_loss']
        lines.append(f"| {m} | {' / '.join(identities[m])} | {row['rank']} | {row['value']:.6f} | {baseline['frozen_execution']['member_R'][m]:.6f} | {loss:.6f} |")
    lines += ['', '## 第二阶段A 固定网整成员失效', '',
              '下表将该成员视为整个固定方案期间不可用，且先令所有关系均可用，以单独显示任务损失；不调用备用。它不等于某一发现时刻的故障。', '',
              '| 失效成员 | 受影响任务 | 仍可完成任务 |', '| --- | --- | --- |']
    for m in report['used_members']:
        fixed=report['removals'][m]['all_relations_available']
        lines.append(f"| {m} | {'、'.join(fixed['affected_tasks']) or '无'} | {'、'.join(fixed['completed_tasks']) or '无'} |")
    if recovery:
        lines += ['', '## 第二阶段B 同一发现时刻下的固定方案与恢复对照', '',
                  f"发现时刻：{recovery['scenario']['observed_at_s']}秒。复用已有恢复引擎与独立验证，不把候选并集当成同时可执行网络。", '',
                  '| 成员失效 | 同时刻固定网无法完成任务 | 恢复状态 | 完成时刻/秒 | 累计费用/原单位 | 额外费用/原单位 |',
                  '| --- | --- | --- | ---: | ---: | ---: |']
        for row in recovery['rows']:
            best=row.get('selected_recovery',{})
            lines.append(f"| {row['member']} | {'、'.join(row['fixed_at_same_event']['unable_to_complete_tasks']) or '无'} | {row['recovery_status']} | {best.get('completion_time_s','—')} | {best.get('cumulative_cost','—')} | {best.get('additional_cost','—')} |")
    if 'structural_comparison' in report:
        c=report['structural_comparison']
        lines += ['', '## 结构指标对照', '',
            '结构投影合并同一物理成员，重新合并每个任务的目标源与汇，并展开路径中继。投影中的路径或环不代表新增可执行方案。',
            '度为入度加出度；强度为入出关系权重之和；介数采用有向无权最短路。环介数依据文献[11]式(1)，另用依赖距离及环长影响因子计算活动环路综合重要度。物理成员与目标闭合投影属于本程序的适配。',
            '所有移除曲线使用相同抽样状态、任务权重和初始静态排名；并列仅按成员编号决定展示及移除次序，因此不能据单一并列次序证明方法优劣。',
            f"简单环搜索完整：{c['cycle_search']['complete']}；找到{len(c['cycles'])}个环。触限时环占比及其排名为暂定。", '',
            '| 方法 | 初始排名（同名次表示并列） |', '| --- | --- |']
        for key,label in [('paper_member_R','论文R'),('member_degree','度'),('member_strength','节点强度'),('directed_betweenness','介数'),('loop_betweenness','环介数'),('activity_loop_importance','活动环路综合重要度')]:
            if key in report['rankings']:
                lines.append('| '+label+' | '+'；'.join(f"{r['member']}：{r['rank']}" for r in report['rankings'][key])+' |')
        lines += ['', '逐次移除效能见 `centrality_deletion.csv`，每次整成员移除其全部角色，固定执行与论文结构口径分列。']
    lines += ['', '## 解释范围', '',
              '目标效能是按声明权重汇总的模型内有效链存在指标，不是真实任务成功率。蒙特卡罗结果为样本均值；精确枚举也仅针对声明的概率模型。',
              '论文七类模板未覆盖的来源流程，仍可在固定执行链口径下分析，不自动判为任务不可完成。结构搜索触限时，其链数与效能只是已找到子集的下界，排名为暂定。',
              'R排名与节点移除损失不同；累计移除曲线另见JSON。静态失效与运行中保留已完成工作的恢复对照必须分开解释。',
              '成员物理聚合、角色实例展开及中继作为链资源是明确的建模扩展，不冒称原文逐字复现。']
    return lines


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-report',type=Path,required=True)
    parser.add_argument('--report-entry')
    parser.add_argument('--interaction-scope',choices=['role_pair','activity_instance'],required=True)
    parser.add_argument('--prepare',action='store_true',help='write a graph and incomplete probability/weight template, do not analyze')
    parser.add_argument('--config',type=Path)
    parser.add_argument('--recovery-scenario',type=Path)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args(argv)
    require(not args.output_dir.exists(), 'output directory already exists')
    require(args.prepare or args.config is not None, 'analysis requires an explicit probability and weight configuration')
    require(not args.prepare or args.config is None and args.recovery_scenario is None, 'prepare does not run analysis or recovery')
    code_binding={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in
        ['member_analysis.py','member_network.py','member_criticality.py','member_centrality.py','member_analysis_verify.py',
         'criticality_recovery.py','failure_recovery.py','failure_recovery_verify.py']}
    normal=_load_report(args.source_report,args.report_entry)
    graph=compile_selected_network(normal,interaction_scope=args.interaction_scope)
    report=recovery=None;recovery_reports={}
    if not args.prepare:
        config=read_json(args.config,allow_finite_floats=True)
        report=analyze(graph,config)
        from .member_analysis_verify import verify_member_analysis
        report['independent_verification']=verify_member_analysis(graph,report)
        require(report['independent_verification']['status']=='passed', 'member analysis independent verification failed: '+report['independent_verification'].get('reason',''))
        if args.recovery_scenario:
            from .criticality_recovery import compare_recovery
            recovery,recovery_reports=compare_recovery(normal,graph,report,
                read_json(args.recovery_scenario,allow_finite_floats=True),
                progress=lambda member,status:print(json.dumps(dict(member=member,recovery_status=status),ensure_ascii=False),flush=True))
    args.output_dir.mkdir(parents=True)
    def save(name,value):
        path=args.output_dir/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')
    save('functional_network.json',graph)
    if args.prepare:
        save('待填写分析配置.json',draft_config(graph))
        (args.output_dir/'README.md').write_text('# 分析输入草案\n\n尚未运行分析。请填写任务权重、逐类型／逐边概率及来源，再使用--config运行。缺失值不会自动补0或补1。\n',encoding='utf8')
    else:
        save('analysis.json',report)
        if 'structural_comparison' in report:
            save('structural_comparison.json',report['structural_comparison'])
            activity=report['structural_comparison'].get('activity_loop')
            if activity:
                save('reference11_activity_loop.json',activity)
                fields=['member','loop_counts','loop_betweenness','relative_importance','impact_factor','importance','normalized_importance']
                with (args.output_dir/'activity_loop_metrics.csv').open('w',encoding='utf-8-sig',newline='') as file:
                    writer=csv.DictWriter(file,fieldnames=fields);writer.writeheader()
                    writer.writerows(dict(member=m,**{k:activity[k][m] for k in fields[1:]}) for m in report['used_members'])
            with (args.output_dir/'centrality_ranking.csv').open('w',encoding='utf-8-sig',newline='') as file:
                writer=csv.DictWriter(file,fieldnames=['method','member','rank','value']);writer.writeheader()
                for method,rows in report['rankings'].items():
                    writer.writerows(dict(method=method,**row) for row in rows)
            with (args.output_dir/'centrality_deletion.csv').open('w',encoding='utf-8-sig',newline='') as file:
                writer=csv.DictWriter(file,fieldnames=['method','removed_count','removed_members','paper_structure','frozen_execution']);writer.writeheader()
                for method,points in report['deletion_curves'].items():
                    for point in points:writer.writerow(dict(method=method,removed_count=len(point['removed_members']),
                        **{**point,'removed_members':' / '.join(point['removed_members'])}))
        with (args.output_dir/'member_ranking.csv').open('w',encoding='utf-8-sig',newline='') as file:
            writer=csv.DictWriter(file,fieldnames=['member','rank','value']);writer.writeheader();writer.writerows(report['rankings']['paper_member_R'])
        if recovery:
            save('recovery_comparison.json',recovery)
            for member,value in recovery_reports.items():
                path=args.output_dir/'recovery'/(sha_name(member)+'.zip');path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(value)
            with (args.output_dir/'recovery_comparison.csv').open('w',encoding='utf-8-sig',newline='') as file:
                fields=['member','recovery_status','fixed_unable_tasks','completion_time_s','completion_delay_s','recovery_latency_s','cumulative_cost','additional_cost']
                writer=csv.DictWriter(file,fieldnames=fields);writer.writeheader()
                for row in recovery['rows']:
                    best=row.get('selected_recovery',{})
                    writer.writerow(dict(member=row['member'],recovery_status=row['recovery_status'],
                        fixed_unable_tasks=' / '.join(row['fixed_at_same_event']['unable_to_complete_tasks']),
                        **{k:best.get(k) for k in fields[3:]}))
        (args.output_dir/'summary.md').write_text('\n'.join(summary_lines(graph,report,recovery))+'\n',encoding='utf8')
    save('manifest.json',dict(source_file_sha256=hashlib.sha256(args.source_report.read_bytes()).hexdigest(),
         source_entry=args.report_entry,implementation_sha256=code_binding,
         files={str(p.relative_to(args.output_dir)).replace('\\','/'):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in args.output_dir.rglob('*') if p.is_file()}))
    print(json.dumps(dict(status='prepared_not_run' if args.prepare else report['status'],output_dir=str(args.output_dir),
                          structural_chains=None if report is None else len(report['structural_chains']),
                          recovery_scenarios=len(recovery_reports)),ensure_ascii=False))
    return 0


def sha_name(value):
    from .joint_identity import sha
    return sha(value)[:24]


if __name__=='__main__':main()

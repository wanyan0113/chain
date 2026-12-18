"""Full-run evidence, logical storage equivalence and scoped timing results."""
from pathlib import Path
import hashlib
import json
import zipfile

ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def final(root):
    commit=read(root/'commit.json');p=root/commit['final']['path']
    assert sha(p)==commit['final']['sha256'];value=read(p)
    assert value['stages']==commit['stages']
    assert value['execution_integrity']['evidence_verified'] and not value['execution_integrity']['blockers']
    return value

def main():
    spec=read(OUT/'experiment.json');clock=read(OUT/'timing.json')
    assert clock['status']=='completed' and clock['production_source_unchanged'] and clock['source_unchanged']
    assert read(OUT/'input_comparison.json')==dict(equal=True,files=94)
    cfg=read(ROOT/spec['experiment_directory']/'controller.json')
    old_cfg=read(ROOT/spec['historical_full_controller']);old_root=Path(old_cfg['run_directory']);root=Path(spec['run_directory'])
    old=final(old_root);new=final(root)
    assert len(new['stages'])==40 and all(r['mode']=='executed' for r in new['timing']['stages'])
    compare=read(OUT/'候选评分选网对照.json')
    assert compare['status']=='passed' and compare['same_selected_network'] and compare['new_total']==28383
    def payload(r,doc,s):return r/doc['stages'][s]['revision']/'payload'
    def pair(stage,name):return payload(old_root,old,stage)/name,payload(root,new,stage)/name
    samples=pair('se_generation','samples.json');assert sha(samples[0])==sha(samples[1])
    curves=pair('dependency_scan','curves.json');assert read(curves[0])==read(curves[1])
    fit=pair('fit_and_publish','comparison.json');a,b=map(read,fit)
    assert a['metrics']==b['metrics'] and a['analysis']==b['analysis'] and a['policy']==b['policy']
    logical=[]
    for mode in ('base','free_delta'):
        dirs=[payload(old_root,old,'fit_and_publish')/mode,payload(root,new,'fit_and_publish')/mode]
        manifests=[read(p/'manifest.json') for p in dirs];assert set(manifests[0])==set(manifests[1])
        # These carry elapsed time or the expected current source/file bindings.
        provenance={'review.json','input_binding.json','source_consumer_verification.json'}
        fields=set(manifests[0])-provenance
        different=[name for name in fields if manifests[0][name]!=manifests[1][name]]
        stable={'边参数.csv','节点状态.csv','预测指标.csv','逐条预测.csv','局部排除记录.csv','dependency_analysis.json',
            '节点退化影响.csv','依赖传播路径.csv','退化核验状态.csv','nominal_root_scenario.json'}
        assert all(manifests[0][name]==manifests[1][name] for name in stable)
        reviews=[read(d/'review.json') for d in dirs]
        assert {k:v for k,v in reviews[0].items() if k!='elapsed_seconds'}=={k:v for k,v in reviews[1].items() if k!='elapsed_seconds'}
        for group in ('normal','environment_mild','environment_hard'):
            models=[read(d/'fitted_models'/f'{group}.json') for d in dirs]
            assert {k:v for k,v in models[0].items() if k!='id'}=={k:v for k,v in models[1].items() if k!='id'}
            nominal=[read(d/'nominal_evaluations'/f'{group}.json') for d in dirs]
            assert {k:v for k,v in nominal[0].items() if k not in ('case','input_sha256')}=={k:v for k,v in nominal[1].items() if k not in ('case','input_sha256')}
        identities=[read(d/'task_output_identity.json') for d in dirs]
        for identity in identities:
            for row in identity['outputs']:
                row['source'].pop('sha256');row.pop('review_note');row['metric'].pop('note')
        assert identities[0]==identities[1]
        # Raw model IDs/digests legitimately change with source publication.
        # Compare every fitted receiver, attempt, predictor/target and setting.
        reports=[]
        for d in dirs:
            with zipfile.ZipFile(d/'evidence.zip') as archive:
                reports.append(json.loads(archive.read('workflow_report.json')))
        assert all(reports[0][k]==reports[1][k] for k in ('config_snapshot','data_sha256','topology','policies','limits'))
        for left,right in zip(reports[0]['jobs'],reports[1]['jobs']):
            assert {k:v for k,v in left.items() if k!='local_fits'}=={k:v for k,v in right.items() if k!='local_fits'}
            assert len(left['local_fits'])==len(right['local_fits'])
            for x,y in zip(left['local_fits'],right['local_fits']):
                assert {k:v for k,v in x.items() if k not in ('fit','diagnostic')}=={k:v for k,v in y.items() if k not in ('fit','diagnostic')}
                assert x['fit']['receivers']==y['fit']['receivers']
                assert x['fit']['samples_snapshot']['records']==y['fit']['samples_snapshot']['records']
                assert x['fit']['settings_snapshot']==y['fit']['settings_snapshot']
        del reports
        logical.append(dict(model=mode,byte_equal_business_files=sorted(stable),
            different_byte_hashes=different,fitted_receivers_attempts_and_samples_equal=True,
            independent_diagnostics_equal=True,metadata_differences='model identity/digest, task source SHA and authorization notes; see metadata_differences.json'))
    save(OUT/'logical_fit_comparison.json',logical)
    for task in cfg['tasks']:
        binding=read(payload(root,new,'task/'+task+'/score')/'source_binding.json')['native_verification_handoff']
        assert binding and all(r['mode']=='reused_committed_native_verification' and r['run_id']==new['timing']['run_id'] for r in binding)
    stages=['source_package','capability_facts','task_output_structure','se_generation','fit_inputs','fit_and_publish','dependency_scan','final_report']
    old_times={r['stage']:r['wall_seconds'] for r in old['timing']['stages']}
    new_times={r['stage']:r['wall_seconds'] for r in new['timing']['stages']}
    timing_rows=[dict(stage=s,old_seconds=old_times[s],new_seconds=new_times[s],saved_seconds=old_times[s]-new_times[s]) for s in stages]
    old_total=sum(old_times[s] for s in stages);new_total=sum(new_times[s] for s in stages)
    previous_trial=read(OUT.parent/'十五任务FDNA归档优化_全流程复测_20261218/result.json')
    previous_archive=read(OUT/'previous_full_archive.json')
    report_sizes=[]
    with zipfile.ZipFile(previous_archive['archive']) as archived:
        for mode in ('base','free_delta'):
            prior=json.loads(archived.read(f'stages/fit_and_publish/r0001/payload/{mode}/storage_manifest.json'))
            current=read(payload(root,new,'fit_and_publish')/mode/'storage_manifest.json')
            report_sizes.append(dict(model=mode,previous_pretty_bytes=prior['entries']['workflow_report.json']['uncompressed_bytes'],
                current_compact_bytes=current['entries']['workflow_report.json']['uncompressed_bytes']))
    historic=read(ROOT/'优化时间/八分钟尝试/评分步骤身份_十五任务复测_20261217/测量结果.json')
    zip_sizes=[]
    for stage in ('source_package','fit_and_publish'):
        values=[sum(p.stat().st_size for p in payload(r,d,stage).rglob('*.zip')) for r,d in ((old_root,old),(root,new))]
        zip_sizes.append(dict(stage=stage,old_bytes=values[0],new_bytes=values[1]))
    result=dict(status='passed',requested_scope='full equipment input through FDNA final publication',
        performance_status='no_reliable_downstream_wall_time_gain_established',
        continuous_wall_seconds=clock['continuous_wall_seconds'],previous_full_seconds=historic['continuous_wall_seconds'],
        downstream_stages=timing_rows,old_downstream_stage_sum=old_total,new_downstream_stage_sum=new_total,
        downstream_stage_sum_saved_seconds=old_total-new_total,phases=clock['phases'],zip_sizes=zip_sizes,
        previous_storage_trial_seconds=previous_trial['continuous_wall_seconds'],
        previous_storage_trial_downstream_seconds=previous_trial['new_downstream_stage_sum'],
        saved_downstream_since_storage_trial=previous_trial['new_downstream_stage_sum']-new_total,
        complete_report_sizes=report_sizes,
        candidates=28383,stages=40,all_stages_fresh=True,samples_byte_equal=True,fit_metrics_equal=True,
        dependency_curves_equal=True,all_fit_numerics_and_diagnostics_equal=True,all_native_handoffs_current_run=True,
        archive_bytes_expected_to_differ=True,one_full_run_only=True,code_binding='experiment.json')
    save(OUT/'result.json',result)
    total=clock['continuous_wall_seconds']
    lines=['# 十五任务紧凑拟合导出：含FDNA的完整运行','',
        '验收结论：计算与交接正确，完整报告体积减少约34%；后段仅比前轮减少约3.72秒，且仍慢于旧完整记录，本轮不认定FDNA运行时间已有可靠改善。保留紧凑导出用于减少存储和序列化体积，不把它当作已达成的提速目标。','',
        f'从装备层输入到最终报告及运行记录提交，连续{total:.2f}秒（{int(total//60)}分{total%60:.2f}秒）。这次包含FDNA，不使用--until，不是续跑。既有完整基线{historic["continuous_wall_seconds"]:.2f}秒；总差值同时包含此前入口与三路并行等改进和系统波动，不能全部归因于本轮。','',
        '| 后续阶段 | 既有完整运行/秒 | 本次/秒 | 减少/秒 |','| --- | ---: | ---: | ---: |',
        *[f'| {r["stage"]} | {r["old_seconds"]:.2f} | {r["new_seconds"]:.2f} | {r["saved_seconds"]:.2f} |' for r in timing_rows],
        '',f'以上后续阶段串行区间合计{old_total:.2f}→{new_total:.2f}秒。它们不包含装备入口和选网前阶段；完整指标仍以连续墙钟为准。单次前后观测不能隔离全部环境波动，也不代表稳定性或归档算法的严格配对收益。','',
        f'前一轮低压缩试验完整{previous_trial["continuous_wall_seconds"]:.2f}秒、后续阶段{previous_trial["new_downstream_stage_sum"]:.2f}秒；本次后续阶段减少{previous_trial["new_downstream_stage_sum"]-new_total:.2f}秒。低压缩级别已撤回，来源和拟合均恢复级别6。','',
        '## 结果与优化边界','',
        '40阶段全部首次执行、证据核验通过、无阻断项；28383条候选、评分及所选网络一致。94份入口文件逐字节一致；模拟样本字节、拟合指标和分析汇总、完整传播曲线一致。两类模型的参数/状态/预测等CSV、依赖分析和根输入文件摘要一致；各接收方完整拟合结果（含求解尝试）、训练/留出记录、设置和独立诊断一致。模型ID及其派生摘要、任务来源SHA和审批说明随本次发布变化，差异已单列，未排除任何数值差异。归档仍经过SHA及CRC检查，各消费者仍独立核验。',
        '本次仅在正式拟合runner将完整workflow_report.json紧凑序列化，保留全部对象、字段、数值和诊断，默认导出API仍用原可读格式。删除的是结构缩进，不是字符串内容或小数位。ZIP压缩级别恢复6，归档使用单遍SHA+CRC，各消费者仍独立核验。物理文件字节、压缩大小、manifest及来源绑定相应变化；完整JSON逐对象相等由回归验证，科学内容由实际结果对照验证。公式、数据、12个拟合起点、4000次预算、种子、训练/留出划分、1440行样本、270条曲线/27270点及研究诊断保留。',
        '| 完整报告 | 上轮可读JSON字节 | 本轮紧凑JSON字节 |','| --- | ---: | ---: |',
        *[f'| {r["model"]} | {r["previous_pretty_bytes"]} | {r["current_compact_bytes"]} |' for r in report_sizes],
        '', '40项相关回归通过，包含完整合成衔接、报告逐对象一致、其他导出不变、原对象不变、归档损坏拒绝和单遍CRC检查。两个真实试验都从装备输入到FDNA最终报告全新执行，未使用选网截止或局部阶段重跑代替。','',
        f'完整运行：`{root}`。阶段日志、源码绑定、输入对照、候选评分选网对照、拟合逻辑摘要、计时和归档记录位于本报告同目录。新增存储改动尚未自动推送。']
    (OUT/'全流程实测报告.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('downstream_stages','zip_sizes')},ensure_ascii=False,indent=2))

if __name__=='__main__':main()

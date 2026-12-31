"""Explicit fitted-model initialization scope; not a full sweep acceptance."""
from pathlib import Path
import math
from fdna.formation_source import parse,file_hash,require
from fdna.formation_publication import verify,read_manifest
from fdna.workflow_common import dumps,write_bundle
from fdna.interactive_propagation import InteractivePropagation


def validate_query(query):
    require(isinstance(query,dict) and set(query)=={'task','model','group','role','se','basis'},'invalid interactive query fields')
    require(all(isinstance(query[k],str) and query[k].strip() for k in ('task','model','group','role','basis')),'interactive query identity/basis missing')
    require(query['model'] in ('base','free_delta') and query['role'] in ('insight','coordination','manifestation'),'unsupported interactive query protocol')
    require(type(query['se']) in (int,float) and math.isfinite(query['se']) and 0<=query['se']<=100,'interactive query SE must be finite in [0,100]')


def prepare(fit,structure,samples,query,run_id,output,*,production_fast=False):
    validate_query(query);fit,structure,samples=Path(fit),Path(structure),Path(samples)
    publication=(read_manifest if production_fast else verify)(fit,['comparison.json'])['files']
    side=parse((structure/'sidecar.json').read_bytes());network=parse((structure/'network.json').read_bytes())
    nodes=[dict(id=n['id'],task=n['task_id'],role=n['role'],member=n['artifact_id']) for n in side['outputs']]
    require(query['task'] in {n['task'] for n in nodes},'query task not present in selected network')
    rows=parse(samples.read_bytes());groups={r['fit_group'] for r in rows};jobs=[];bindings=[]
    require(query['group'] in groups,'unknown fitted query environment')
    for mode in ('base','free_delta'):
        binding=parse((fit/mode/'input_binding.json').read_bytes())
        require(binding['samples_sha256']==file_hash(samples) and binding['network_sha256']==file_hash(structure/'network.json')
                and binding['sidecar_sha256']==file_hash(structure/'sidecar.json'),'interactive fit/sample/identity binding changed')
        for group in sorted(groups):
            relative=f'{mode}/fitted_models/{group}.json';require(relative in publication,'unpublished interactive fitted model')
            model=parse((fit/relative).read_bytes())
            require({n['id'] for n in model['nodes']}=={n['id'] for n in nodes} and
                    {(e['feeder'],e['receiver']) for e in model['edges']}=={(e['feeder'],e['receiver']) for e in network['edges']},'interactive fitted topology changed')
            ext_relative=f'{mode}/extensions/{group}.json'
            if mode=='free_delta':require(ext_relative in publication,'unpublished interactive delta extension')
            extension=parse((fit/ext_relative).read_bytes()) if mode=='free_delta' else None
            ranges={}
            for edge in model['edges']:
                values=[r['predictor_values'][edge['feeder']] for r in rows if r['fit_group']==group and r['split']=='train']
                require(values and all(type(v) in (int,float) and math.isfinite(v) for v in values),'missing/invalid interactive training predictor')
                ranges.setdefault(edge['receiver'],{})[edge['feeder']]=[min(values),max(values)]
            jobs.append(dict(model=mode,group=group,fitted_model=model,extension=extension,training_predictor_ranges=ranges))
            bindings.append(dict(model=mode,group=group,model_sha256=file_hash(fit/relative),
                extension_sha256=file_hash(fit/ext_relative) if extension else None))
    snapshot=dict(format_version='fdna-interactive-1.0',run_id=run_id,baseline_policy='all_exogenous_roots_100',nodes=nodes,jobs=jobs)
    engine=InteractivePropagation(snapshot,run_id)
    point=engine.point(query['task'],query['model'],query['group'],query['role'],query['se'])
    require(not engine.curves,'single-point initialization unexpectedly constructed curves')
    policy=dict(requested_scope='interactive_initialization_and_one_point',formal_full_analysis=False,full_scan_executed=False,
        query=query,sample_count=len(rows),fitted_jobs=len(jobs),fit_publication_sha256=file_hash(fit/'publication_manifest.json'),
        samples_sha256=file_hash(samples),network_sha256=file_hash(structure/'network.json'),sidecar_sha256=file_hash(structure/'sidecar.json'),
        fitted_bindings=bindings,omitted_products=['full_dependency_sweep','full_scan_figures','full_scan_rankings'],
        research_limits=['Fitted simulated model only; no empirical or causal validation.','A point does not characterize the full response curve.'])
    write_bundle(output,{'interactive-model.json':dumps(snapshot),'point.json':dumps(point),'protocol.json':dumps(policy)})
    return point


def report(revision,query_stage,runtime,source_layers,*,production_fast=False):
    query_stage=Path(query_stage);point=parse((query_stage/'payload/point.json').read_bytes());policy=parse((query_stage/'payload/protocol.json').read_bytes())
    q=policy['query'];lines=['# 交互初始化与单点传播报告','',
        '本次从装备输入完成规划、模拟及拟合，随后仅计算一个指定点。未执行完整依赖扫描，不声明全网格验收。','',
        f"Run：{runtime.commit['run_id']}；任务：{q['task']}；模型：{q['model']}；环境：{q['group']}；起点：{q['role']}；SE：{q['se']}。",'',
        f"模拟样本：{policy['sample_count']}；已拟合模型组：{policy['fitted_jobs']}。",'',
        '| 任务产出 | 基准SE | 本次SE | 变化 |','| --- | ---: | ---: | ---: |']
    lines.extend(f"| {n['member']} | {n['baseline']:.8g} | {n['current']:.8g} | {n['delta']:.8g} |" for n in point['nodes'])
    lines.extend(['',f"标量递推与独立核心核对最大差：{point['checks']['core_max_difference']}；训练边际覆盖标记：{point['supported']}。",'',
        '本点之外的扫描曲线、全扫描排名及覆盖统计未执行，不能从单点推断。修改输入或拟合数据后须重新准备快照。',
        '最终连续计时及本次阶段完整性见根目录Run发布清单；本报告生成时最终发布尚未完成。'])
    if production_fast:
        lines.insert(2,'快速生产模式：跳过逐任务构链复核、场景二次推理、评分重算、预测复算、样本回放、后续来源重建和拟合发布重复验包。')
    write_bundle(Path(revision)/'payload',{'交互初始化与单点传播报告.md':'\n'.join(lines)+'\n',
        'protocol.json':dumps(policy),'point.json':dumps(point),'source_verification_layers.json':dumps(source_layers),
        'timing_before_report_completion.json':dumps(runtime.timing_summary())})
    return ['payload/'+n for n in ('交互初始化与单点传播报告.md','protocol.json','point.json','source_verification_layers.json','timing_before_report_completion.json')],[]

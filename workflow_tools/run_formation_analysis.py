"""One configured serial formation study, starting at existing formal inputs.

Use --check for read-only preflight. Actual runs require a new configured run
directory; --resume reuses only same-run, accepted, byte-matching revisions.
"""
import argparse
from importlib import metadata, util
from pathlib import Path
import platform
import os
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from fdna.formation_source import parse,file_hash,require,within
from fdna.formation_publication import verify
from fdna.workflow_common import dumps,write_bundle
from workflow_tools.formation_runtime import Runtime,run_lock,atomic_json,BlockedError

TASKS=['T1','T3','T4','T5','T6','T7','T8','T9','T10','T11','T12','T13','T15','T23','T25']
WARNINGS={'SEARCH_BOUNDED','BASE_EXPRESSION_ERROR','PARAMETERS_NOT_IDENTIFIED','LOCAL_RANK_DEFICIENT',
    'INACTIVE_PARAMETERS','EDGE_PARAMETER_AT_BOUNDARY','DELTA_AT_BOUNDARY','MULTISTART_PARAMETER_SPREAD',
    'PREDICTOR_COVERAGE_EXTRAPOLATION','PREDICTION_OUTSIDE_SE_RANGE','NEGATIVE_EXTRAPOLATION'}


def environment():
    packages={p:metadata.version(p) for p in ('jsonschema','rdflib','owlready2','numpy','scipy','matplotlib')}
    java=shutil.which('java');require(java is not None,'Java required for real HermiT')
    return dict(python=sys.version,executable=sys.executable,platform=platform.platform(),packages=packages,
        java=dict(path=java,sha256=file_hash(java)),
        hermit_jars={str(p):file_hash(p) for p in Path(util.find_spec('owlready2').origin).parent.glob('hermit/*.jar')})


def hashes(paths):
    return {str(Path(p).resolve().relative_to(ROOT).as_posix()):file_hash(p) for p in sorted(set(map(Path,paths)))}


def code(*areas):
    paths=[Path(__file__),Path(__file__).with_name('formation_runtime.py')]
    for area in areas:
        p=ROOT/area
        if p.is_file():paths.append(p)
        else:paths.extend(x for x in p.iterdir() if x.suffix in ('.py','.json'))
    return hashes(paths)


def preflight(config):
    require(set(config)=={'format_version','experiment_id','inputs','tasks','candidate_cap','joint_budget',
        'rules','scenario','simulation','fit','allowed_warnings','run_directory'},'unknown/missing controller configuration fields')
    require(config['format_version']=='formation-controller-1.0','unsupported controller configuration')
    require(config['tasks']==TASKS,'first controller supports the declared formal 15-task study only')
    require(config['candidate_cap']==3000 and config['joint_budget']==100000,'first adapter requires unchanged formal budgets')
    require(set(config['simulation'])=={'seed','repetitions'} and set(config['fit'])=={'seed','starts','max_nfev'},'unknown simulation/fit settings')
    require(set(config['allowed_warnings'])<=WARNINGS and len(config['allowed_warnings'])==len(set(config['allowed_warnings'])),'unknown/duplicate warning policy')
    inputs=within(ROOT,config['inputs']);rules=within(ROOT,config['rules']);run=within(ROOT,config['run_directory'])
    require(inputs==(ROOT/'formation_generator/selected_60_aircraft/workflow_inputs_15_multicap').resolve(),
        'first controller requires the existing formal input directory')
    require(run.is_relative_to(ROOT/'generated') and run!=ROOT/'generated','run directory must be a child of local generated/')
    require(not run.is_relative_to(inputs) and not inputs.is_relative_to(run),'run overlaps formal inputs')
    env=environment();sources=[];per_task={};knowledge=set();scenes=[];mappings=[]
    from task_flow.contracts import prepare_problem
    from task_flow.team_contracts import prepare
    from task_flow.team_execution import prepare_execution
    from design.engine import validate_document
    from design.knowledge import knowledge_context
    require(type(config['simulation']['seed']) is int and 0<=config['simulation']['seed']<2**32,'invalid SE seed')
    require(type(config['simulation']['repetitions']) is int and 1<=config['simulation']['repetitions']<=20,'invalid repetitions')
    require(type(config['fit']['seed']) is int and 0<=config['fit']['seed']<2**32,'invalid fit seed')
    require(type(config['fit']['starts']) is int and 2<=config['fit']['starts']<=64,'invalid fit starts')
    require(type(config['fit']['max_nfev']) is int and 1<=config['fit']['max_nfev']<=10000,'invalid fit budget')
    for target in config['tasks']:
        directory=inputs/target
        paths=[directory/(n+'.json') for n in ('jobs','scene','mapping','config')]
        jobs,scene,mapping,settings=[parse(p.read_bytes()) for p in paths]
        require(jobs['format_version']=='task-flow-design-jobs-1.0' and len(jobs['jobs'])==1,'one native job per target required')
        require(jobs['jobs'][0]['task_id']=='job-'+target and len(scene['tasks'])==1
            and scene['tasks'][0]['id']=='job-'+target and scene['tasks'][0]['target']==target,'task/target mapping differs')
        job=jobs['jobs'][0]
        cat=within(directory,job['catalog_file']);req=within(directory,job['request_file']);paths.extend([cat,req])
        prepare_problem(parse(cat.read_bytes()),parse(req.read_bytes()))
        validate_document(scene);prepare(mapping,settings);prepare_execution(scene,settings)
        require(settings['organization_mode']=='primary_standby' and settings['max_members']==1,'unsupported scoring scope')
        require(settings['budgets']['chains_per_task']==config['candidate_cap'],'candidate cap differs from bound input')
        require(scene['policies']['max_network_search_nodes']==config['joint_budget'],'joint budget differs from bound input')
        require(scene['knowledge']==dict(ontology_files=['formation-moonwell-v1.ttl'],source_refs=scene['knowledge']['source_refs']),
                'formal ontology scope changed')
        require(all(t['start_s']==0 for t in scene['tasks']),'formal task starts changed')
        # Existing execution arithmetic accumulates C per message; direct latency must stay zero in this study.
        execution=settings['execution']
        require(execution['routing']['direct_latency_s']==0 and
            all(path.get('latency_s',0)==0 for row in execution['routing']['routes'] for path in row['paths']),
            'nonzero direct/connection latency outside approved study')
        with knowledge_context(scene) as (_,snapshot):
            for item in snapshot['files']:knowledge.add(within(ROOT,item['path']))
        per_task[target]=paths;sources.extend(paths)
        scenes.append(scene);mappings.append(mapping)
    from workflow_tools.formation_native import shared_scene
    shared_scene(scenes,mappings,config['joint_budget'])
    rule=parse(rules.read_bytes())
    require(rule['scope']['tasks']==['job-'+t for t in TASKS] and rule['scope']['scenario']==config['scenario'],'approved rule scope differs')
    # Input files stay external; byte bindings include base ontology and local knowledge.
    return dict(inputs=inputs,rules=rules,run=run,per_task=per_task,knowledge=sorted(knowledge),
        input_paths=sorted(set(sources)|knowledge),environment=env,rule=rule)


def command(revision,module,arguments):
    argv=[sys.executable,'-B','-m',module,*map(str,arguments)]
    log=revision/(module.rsplit('.',1)[-1]+'.log')
    with log.open('xb') as stream:
        result=subprocess.run(argv,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,env=dict(os.environ,PYTHONUTF8='1'))
    require(result.returncode==0,'stage command failed; see '+str(log))
    return log.name


def warning(config,code,scope,evidence):
    if code not in WARNINGS or code not in config['allowed_warnings']:
        raise BlockedError('warning not allowed by configured policy: '+code)
    return dict(warning_code=code,severity='research_limitation' if code!='SEARCH_BOUNDED' else 'bounded_search',
        policy_id=config['experiment_id'],policy_version='1.0',affected_scope=scope,decision='allowed',evidence=evidence)


def bundle_files(directory,prefix):
    logical=parse((directory/'manifest.json').read_bytes())
    require(logical,'empty child manifest')
    for name,value in logical.items():require(file_hash(within(directory,name))==value,'child output manifest differs')
    return [prefix+'/manifest.json',*(prefix+'/'+n for n in logical)]


def execute(config,checked,*,resume=False):
    from workflow_tools import formation_native as native
    from fdna.formation_task_outputs import load_checked_projection,compile_review
    from fdna.formation_rules import instantiate
    from fdna.formation_acceptance import audit_samples,audit_sweep
    from fdna.formation_fit_inputs import prepare as prepare_fits
    runtime=Runtime(checked['run'],config['experiment_id'],resume=resume)
    env=checked['environment'];rules=checked['rule'];stage_names=[]
    frozen_code=code('task_flow','design','adapters','fdna','workflow_tools/formation_native.py',
        'workflow_tools/run_formation_fdna_fits.py','workflow_tools/render_formation_dependency_examples.py')
    def stage(name,deps,input_fn,action):
        stage_names.append(name);return runtime.stage(name,deps,input_fn,action)
    def inputs(areas,settings=None,paths=()):
        current=code(*areas)
        require(all(frozen_code.get(k)==v for k,v in current.items()),'implementation changed during controller invocation')
        return dict(code=current,files=hashes(paths),digest_representation='sha256/raw-file-bytes-v1',settings=settings,environment=env,
            warning_policy=dict(id=config['experiment_id'],version='1.0',allowed=config['allowed_warnings']))
    with run_lock(runtime.root):
        # Read authority only while holding the writer lock (avoid a stale read
        # when another invocation finished between construction and locking).
        if runtime.authority.exists():runtime.commit=parse(runtime.authority.read_bytes())
        require(runtime.commit['experiment_id']==config['experiment_id'],'experiment identity differs')
        def check_action(r):
            fresh=preflight(config)
            write_bundle(r/'payload',{'effective_config.json':dumps(config),'input_hashes.json':dumps(hashes(fresh['input_paths'])),
                'environment.json':dumps(env),'preflight.json':dumps(dict(status='passed',tasks=TASKS,
                    scope='schema and declared input/knowledge contracts; real HermiT occurs in native stages'))})
            return bundle_files(r/'payload','payload'),[]
        stage('input_preflight',[],lambda:inputs(['task_flow','design','adapters','workflow_tools/formation_native.py'],config,[*checked['input_paths'],checked['rules']]),check_action)
        natives=[];scores=[];score_names=[]
        # Preflight is an always-checked gate; native signatures bind their actual files,
        # not unrelated fit/simulation options in the effective configuration snapshot.
        for target in TASKS:
            directory=checked['inputs']/target;name='task/'+target+'/native'
            def native_action(r,directory=directory):
                log=command(r,'task_flow.team_feasibility',[*[v for n in ('jobs','scene','mapping','config') for v in ('--'+n,directory/(n+'.json'))],
                    '--output-dir',r/'payload'])
                report=parse((r/'payload/team_report.json').read_bytes())
                require(report['independent_verification']['status']=='passed' and report['candidates'],'native candidate acceptance failed')
                require(all(a['owl_reasoning']['status']=='passed' and a['owl_reasoning']['engine']=='HermiT' for a in report['analyses']),
                    'fresh HermiT evidence missing')
                required=['payload/team_report.json','payload/summary.md',log]
                for i in range(1,len(report['analyses'])+1):
                    required.extend('payload/analysis-%03d-'%i+n for n in ('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl'))
                warnings=[] if report['candidate_search_complete'] else [warning(config,'SEARCH_BOUNDED',name,report['budget'])]
                return required,warnings
            n=stage(name,[],lambda target=target:inputs(['task_flow','design','adapters'],
                {'candidate_cap':config['candidate_cap']},[*checked['per_task'][target],*checked['knowledge']]),native_action)
            natives.append(n/'payload')
            score_name='task/'+target+'/score';score_names.append(score_name)
            def score_action(r,n=n):
                native.score(n/'payload',r/'payload')
                return bundle_files(r/'payload','payload'),[]
            s=stage(score_name,[name],lambda:inputs(['task_flow','design','adapters','workflow_tools/formation_native.py']),score_action)
            scores.append(s/'payload')
        def joint_action(r):
            stats=native.joint(TASKS,natives,scores,r/'payload',config['joint_budget'])
            warnings=[] if stats['optimality']=='proven' else [warning(config,'SEARCH_BOUNDED','joint_network',stats)]
            return bundle_files(r/'payload','payload'),warnings
        j=stage('joint_network',score_names,lambda:inputs(['task_flow','design','workflow_tools/formation_native.py'],
            config['joint_budget']),joint_action)
        def package_action(r):
            audit=native.package(TASKS,natives,scores,j/'payload',hashes(checked['input_paths']),
                code('task_flow','design','adapters','workflow_tools/formation_native.py'),r/'payload',ROOT)
            atomic_json(r/'source_acceptance.json',audit)
            manifest=verify(r/'payload',['index.json','joint/selected_network.json'])
            return ['source_acceptance.json','payload/publication_manifest.json',*('payload/'+n for n in manifest['files'])],[]
        source=stage('source_package',['joint_network',*score_names],lambda:inputs(
            ['task_flow','design','adapters','fdna/formation_source.py','workflow_tools/formation_native.py'],paths=checked['input_paths']),package_action)/'payload'
        def projection_action(r):
            log=command(r,'fdna.formation_source',['--source',source,'--workspace',ROOT,'--scenario',config['scenario'],'--output',r/'payload'])
            projection=parse((r/'payload/projection.json').read_bytes())
            require(projection['status']=='candidate_graph_review_pending','capability projection blocked')
            return [log,'payload/projection.json','payload/independent_verification.json','payload/summary.md'],[]
        p=stage('capability_facts',['source_package'],lambda:inputs(['fdna','task_flow'],config['scenario']),projection_action)/'payload/projection.json'
        def structure_action(r):
            projection=load_checked_projection(p,source,ROOT)
            require(parse(checked['rules'].read_bytes())==rules,'rules changed since preflight')
            try:review=instantiate(projection,rules)
            except ValueError as exc:raise BlockedError(str(exc)) from exc
            network,model,side=compile_review(projection,review)
            write_bundle(r/'payload',{'review.json':dumps(review),'network.json':dumps(network),
                'model_template.json':dumps(model),'sidecar.json':dumps(side),'fact_verification.json':dumps(review['fact_verification'])})
            return bundle_files(r/'payload','payload'),[]
        structure=stage('task_output_structure',['capability_facts'],lambda:inputs(['fdna','task_flow'],paths=[checked['rules']]),structure_action)/'payload'
        def se_action(r):
            log=command(r,'fdna.formation_simulation',['--structure',structure,'--projection',p,'--source',source,'--workspace',ROOT,
                '--config-output',r/'config','--output',r/'payload','--seed',config['simulation']['seed'],'--repetitions',config['simulation']['repetitions']])
            network=parse((structure/'network.json').read_bytes());side=parse((structure/'sidecar.json').read_bytes())
            cfg=parse((r/'config/simulation_config.json').read_bytes())
            generated=dict(rows=parse((r/'payload/samples.json').read_bytes()),base_cases=parse((r/'payload/base_cases.json').read_bytes()),
                baseline=parse((r/'payload/baseline_se.json').read_bytes())['node_values'],report=parse((r/'payload/generation_report.json').read_bytes()))
            audit=audit_samples(network,side,cfg,generated);atomic_json(r/'sample_audit.json',audit)
            return [log,'sample_audit.json',*bundle_files(r/'config','config'),*bundle_files(r/'payload','payload')],[]
        se=stage('se_generation',['task_output_structure'],lambda:inputs(['fdna','task_flow'],config['simulation']),se_action)
        samples=se/'payload/samples.json'
        def fit_input_action(r):
            prepare_fits(structure,samples,r/'payload',**config['fit'])
            return bundle_files(r/'payload','payload'),[]
        fit_inputs=stage('fit_inputs',['se_generation','task_output_structure'],lambda:inputs(['fdna'],config['fit']),fit_input_action)/'payload'
        def fit_action(r):
            log=command(r,'workflow_tools.run_formation_fdna_fits',['--source',source,'--projection',p,'--structure',structure,
                '--samples',samples,'--configs',fit_inputs,'--output',r/'payload'])
            manifest=verify(r/'payload',['comparison.json']);warnings=[]
            for mode in ('base','free_delta'):
                review=parse((r/'payload'/mode/'review.json').read_bytes())
                for flag,count in review['warning_counts'].items():
                    warnings.append(warning(config,flag,'fit/'+mode,dict(count=count)))
                if any(k!='no_issue_detected_under_tested_conditions' and v for k,v in review['identifiability_counts'].items()):
                    warnings.append(warning(config,'PARAMETERS_NOT_IDENTIFIED','fit/'+mode,review['identifiability_counts']))
                if mode=='base' and any(m['rmse']>1e-8 for m in review['independent_prediction_audit']['metrics'] if m['prediction']=='local'):
                    warnings.append(warning(config,'BASE_EXPRESSION_ERROR','fit/base','Retained observed-target prediction errors; see review.json'))
            return [log,'payload/publication_manifest.json',*('payload/'+n for n in manifest['files'])],warnings
        fit=stage('fit_and_publish',['fit_inputs','se_generation','task_output_structure','capability_facts','source_package'],
            lambda:inputs(['fdna','task_flow','workflow_tools/run_formation_fdna_fits.py']),fit_action)/'payload'
        def scan_action(r):
            log=command(r,'fdna.formation_dependency_sweep',['--fit',fit,'--structure',structure,'--samples',samples,'--output',r/'payload'])
            audit=audit_sweep(r/'payload',parse((structure/'network.json').read_bytes()),parse((structure/'sidecar.json').read_bytes()))
            atomic_json(r/'sweep_audit.json',audit)
            warnings=[]
            if audit['negative_points']:
                require(audit['negative_points_inside_marked_support']==0,'negative predictions inside marked training support')
                warnings.append(warning(config,'NEGATIVE_EXTRAPOLATION','dependency_scan',audit))
            figures=parse((r/'payload/figure_manifest.json').read_bytes())
            for name,value in figures.items():require(file_hash(within(r/'payload',name))==value,'scan figure changed')
            return [log,'sweep_audit.json','payload/figure_manifest.json',*('payload/'+n for n in figures),*bundle_files(r/'payload','payload')],warnings
        scan=stage('dependency_scan',['fit_and_publish','task_output_structure','se_generation'],lambda:inputs(['fdna']),scan_action)
        def report_action(r):
            # Copy the accepted scan for derived rendering: published scan is immutable.
            shutil.copytree(scan/'payload',r/'payload')
            log=command(r,'workflow_tools.render_formation_dependency_examples',['--directory',r/'payload','--structure',structure])
            return final_report(r,config,runtime,scan,structure,log)
        font=next((Path(p) for p in ['C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/simhei.ttf'] if Path(p).is_file()),None)
        require(font is not None,'Chinese report font missing')
        report=stage('final_report',['dependency_scan','fit_and_publish','task_output_structure'],lambda:dict(
            **inputs(['workflow_tools/render_formation_dependency_examples.py']),font_sha256=file_hash(font)),report_action)
        require(environment()==env,'execution environment changed during run')
        result=runtime.finish(stage_names,dict(parameter_identifiability='not_established',
            applicability='declared_synthetic_task_output_model',empirical_validation='not_claimed',
            business_error_acceptance='not_assessed',business_assumptions='approved_assumption',extrapolation='see_stage_warnings'))
        print(dumps(dict(execution_integrity=result['execution_integrity'],report=str(report/'payload/能力依赖分析报告.md'))))


def final_report(revision,config,runtime,scan,structure,log):
    directory=revision/'payload';side=parse((structure/'sidecar.json').read_bytes())
    qualitative=parse((directory/'qualitative_dependencies.json').read_bytes())
    audit=parse((scan/'sweep_audit.json').read_bytes())
    identity_count=len({n['shared_capability_candidate_id'] for n in side['outputs']})
    text=['# 文献式模拟能力依赖分析报告','',
        f"实验：{config['experiment_id']}；Run：{runtime.commit['run_id']}。",'',
        f"本次结构含 {len(side['outputs'])} 个任务产出状态、{identity_count} 个能力身份；状态数量不是装备数量。",
        f"任务内直接依赖 {len(qualitative['direct'])} 条、间接路径 {len(qualitative['indirect'])} 条；跨任务供需边 {qualitative['cross_task_supply_edges']} 条。",'',
        f"完成 {audit['points_checked']} 个扫描点的标量方程及覆盖标记核验；最大差 {audit['max_closed_form_difference']:.3g}。",
        f"外推负值 {audit['negative_points']} 点；标记覆盖范围内负值 {audit['negative_points_inside_marked_support']} 点。",'',
        '基础FDNA与独立δ模型使用相同冻结样本及划分，保留误差、不可辨识及外推负值，不裁剪或反改样本。',
        'SE为固定协议的模拟能力产出，不是实测成功概率。通信中继只是条件；容量内不额外施加并发SE退化。',
        '响应增益描述所选拟合模型的任务内依赖，不证明因果关系、参数唯一性、整机重要度或现实可靠性。',
        '本轮不包含故障概率、维修或恢复调度。业务误差门槛未评估。', '',
        '运行完整性由根 commit.json 指向的最终 run_manifest 单独判定；本报告文件存在不代表完整运行成功。','',
        '详细数值见 sensitivity.csv、task_results.csv、curves.json；拟合误差与参数诊断见 fit_and_publish 的 comparison.json 及两模型 review.json。','',
        '## 模型误差与适用边界','',
        '以下为本次固定留出集误差，保留基础模型的表达限制。误差小不证明参数唯一；边际覆盖不证明联合适用域。','',
        '| 模型 | 环境 | 预测方式 | 留出RMSE | 留出MAE | 最大绝对误差 |',
        '| --- | --- | --- | ---: | ---: | ---: |']
    fit=runtime.root/runtime.used['fit_and_publish']['revision']/'payload'
    comparison=parse((fit/'comparison.json').read_bytes())
    for metric in comparison['metrics']:
        if metric['split']=='holdout' and metric['prediction'] in ('local','recursive'):
            text.append('| {model} | {group} | {prediction} | {rmse:.6g} | {mae:.6g} | {max_absolute_error:.6g} |'.format(**metric))
    text.extend(['','## 任务内直接与间接传播','',
        'R→D及D→A为批准的任务内直接供需关系；R经D影响A是间接路径。物理共享与通信中继均不自动构成跨任务供需。','',
        '| 任务 | R | D | A | 正常环境δ：R→A覆盖区间增益 | 正常环境δ：D→A覆盖区间增益 |',
        '| --- | --- | --- | --- | ---: | ---: |'])
    for row in parse((directory/'task_results.json').read_bytes()):
        def number(value):return '无足够覆盖点' if value is None else format(value,'.6g')
        text.append('| '+ ' | '.join([row['task_id'],row['R'],row['D'],row['A'],
            number(row['R_to_A_supported_gain']),number(row['D_to_A_supported_gain'])])+' |')
    text.extend(['','增益只比较受影响方程输入落在各自训练边际范围内的扫描点；终端自身指定是对照，不纳入依赖排名。各任务的有效区间见 task_results.csv。',
        '共享物理伙伴关联的任务产出仍单独计算；不把状态数解释为装备数量。','',
        '## 核验及来源','',
        '各阶段原生核验、独立容量重建、逐运行规则匹配、SE确定性回放、拟合标量预测核验和扫描全网格标量审计均由阶段 acceptance.json 及其发布清单绑定。',
        '来源和核验代码与字节摘要见 stage_evidence.json；同一用户可信本机环境，不宣称数字签名或对抗同权限修改。','',
        '## 图件索引',''])
    atomic_json(directory/'stage_evidence.json',dict(run_id=runtime.commit['run_id'],stages=runtime.used,
        sweep_audit=audit,scope='stage publications before final report; final Run authority is root commit.json'))
    figures=parse((directory/'figure_manifest.json').read_bytes())
    examples=parse((directory/'example_figure_manifest.json').read_bytes())['files'];figures.update(examples)
    for name,value in figures.items():
        require(file_hash(within(directory,name))==value,'final figure mismatch')
        text.append('- ['+name+']('+name+')')
    atomic_json(directory/'figure_index.json',figures)
    (directory/'能力依赖分析报告.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
    required=[log,'payload/能力依赖分析报告.md','payload/stage_evidence.json','payload/figure_index.json','payload/example_figure_manifest.json',
        'payload/identity_and_path_context.json','payload/sensitivity_rankings.json','payload/task_results.json','payload/task_results.csv',
        *('payload/'+n for n in figures),*bundle_files(directory,'payload'),'payload/figure_manifest.json']
    return sorted(set(required)),[]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True);parser.add_argument('--check',action='store_true')
    parser.add_argument('--resume',action='store_true');args=parser.parse_args()
    config=parse(args.config.read_bytes());checked=preflight(config)
    if args.check:
        print(dumps(dict(status='preflight_passed',tasks=TASKS,input_files=len(checked['input_paths']),
            run_directory=str(checked['run']),fresh_owl=False,execution='not_run')));return 0
    execute(config,checked,resume=args.resume);return 0


if __name__=='__main__':raise SystemExit(main())

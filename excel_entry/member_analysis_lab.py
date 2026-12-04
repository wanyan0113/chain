"""Web orchestration for the generic selected-member analysis modules."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re

from task_flow.joint_identity import sha

ROOT=Path(__file__).resolve().parents[1]
EVIDENCE=ROOT/'docs/task-flow/member-analysis-evidence'
BASELINE_IDS=frozenset(('baseline','planning_observatory','planning_precision'))


def validate_request(payload):
    from .experiment_lab import check
    allowed={'mode','normal_job','normal_source_hash','interaction_scope','config','include_recovery','recovery_event'}
    check(isinstance(payload,dict) and set(payload)<=allowed and
          {'mode','normal_source_hash','interaction_scope','config'}<=set(payload),'关键成员分析参数无效')
    value=deepcopy(payload);value.setdefault('normal_job','baseline');value.setdefault('include_recovery',False)
    check(value['mode']=='member_analysis','未知分析模式')
    check(type(value['normal_job']) is str and (value['normal_job'] in BASELINE_IDS or re.fullmatch('[0-9a-f]{32}',value['normal_job'])),'正常方案编号无效')
    check(type(value['normal_source_hash']) is str and re.fullmatch('[0-9a-f]{64}',value['normal_source_hash']),'正常网来源绑定无效')
    check(value['interaction_scope'] in ('role_pair','activity_instance'),'请选择交互关系的抽样口径')
    check(type(value['include_recovery']) is bool,'恢复对照选项无效')
    config=value['config'];check(isinstance(config,dict),'请填写分析配置')
    # Full contract checking occurs against the actual source graph in the
    # worker. Bound browser resource requests before starting any subprocess.
    sampling=config.get('sampling',{});limits=config.get('limits',{})
    check(isinstance(sampling,dict) and sampling.get('method') in ('monte_carlo','exact'),'抽样方法无效')
    for name,maximum in [('samples',10000),('max_exact_groups',16)]:
        v=sampling.get(name);check(type(v) is int and 1<=v<=maximum,'网页抽样或枚举规模超限')
    check(isinstance(limits,dict),'分析预算无效')
    for name,maximum in [('max_search_states',100000),('max_chains',10000),('max_chain_state_checks',10000000)]:
        v=limits.get(name);check(type(v) is int and 1<=v<=maximum,'网页分析预算超限')
    if value['include_recovery']:
        event=value.get('recovery_event')
        check(isinstance(event,dict) and set(event)=={'observed_at_s','switch_time_s','switch_cost','pending_policy'},'请填写完整故障对照条件')
        from task_flow.team_execution import milliseconds
        for name in ('observed_at_s','switch_time_s','switch_cost'):
            v=event[name];check(type(v) in (int,float) and math.isfinite(v) and 0<=v<=100000,'故障时刻或切换开销无效')
            if name!='switch_cost':milliseconds(v)
        check(event['pending_policy'] in ('failed_only','reoptimize_pending'),'恢复策略无效')
    else:
        check('recovery_event' not in value,'未启用恢复对照，不应携带故障参数')
    return value


def load_source(identifier):
    from . import experiment_lab as lab
    if identifier=='baseline':
        path=lab.PRIMARY/'runs/declared-work-optimization-v1/team_optimization.json'
        normal=lab.read(path);mode='primary'
    elif identifier in BASELINE_IDS:
        from zipfile import ZipFile
        precision=identifier=='planning_precision'
        with ZipFile(lab.PRECISION_ARCHIVE if precision else lab.ARCHIVE) as archive:
            normal=json.loads(archive.read('joint_report.json' if precision else 'network/joint_report.json'))
        mode='planning'
    else:
        lab.check(type(identifier) is str and re.fullmatch('[0-9a-f]{32}',identifier),'正常方案编号无效')
        folder=lab.job_path(identifier);state=lab.read(folder/'status.json');request=lab.read(folder/'request.json')
        lab.check(state['status']=='completed' and request['mode'] in ('primary','planning'),'来源必须是已成功计算的正常网，不能是恢复或分析报告')
        normal=lab.read(folder/'report.json');mode=request['mode']
    lab.check(normal.get('selected_candidate_ids'),'来源没有覆盖全部任务的选中网络')
    return normal,mode


def compact_normal(normal,mode,identifier):
    from .experiment_lab import summarize
    view=summarize(normal,mode,'关键成员分析所绑定的正常网',None if identifier in BASELINE_IDS else identifier)
    return {key:deepcopy(view[key]) for key in ['mode','source_hash','job_id','tasks','members','selected','network','cost_display','weights']}


def evidence_bundle():
    from .experiment_lab import check,read
    manifest=read(EVIDENCE/'evidence.json')
    names=('functional_network.json','analysis.json','exact_analysis.json','recovery_comparison.json')
    for name in names:
        check(hashlib.sha256((EVIDENCE/name).read_bytes()).hexdigest()==manifest['files'][name],
              '关键成员分析归档文件校验失败：'+name)
    graph,analysis,exact,recovery=(read(EVIDENCE/name) for name in names)
    supplement=EVIDENCE/'centrality_evidence.json'
    if supplement.exists():
        added=read(supplement)
        check(hashlib.sha256((EVIDENCE/'centrality_analysis.json').read_bytes()).hexdigest()==added['analysis_sha256'],
              '结构指标对照归档校验失败')
        enhanced=read(EVIDENCE/'centrality_analysis.json')
        check(enhanced['graph_hash']==sha(graph) and enhanced['config']==analysis['config'],
              '结构指标对照与原分析输入不一致')
        analysis=enhanced
    from task_flow.member_analysis_verify import verify_member_analysis
    check(verify_member_analysis(graph,analysis)['status']=='passed','关键成员分析归档复核失败')
    check(verify_member_analysis(graph,exact)['status']=='passed','精确枚举归档复核失败')
    check(recovery['graph_hash']==sha(graph) and recovery['normal_report_sha256']==graph['source_report_sha256'],'恢复归档与正常网绑定不一致')
    return graph,analysis,exact,recovery


def source_view(identifier='baseline'):
    from task_flow.member_network import compile_selected_network
    from task_flow.member_criticality import draft_config
    from .experiment_lab import read
    normal,mode=load_source(identifier);view=compact_normal(normal,mode,identifier)
    frozen_path=EVIDENCE/'functional_network.json'
    matched=frozen_path.is_file() and read(frozen_path).get('source_report_sha256')==view['source_hash']
    archived=None
    if matched:
        graph,analysis,exact,recovery=evidence_bundle()
        config=deepcopy(analysis['config']);archived=dict(analysis=analysis,exact=exact,recovery=recovery)
    else:
        # New backgrounds do not inherit another case's probabilities or
        # target weights, even when their type/target names happen to match.
        graph=compile_selected_network(normal,interaction_scope='role_pair')
        config=draft_config(graph)
    return dict(normal_job=identifier,normal_source_hash=view['source_hash'],normal=view,graph=graph,config=config,
                archived=archived,recovery_supported=supports_recovery(normal))


def supports_recovery(normal):
    return (normal.get('organization_mode')=='primary_standby' and
            'execution' in normal.get('source_report',{}).get('input_snapshot',{}).get('config',{}))


def run_job(request,path,phase):
    from .experiment_lab import check,save
    from task_flow.member_network import compile_selected_network
    from task_flow.member_criticality import analyze
    from task_flow.member_analysis_verify import verify_member_analysis
    normal,mode=load_source(request['normal_job'])
    check(sha(normal)==request['normal_source_hash'],'正常网来源已变化，请重新读取来源后再分析')
    check(not request['include_recovery'] or supports_recovery(normal),
          '此来源仅支持固定网分析；运行中恢复需要带执行时间记录的主备正常报告')
    phase('核验正常网，按物理成员和活动实例构建功能关系')
    graph=compile_selected_network(normal,interaction_scope=request['interaction_scope'])
    phase('执行关系抽样、类型链搜索及整成员固定网移除')
    analysis=analyze(graph,request['config'])
    analysis['independent_verification']=verify_member_analysis(graph,analysis)
    check(analysis['independent_verification']['status']=='passed','关键成员分析独立复核失败')
    comparison=None
    if request['include_recovery']:
        from task_flow.criticality_recovery import compare_recovery
        event=request['recovery_event']
        policy=dict(format_version='failure-recovery-policy-1.0',pending_assignment_policy=event['pending_policy'],
                    in_progress_policy='retain_healthy_restart_failed',charge_policy='full_cost_on_start',
                    task_priority='dependency_then_task_id',switch_time_s=event['switch_time_s'],
                    switch_cost=dict(value=event['switch_cost'],unit=normal['search_scene']['policies']['cost_unit']),
                    max_variants_per_task=1000,max_networks=10000,max_schedule_checks=100000,top_k=3,
                    weights=deepcopy(normal['weights']),source_refs=['web-member-analysis-recovery'])
        comparison,archives=compare_recovery(normal,graph,analysis,
            dict(format_version='member-recovery-comparison-1.0',observed_at_s=event['observed_at_s'],policy=policy),
            progress=lambda member,status:phase('成员故障恢复对照：'+member+' · '+status))
        for member,content in archives.items():
            target=path/'recovery'/(sha(member)[:24]+'.zip');target.parent.mkdir(exist_ok=True);target.write_bytes(content)
        save(path/'recovery_comparison.json',comparison)
    save(path/'functional_network.json',graph);save(path/'analysis.json',analysis)
    result=dict(mode='member_analysis',origin='本次实际计算并独立复核',normal_job=request['normal_job'],
                normal_source_hash=request['normal_source_hash'],normal=compact_normal(normal,mode,request['normal_job']),
                graph=graph,analysis=analysis,recovery_comparison=comparison,job_id=path.name)
    save(path/'report.json',result)
    return result


def get(path):
    from .experiment_lab import check
    base='/experiment-lab/member-analysis'
    if path in (base,base+'/'):return 200,(ROOT/'excel_entry/member_analysis_lab.html').read_bytes(),'text/html; charset=utf-8'
    if path==base+'/app.js':return 200,(ROOT/'excel_entry/member_analysis_lab.js').read_bytes(),'text/javascript; charset=utf-8'
    if path==base+'/style.css':return 200,(ROOT/'excel_entry/member_analysis_lab.css').read_bytes(),'text/css; charset=utf-8'
    if path.startswith(base+'/source/'):
        identifier=path[len(base+'/source/'):]
        check(identifier in BASELINE_IDS or re.fullmatch('[0-9a-f]{32}',identifier),'正常方案编号无效')
        return 200,json.dumps(source_view(identifier),ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    return 404,b'Not found','text/plain'

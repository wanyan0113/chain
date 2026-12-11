"""Reviewed FDNA evaluation of one selected recovery plan's task outputs.

Retained output boundaries are distinct from live equipment capabilities.
"""
from copy import deepcopy
import math

from task_flow.failure_recovery_verify import verify_failure_recovery
from task_flow.physical_identity import registry
from .capability_state_bridge import node_id
from .engine import evaluate
from .model import ModelError, validate_model
from .recovery import recovery_model
from .structure import digest


def require(ok,message):
    if not ok:raise ModelError(message)


def context(recovery,scenario):
    audit=verify_failure_recovery(recovery)
    require(audit['status']=='passed','恢复计划独立核验失败：'+str(audit))
    require(isinstance(scenario,str) and scenario.strip(),'须声明FDNA场景')
    require(recovery['ranked_plans'],'没有选中的恢复方案，不能计算恢复后FDNA')
    normal=recovery['input_snapshot']['normal_report'];event=recovery['input_snapshot']['event']
    identity=registry(normal['search_scene']);best=recovery['ranked_plans'][0]
    require(best['configuration_id']==recovery['selected_plan_id'],'选中方案与恢复排名首项不一致')
    nodes=[];edges=[];targets={};now=round(event['observed_at_s']*1000)
    for task,plan in sorted(best['network']['tasks'].items()):
        previous=None
        for record in sorted(plan['stages'],key=lambda r:r['stage_index']):
            i=record['stage_index'];cid=plan['original_candidate_id'] if record['retained'] else plan['candidate_id']
            step=normal['source_report']['candidates'][cid]['plan']['steps'][i]
            require(step['members']==[record['member']] and len(step['required_capabilities'])==1,'首版仅支持每环节单成员、单能力的恢复评价')
            cap=step['required_capabilities'][0];alias=record['member']
            analyses=[a for a in normal['source_report']['analyses'] if cid in a['candidate_ids']]
            require(len(analyses)==1 and analyses[0]['owl_reasoning']['status']=='passed' and
                    cap in analyses[0]['ontology_inference']['relations']['capabilities'].get(alias,[]),'实际恢复执行者缺少该能力的本体证据')
            physical=identity['role_to_physical'][alias]
            kind=('retained_completed_output' if record['end_ms']<=now else 'retained_in_progress_forecast') if record['retained'] else 'recovery_execution'
            n='RF_'+digest([scenario,task,i,physical,cap])[:24]
            row=dict(id=n,task=task,stage_index=i,role=step['role'],member=alias,physical_id=physical,capability=cap,
                     capability_identity=node_id(scenario,physical,cap),candidate_id=cid,kind=kind,
                     start_ms=record['start_ms'],end_ms=record['end_ms'],retained=record['retained'],
                     root=record['retained'] or i==0)
            if record['retained']:
                require(record['end_ms']<=now or (record['start_ms']<now<record['end_ms'] and alias not in recovery['expanded_failed_artifacts']),
                        '未完成或受损环节不能冒充保留输出')
            else:require(alias not in recovery['expanded_failed_artifacts'],'恢复执行者仍属于故障装备')
            nodes.append(row)
            if not row['root']:edges.append(dict(feeder=previous,receiver=n,task=task,status='pending',alpha=None,beta=None))
            previous=n
        targets[task]=previous
    ledger=dict(scenario=scenario,selected_plan_id=recovery['selected_plan_id'],event=deepcopy(event),
                recovery_sha256=digest(recovery),normal_sha256=digest(normal),nodes=nodes,edges=edges,targets=targets,
                completion_time_s=max(p['end_ms'] for p in best['network']['tasks'].values())/1000,
                retention_policy=deepcopy(recovery['effective_policy']),verification=audit)
    ledger['ledger_sha256']=digest(ledger)
    return ledger


def draft(ledger):
    return dict(format_version='recovered-plan-fdna-review-1.0',ledger_sha256=ledger['ledger_sha256'],
                decision=dict(status='pending',basis='',source_refs=[]),
                metric=dict(status='pending',definition='',normalization='explicit_0_100',basis='',source_refs=[]),
                nodes=[dict(id=n['id'],status='pending',basis='',source_refs=[]) for n in ledger['nodes']],
                roots=[dict(node=n['id'],value=None,status='pending',basis='',source_refs=[]) for n in ledger['nodes'] if n['root']],
                edges=[dict(feeder=e['feeder'],receiver=e['receiver'],alpha=None,beta=None,status='pending',basis='',source_refs=[]) for e in ledger['edges']],
                targets=[dict(task=t,node=n,weight=None) for t,n in ledger['targets'].items()],
                aggregation=dict(mode='weighted_terminal_operability',basis='',source_refs=[]),tolerance=1e-9)


def _review(ledger,review):
    require(isinstance(review,dict) and set(review)==set(draft(ledger)) and review['format_version']=='recovered-plan-fdna-review-1.0','恢复FDNA审查字段或版本错误')
    require(review['ledger_sha256']==ledger['ledger_sha256'],'审查记录与本次恢复计划不一致，请重新审查')
    # digest rejects nonfinite values even in records not yet approved.
    try: digest(review)
    except (ValueError,TypeError) as exc: raise ModelError('审查输入须为有限值JSON') from exc
    template=draft(ledger)
    for name in ('decision','metric','aggregation'):
        require(isinstance(review[name],dict) and set(review[name])==set(template[name]),name+'审查字段错误')
    for name in ('nodes','roots','edges','targets'):
        require(isinstance(review[name],list),name+'须为数组')
        expected=set(template[name][0]) if template[name] else None
        require(all(isinstance(row,dict) and (expected is None or set(row)==expected) for row in review[name]),name+'审查字段错误')
    pending=[]
    def approved(row,label):
        require(row['status'] in ('pending','approved_assumption','approved_data'),'未知审查状态')
        require(isinstance(row['basis'],str) and isinstance(row['source_refs'],list)
                and all(isinstance(s,str) and s.strip() for s in row['source_refs']),'审查依据或来源无效')
        if row['status']=='pending' or not row['basis'].strip() or not row['source_refs']:pending.append(label)
    approved(review['decision'],'overall_review');approved(review['metric'],'SE_metric')
    require(review['metric']['normalization']=='explicit_0_100' and isinstance(review['metric']['definition'],str),'SE须明确采用0至100刻度')
    if not review['metric']['definition'].strip():pending.append('SE_definition')
    def keyed(rows,keys):
        require(isinstance(rows,list),'审查记录须为数组')
        require(all(all(isinstance(r.get(k),str) and r[k].strip() for k in keys) for r in rows),'审查标识须为非空字符串')
        result={tuple(r[k] for k in keys):r for r in rows}
        require(len(result)==len(rows),'审查记录重复');return result
    nodes=keyed(review['nodes'],['id']);roots=keyed(review['roots'],['node']);edges=keyed(review['edges'],['feeder','receiver'])
    require(set(nodes)=={(n['id'],) for n in ledger['nodes']} and set(roots)=={(n['id'],) for n in ledger['nodes'] if n['root']}
            and set(edges)=={(e['feeder'],e['receiver']) for e in ledger['edges']},'审查节点、保留边界或依赖集合不一致')
    for key,row in nodes.items():approved(row,'node:'+key[0])
    def numeric(v,lo,hi,label):
        if v is None:pending.append(label)
        else:require(type(v) in (int,float) and math.isfinite(v) and lo<=v<=hi,label+'超出范围')
    for key,row in roots.items():approved(row,'root_review:'+key[0]);numeric(row['value'],0,100,'root_SE:'+key[0])
    for key,row in edges.items():
        approved(row,'edge_review:'+str(key));numeric(row['alpha'],0,1,'alpha:'+str(key));numeric(row['beta'],0,100,'beta:'+str(key))
    targets=keyed(review['targets'],['task'])
    require(set(targets)=={(t,) for t in ledger['targets']},'目标须恰好覆盖本次恢复任务')
    for (task,),row in targets.items():
        require(row['node']==ledger['targets'][task],'评价目标不是实际末端状态');numeric(row['weight'],0,1,'target_weight:'+task)
    if all(r['weight'] is not None for r in targets.values()):require(math.isclose(math.fsum(r['weight'] for r in targets.values()),1,rel_tol=0,abs_tol=1e-9),'任务目标权重之和须为1')
    require(review['aggregation']['mode']=='weighted_terminal_operability','本步只支持显式加权末端能力状态')
    aggregation=review['aggregation']
    require(isinstance(aggregation['basis'],str) and isinstance(aggregation['source_refs'],list)
            and all(isinstance(s,str) and s.strip() for s in aggregation['source_refs']),'汇总依据或来源无效')
    if not aggregation['basis'].strip() or not aggregation['source_refs']:pending.append('aggregation_basis')
    require(type(review['tolerance']) in (int,float) and 0<review['tolerance']<=1e-6,'核验容差无效')
    return pending


def compile_model(ledger,review):
    model=recovery_model('reviewed_recovered_task_outputs');refs=['recovery_review:review']
    model['sources'].append(dict(id='recovery_review',kind='revised_document',reference='Explicit recovered-plan FDNA review; no inherited executor parameters',sha256=digest(review),locators=dict(review='input review snapshot')))
    physical={n['physical_id'] for n in ledger['nodes']};subjects={p:'P_'+digest(p)[:24] for p in physical}
    model.update(id='recovered_'+ledger['ledger_sha256'][:20],label='恢复计划任务上下文能力状态',scope='按审查参数估计选中恢复计划完成时的末端能力状态，不表示当前时刻已完成或任务成功概率。',
                 subjects=[dict(id=subjects[p],label=p,source_refs=refs) for p in sorted(physical)],targets=[],chains=[],gaps=[],reported_fit=[])
    model['nodes']=[dict(id=n['id'],label=n['task']+' / '+str(n['stage_index']+1)+' / '+n['member'],subject=subjects[n['physical_id']],role=n['role'],
                        indicator=dict(label=review['metric']['definition'],direction='benefit',normalization=None),source_refs=refs) for n in ledger['nodes']]
    model['edges']=[dict(feeder=e['feeder'],receiver=e['receiver'],alpha=e['alpha'],beta=e['beta'],source_refs=refs) for e in review['edges']]
    model['case_extension']=dict(delta={e['receiver']:None for e in model['edges']},delta_scope=None,output_policy=None,source_refs=refs)
    validate_model(model);return model


def scalar_forward(ledger,review):
    roots={r['node']:r['value'] for r in review['roots']};incoming={n['id']:[] for n in ledger['nodes']}
    for edge in review['edges']:incoming[edge['receiver']].append(edge)
    values={};visiting=set()
    def value(n):
        if n in values:return values[n]
        require(n not in visiting,'审查依赖成环');visiting.add(n)
        if n in roots:v=roots[n]
        else:
            terms=incoming[n];require(terms,'节点缺少根状态或依赖')
            v=min(math.fsum(e['alpha']*value(e['feeder'])+100*(1-e['alpha']) for e in terms)/len(terms),
                  min(value(e['feeder'])+e['beta'] for e in terms))
        visiting.remove(n);values[n]=v;return v
    for n in incoming:value(n)
    return values


def run(recovery,review=None,*,scenario='reviewed-recovery-context-v1'):
    ledger=context(recovery,scenario);review=draft(ledger) if review is None else deepcopy(review)
    pending=_review(ledger,review)
    result=dict(format_version='recovered-plan-fdna-report-1.0',status='blocked_pending_review' if pending else 'complete',
                recovery_sha256=ledger['recovery_sha256'],ledger=ledger,review=review,pending=pending,
                model=None,evaluation=None,targets=None,weighted_effectiveness=None,independent_verification=None,
                ranking_unchanged=True,comparison_with_fixed_assignment='not_run')
    if not pending:
        model=compile_model(ledger,review);values={r['node']:r['value'] for r in review['roots']}
        evaluated=evaluate(model,dict(id=scenario,basis=review['decision']['basis'],node_values=values))
        evaluated['scope']=model['scope'];require(evaluated['status']=='complete','恢复FDNA仍有未知输入')
        actual={n['id']:n['value'] for n in evaluated['nodes']};independent=scalar_forward(ledger,review)
        error=max(abs(actual[n]-independent[n]) for n in actual)
        require(error<=review['tolerance'],'独立标量递推与FDNA引擎不一致')
        targets=[dict(task=r['task'],node=r['node'],weight=r['weight'],state=actual[r['node']]) for r in review['targets']]
        score=math.fsum(r['weight']*r['state']/100 for r in targets)
        result.update(model=model,evaluation=evaluated,targets=targets,weighted_effectiveness=score,
                      independent_verification=dict(status='passed',method='independent_scalar_DFS',nodes=len(actual),maximum_error=error))
    result['result_sha256']=digest(result);return result


def verify(recovery,result):
    require(result['result_sha256']==digest({k:v for k,v in result.items() if k!='result_sha256'}),'恢复FDNA结果摘要错误')
    require(run(recovery,result['review'],scenario=result['ledger']['scenario'])==result,'恢复计划、审查输入与重算结果不一致')
    return dict(status='passed',scope='selected_recovery_plan_only',fdna_status=result['status'],fixed_assignment_comparison='not_run')

"""Reviewed, completion-gated output quality comparison at the same event.

Absent task output is not a zero FDNA capability. Its contribution is zero
only after an explicit review of this task-level scoring convention.
"""
from copy import deepcopy
from decimal import Decimal
import math

from task_flow.physical_identity import registry
from . import recovered_plan_fdna as recovered
from . import timed_fixed_baseline as fixed
from .capability_state_bridge import node_id
from .engine import evaluate
from .model import ModelError
from .structure import digest


def require(ok,message):
    if not ok:raise ModelError(message)


def fixed_context(recovery,baseline,scenario):
    normal=recovery['input_snapshot']['normal_report'];identity=registry(normal['search_scene'])
    nodes=[];edges=[];targets={}
    for task,history in sorted(baseline['tasks'].items()):
        cid=history['original_candidate_id'];candidate=normal['source_report']['candidates'][cid]
        analysis=[a for a in normal['source_report']['analyses'] if cid in a['candidate_ids']]
        require(len(analysis)==1 and analysis[0]['owl_reasoning']['status']=='passed','原执行者缺少本体核验证据')
        previous=None
        blocked=task in baseline['unable_to_complete_tasks']
        for record in history['stages']:
            if blocked and not record['retained']:continue
            i=record['stage_index'];step=candidate['plan']['steps'][i]
            require(len(step['members'])==len(step['required_capabilities'])==1,'仅支持单成员、单能力环节')
            alias=step['members'][0];cap=step['required_capabilities'][0];physical=identity['role_to_physical'][alias]
            require(cap in analysis[0]['ontology_inference']['relations']['capabilities'].get(alias,[]),'原执行者能力未证实')
            n='RF_'+digest([scenario,task,i,physical,cap])[:24]
            root=record['retained'] or i==0
            nodes.append(dict(id=n,task=task,stage_index=i,role=step['role'],member=alias,physical_id=physical,
                              capability=cap,capability_identity=node_id(scenario,physical,cap),root=root,
                              retained=record['retained'],kind=record['kind'],candidate_id=cid))
            if not root:edges.append(dict(feeder=previous,receiver=n))
            previous=n
        if not blocked:targets[task]=previous
    ledger=dict(scenario=scenario,nodes=nodes,edges=edges,targets=targets,
                baseline_sha256=baseline['result_sha256'])
    ledger['ledger_sha256']=digest(ledger)
    return ledger


def draft(ledger,restored):
    roots={r['node']:r['value'] for r in restored['review']['roots']}
    def approval(**fields):return dict(**fields,status='pending',basis='',source_refs=[])
    return dict(format_version='timed-fdna-comparison-review-1.0',ledger_sha256=ledger['ledger_sha256'],
                recovered_review_sha256=digest(restored['review']),decision=approval(),
                time_basis=approval(mode='eventual_output_quality_no_deadline'),
                absent_output=approval(mode='zero_task_contribution'),
                nodes=[approval(id=n['id']) for n in ledger['nodes']],
                roots=[approval(node=n['id'],value=roots.get(n['id'])) for n in ledger['nodes'] if n['root']],
                edges=[approval(feeder=e['feeder'],receiver=e['receiver'],alpha=None,beta=None) for e in ledger['edges']])


def validate_review(ledger,restored,review):
    template=draft(ledger,restored)
    require(isinstance(review,dict) and set(review)==set(template),'对照审查字段错误')
    for key in ('format_version','ledger_sha256','recovered_review_sha256'):
        require(review[key]==template[key],'对照审查版本或来源不一致')
    try:digest(review)
    except (ValueError,TypeError) as exc:raise ModelError('审查必须为有限值JSON') from exc
    pending=[]
    def approve(row,label):
        require(row['status'] in ('pending','approved_assumption','approved_data'),'审查状态无效')
        require(isinstance(row['basis'],str) and isinstance(row['source_refs'],list)
                and all(isinstance(s,str) and s.strip() for s in row['source_refs']),'审查依据格式错误')
        if row['status']=='pending' or not row['basis'].strip() or not row['source_refs']:pending.append(label)
    for key in ('decision','time_basis','absent_output'):
        require(isinstance(review[key],dict) and set(review[key])==set(template[key]),'审查约定字段错误')
        approve(review[key],key)
        if key!='decision':require(review[key]['mode']==template[key]['mode'],'不支持该时间或无输出计分规则')
    indexes={}
    fields=dict(nodes=['id'],roots=['node'],edges=['feeder','receiver'])
    expected_fields=dict(nodes={'id','status','basis','source_refs'},roots={'node','value','status','basis','source_refs'},
                         edges={'feeder','receiver','alpha','beta','status','basis','source_refs'})
    for section,keys in fields.items():
        rows=review[section];require(isinstance(rows,list),'审查记录须为数组')
        require(all(isinstance(r,dict) and set(r)==expected_fields[section] for r in rows),'审查记录字段错误')
        require(all(all(isinstance(r[k],str) and r[k].strip() for k in keys) for r in rows),'审查标识无效')
        index={tuple(r[k] for k in keys):r for r in rows}
        require(len(index)==len(rows) and set(index)=={tuple(r[k] for k in keys) for r in template[section]},'审查集合重复或不一致')
        indexes[section]=index
        for k,r in index.items():approve(r,section+':'+str(k))
    def number(value,lo,hi,label):
        if value is None:pending.append(label)
        else:require(type(value) in (int,float) and math.isfinite(value) and lo<=value<=hi,label+'超出范围')
    shared_roots={r['node']:r['value'] for r in restored['review']['roots']}
    shared_edges={(e['feeder'],e['receiver']):e for e in restored['review']['edges']}
    for (node,),r in indexes['roots'].items():
        number(r['value'],0,100,'root:'+node)
        if node in shared_roots and r['value'] is not None:
            require(r['value']==shared_roots[node],'相同输入或保留输出在两组中不一致')
    for pair,r in indexes['edges'].items():
        number(r['alpha'],0,1,'alpha:'+str(pair));number(r['beta'],0,100,'beta:'+str(pair))
        if pair in shared_edges:
            require(all(r[k] is None or r[k]==shared_edges[pair][k] for k in ('alpha','beta')),'未改变的依赖参数在两组中不一致')
    return pending


def run(recovery,recovered_review=None,review=None,*,scenario='reviewed-recovery-context-v1'):
    restored=recovered.run(recovery,recovered_review,scenario=scenario)
    baseline=fixed.build(recovery)
    ledger=fixed_context(recovery,baseline,scenario)
    restored_nodes={n['id']:n for n in restored['ledger']['nodes']}
    for task,h in baseline['tasks'].items():
        original=recovery['input_snapshot']['normal_report']['source_report']['candidates'][h['original_candidate_id']]['plan']['steps'][-1]['required_capabilities']
        terminal=restored_nodes[restored['ledger']['targets'][task]]
        require(original==[terminal['capability']],'两组末端能力语义不同，须先审查目标映射')
    review=draft(ledger,restored) if review is None else deepcopy(review)
    pending=validate_review(ledger,restored,review)
    if restored['status']!='complete':pending.append('recovered_FDNA_review')
    if recovery['effective_policy'].get('deadlines_s'):pending.append('deadline_aware_comparison_not_implemented')
    result=dict(format_version='timed-fdna-comparison-report-1.0',status='blocked_pending_review' if pending else 'complete',
                recovery_sha256=baseline['recovery_sha256'],fixed_baseline=baseline,fixed_ledger=ledger,review=review,
                restored=restored,pending=pending,model=None,fixed_evaluation=None,rows=None,
                fixed_weighted_output=None,recovered_weighted_output=None,recovery_gain=None,independent_verification=None,
                metric=deepcopy(restored['review']['metric']),
                scope='same fault event and retained work; completion-gated eventual task output quality; no common deadline; not static FDNA loss or success probability')
    if not pending:
        # Each group has the identical metric and task weights. No scheduling
        # criterion weights or independently renormalized task weights enter.
        parameter_review=dict(metric=restored['review']['metric'],edges=review['edges'])
        model=recovered.compile_model(ledger,parameter_review) if ledger['nodes'] else None
        if model:
            model['label']='原分配可产生输出的FDNA状态'
            model['scope']='固定分配下可产生的输出质量；无法完成任务不建立虚构的零能力节点'
            evaluated=evaluate(model,dict(id=scenario,basis=review['decision']['basis'],node_values={r['node']:r['value'] for r in review['roots']}))
            require(evaluated['status']=='complete','固定分配状态仍有未知输入')
            evaluated['scope']=model['scope'];actual={r['id']:r['value'] for r in evaluated['nodes']}
        else:evaluated=None;actual={}
        independent=recovered.scalar_forward(ledger,review)
        error=max((abs(actual[n]-independent[n]) for n in actual),default=0)
        require(error<=1e-9,'固定分配FDNA与独立标量递推不一致')
        rows=[]
        for target in restored['targets']:
            task=target['task'];blocked=task in baseline['unable_to_complete_tasks']
            state=None if blocked else actual[ledger['targets'][task]]
            contribution=0 if blocked else target['weight']*state/100
            rows.append(dict(task=task,weight=target['weight'],fixed_has_output=not blocked,fixed_fdna_state=state,
                             fixed_contribution=contribution,recovered_fdna_state=target['state'],
                             recovered_contribution=target['weight']*target['state']/100))
        fixed_score=math.fsum(r['fixed_contribution'] for r in rows)
        restored_score=math.fsum(r['recovered_contribution'] for r in rows)
        gain=restored_score-fixed_score
        # Independently aggregate raw state and weight operands using Decimal.
        exact_fixed=sum((Decimal(str(r['weight']))*Decimal(str(r['fixed_fdna_state']))/100 for r in rows if r['fixed_has_output']),Decimal(0))
        exact_restored=sum((Decimal(str(r['weight']))*Decimal(str(r['recovered_fdna_state']))/100 for r in rows),Decimal(0))
        aggregation_error=max(abs(fixed_score-float(exact_fixed)),abs(restored_score-float(exact_restored)),abs(gain-float(exact_restored-exact_fixed)))
        require(aggregation_error<=1e-9,'独立汇总核验不一致')
        result.update(model=model,fixed_evaluation=evaluated,rows=rows,fixed_weighted_output=fixed_score,
                      recovered_weighted_output=restored_score,recovery_gain=gain,
                      independent_verification=dict(status='passed',scalar_maximum_error=error,aggregation_maximum_error=aggregation_error))
    result['result_sha256']=digest(result)
    return result


def verify(recovery,result):
    require(result==run(recovery,result['restored']['review'],result['review'],scenario=result['fixed_ledger']['scenario']),
            '数值对照与源记录重算不一致')
    return dict(status='passed',scope='reviewed_completion_gated_eventual_output_quality')

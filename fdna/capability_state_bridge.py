"""Scenario/member/capability identity, with reviewed capability dependencies.

This is a capability-state compiler. It never merges by role or member alone,
and never treats a physical communication channel as an approved dependency.
"""
from collections import defaultdict
from copy import deepcopy
import re

from .model import ModelError
from .structure import digest
from .workflow_common import text, make_model

VERSION='capability-state-review-1'
PHYSICAL_VERSION='capability-state-review-2'
AGGREGATION='unique_feeder_union_fdna'


def require(ok,message):
    if not ok:raise ModelError(message)


def node_id(scenario,subject,capability):
    return 'K_'+digest([scenario,subject,capability])[:24]


def canonical_capability(task,role,value):
    bindings=[b for b in task.get('ontology_bindings',[]) if b.get('role')==role and b.get('capability')==value and b.get('status')=='mapped']
    uris={b.get('canonical_uri') for b in bindings}
    require(len(uris)<=1,'能力别名绑定存在冲突')
    uri=next(iter(uris)) if uris else value
    require(isinstance(uri,str) and re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:',uri),'能力身份须有规范URI或明确的本体别名绑定，不能按角色或文字相似度合并')
    return uri


def projection(report,scenario,scope, *, physical_identity=None):
    from .equipment_bridge import selected_chain_records, chain_slots
    text(scenario,'分析场景');chains=selected_chain_records(report)
    require(isinstance(scope,list) and scope and all(isinstance(c,str) for c in scope) and len(set(scope))==len(scope) and set(scope)<=set(chains),'分析范围须为最终已选链的非空子集')
    tasks={t['task']:t for t in report['tasks']};states={};pairs=defaultdict(list)
    inferred=report.get('ontology_inference',{}).get('relations',{}).get('capabilities',{})
    for cid in sorted(scope):
        task,chain=chains[cid];slots=chain_slots(chain);stepnodes=[]
        for slot in slots:
            ordered=chain['plan']['mode']=='ordered_steps'
            step=next((s for s in chain['plan'].get('steps',[]) if s['id']==slot['key']),{})
            caps=step.get('required_capabilities') if ordered else tasks[task].get('required_capabilities',{}).get(slot['role'])
            require(isinstance(caps,list) and caps and all(isinstance(c,str) for c in caps),'能力身份须来自该环节明确的能力需求')
            require(len(set(caps))==len(caps),'环节能力URI重复')
            caps=sorted({canonical_capability(tasks[task],slot['role'],c) for c in caps})
            accepted=[s for s in tasks[task].get('selection',[]) if s.get('artifact')==slot['subject'] and s.get('accepted') is True and
                      (s.get('step')==slot['key'] if ordered else s.get('ontology_evidence',{}).get('role')==slot['role'])]
            require(accepted,'已选成员缺少该环节的通过筛选证据')
            available=set(inferred.get(slot['subject'],[]))|{c for s in accepted for c in s.get('ontology_capabilities',[])}
            require(set(caps)<=available,'能力URI没有成员本体能力证据，禁止按角色猜测')
            own=[]
            for capability in sorted(caps):
                n=node_id(scenario,slot['subject'],capability)
                ref=dict(task=task,chain_id=cid,slot_id=slot['key'],activity=slot.get('activity',{'insight':'observe','coordination':'decide','manifestation':'act'}[slot['role']]))
                if n not in states:
                    states[n]=dict(id=n,scenario=scenario,subject=slot['subject'],capability=capability,role=slot['role'],
                                   label=slot['subject']+' · '+re.split(r'[#:/]',capability)[-1],task_references=[])
                require(states[n]['role']==slot['role'],'同一成员能力URI出现冲突角色')
                states[n]['task_references'].append(ref);own.append(n)
            stepnodes.append(own)
        for index,(left,right) in enumerate(zip(stepnodes,stepnodes[1:])):
            a,b=slots[index],slots[index+1]
            links=[e for e in chain.get('link_evidence',[]) if
                   (e.get('used_from',e.get('from')),e.get('used_to',e.get('to')))==(a['subject'],b['subject']) and
                   e.get('communicates') is True and not e.get('blocking_issue_ids')]
            for feeder in left:
                for receiver in right:
                    pairs[feeder,receiver].append(dict(task=task,chain_id=cid,from_slot=a['key'],to_slot=b['key'],equipment_link_evidence=deepcopy(links)))
    for state in states.values():state['task_references'].sort(key=lambda r:(r['task'],r['chain_id'],r['slot_id']))
    if physical_identity is not None:
        from task_flow.physical_identity import validate
        identity=validate(physical_identity)
        require(identity==report.get('physical_identity'),'物理身份须由源报告贯通，不能另外替换')
        merged={};renames={}
        for old,state in states.items():
            alias=state['subject']
            require(alias in identity['role_to_physical'],'能力来源角色缺少物理映射：'+alias)
            owner=identity['role_to_physical'][alias];new=node_id(scenario,owner,state['capability']);renames[old]=new
            if new not in merged:
                merged[new]=dict(state,id=new,subject=owner,physical_id=owner,source_aliases=[],roles=[],task_references=[])
            target=merged[new]
            target['source_aliases'].append(alias);target['roles'].append(state['role'])
            target['task_references'].extend(state['task_references'])
        for state in merged.values():
            state['source_aliases']=sorted(set(state['source_aliases']));state['roles']=sorted(set(state['roles']))
            state['role']=state['roles'][0]
            state['label']='/'.join(state['source_aliases'])+' · '+re.split(r'[#:/]',state['capability'])[-1]
            state['task_references']=sorted({digest(r):r for r in state['task_references']}.values(),key=lambda r:(r['task'],r['chain_id'],r['slot_id']))
        normalized=defaultdict(list)
        for (a,b),refs in pairs.items():normalized[renames[a],renames[b]].extend(refs)
        return merged,normalized
    return states,pairs


def draft(report,scenario,chain_ids=None, *, physical_identity=False):
    scope=sorted(report.get('network',{}).get('chains',[])) if chain_ids is None else sorted(chain_ids)
    identity=report.get('physical_identity') if physical_identity else None
    require(not physical_identity or identity is not None,'源报告缺少物理身份登记')
    states,pairs=projection(report,scenario,scope,physical_identity=identity)
    for state in states.values():
        state.update(review_status='pending',review_note='',metric=None)
    reviews=[dict(id='dependency_'+digest([a,b])[:20],feeder=a,receiver=b,status='pending',
                  rationale='待确认：执行顺序及通信只提出候选，需声明能力供需含义',references=refs)
             for (a,b),refs in sorted(pairs.items())]
    result=dict(format_version=PHYSICAL_VERSION if physical_identity else VERSION,id='capabilities_'+digest(scenario)[:16],scenario=scenario,source_report_sha256=digest(report),
                chain_ids=scope,dependency_aggregation=AGGREGATION,states=sorted(states.values(),key=lambda n:n['id']),reviews=reviews,
                review_gate=dict(status='pending',reviewed_by='',note='成员＋能力状态语义；待确认依赖及统一输入聚合。未知SE与参数不自动补造。'))
    if physical_identity:result['physical_identity']=deepcopy(identity)
    return result


def compile_states(report,config):
    physical=config.get('format_version')==PHYSICAL_VERSION
    require(isinstance(config,dict) and set(config)=={'format_version','id','scenario','source_report_sha256','chain_ids','dependency_aggregation','states','reviews','review_gate'}|({'physical_identity'} if physical else set()),'能力状态映射字段缺失或未知')
    require(config['format_version'] in (VERSION,PHYSICAL_VERSION),'未知能力状态映射格式')
    require(config['source_report_sha256']==digest(report),'源报告已变化，须重新生成或审查能力状态映射')
    text(config['id'],'图id');require(config['dependency_aggregation']==AGGREGATION,'共享能力只支持按唯一供给能力并集递推，不能按任务次数重复加权')
    gate=config['review_gate'];require(isinstance(gate,dict) and gate.get('status')=='approved_assumption','能力状态及依赖映射尚未确认')
    text(gate.get('reviewed_by'),'登记人');text(gate.get('note'),'状态与聚合语义依据')
    expected,proposals=projection(report,config['scenario'],config['chain_ids'],physical_identity=config.get('physical_identity') if physical else None)
    require(isinstance(config['states'],list) and len(config['states'])==len(expected),'能力状态覆盖缺失或重复')
    states={}
    for state in config['states']:
        require(isinstance(state,dict) and set(state)=={'id','scenario','subject','capability','role','label','task_references','review_status','review_note','metric'}|({'physical_id','source_aliases','roles'} if physical else set()),'能力状态字段缺失或未知')
        n=state['id'];require(n in expected and n not in states,'能力状态ID未知或重复，不能按任务复制共享状态')
        for key in ('scenario','subject','capability','role','task_references')+(('physical_id','source_aliases','roles') if physical else ()):require(state[key]==expected[n][key],'成员、能力身份或任务引用与已选计划不一致')
        require(state['review_status']=='approved_assumption','能力状态尚未确认');text(state['review_note'],'状态审查说明');text(state['label'],'状态标签')
        metric=state['metric']
        if metric is not None:
            require(isinstance(metric,dict) and set(metric)=={'definition','raw_range','direction','normalization'},'SE指标声明字段错误')
            text(metric['definition'],'能力SE定义')
            require(metric['raw_range']==[0,1] and metric['direction']=='higher_is_better' and metric['normalization']=='100*x','SE指标须为[0,1]正向值乘100；不使用成员容量或链评分')
        states[n]=deepcopy(state)
    require(isinstance(config['reviews'],list) and len(config['reviews'])==len(proposals),'候选依赖须逐项登记，不能静默增删')
    seen=set();candidates=[];edges=[]
    for review in config['reviews']:
        require(isinstance(review,dict) and set(review)=={'id','feeder','receiver','status','rationale','references'},'依赖审查字段错误')
        a,b=review['feeder'],review['receiver'];key=(a,b)
        require(key in proposals and key not in seen,'依赖未知或重复');seen.add(key)
        require(review['id']=='dependency_'+digest([a,b])[:20] and review['references']==proposals[key],'依赖来源或任务引用被改动')
        require(review['status'] in ('approved_assumption','pending','rejected'),'未知依赖审查状态');text(review['rationale'],'依赖含义')
        export=review['status']=='approved_assumption'
        if export:
            require(a!=b,'共享能力合并后产生自环，首版DAG不支持，不得按任务拆回节点绕过')
            require(all(r['equipment_link_evidence'] for r in proposals[key]),'已批准依赖缺少已选链的有效通信依据')
            require(not review['rationale'].startswith('待确认：'),'依赖供需含义仍待确认')
            edges.append(dict(feeder=a,receiver=b))
        candidates.append(dict(**deepcopy(review),exported=export))
    states=dict(sorted(states.items()))
    network=dict(id=config['id'],nodes=sorted(states),edges=sorted(edges,key=lambda e:(e['feeder'],e['receiver'])))
    # Merging repeated execution states can create a cycle; never erase such edges.
    if edges:make_model(network)
    else:raise ModelError('没有已批准的能力依赖；请先审查候选边')
    instances={n:dict(**s,kind='member_capability_state',tasks=sorted({r['task'] for r in s['task_references']})) for n,s in states.items()}
    task_refs=defaultdict(list)
    for n,s in states.items():
        for ref in s['task_references']:task_refs[ref['task']].append(dict(node=n,chain_id=ref['chain_id'],slot_id=ref['slot_id'],activity=ref['activity']))
    side=dict(source_report_sha256=digest(report),scenario=config['scenario'],scope_chain_ids=sorted(config['chain_ids']),
              excluded_selected_chain_ids=sorted(set(report['network']['chains'])-set(config['chain_ids'])),
              capability_instances=instances,candidates=candidates,state_sharing=[],task_references=dict(sorted(task_refs.items())),
              review_gate=deepcopy(gate),policies=dict(node_identity='scenario_member_capability',task_membership_is_metadata=True,
                  dependency_aggregation=AGGREGATION,duplicate_task_edges_do_not_increase_weight=True,
                  whole_member_failure=False,topology_from_reviewed_assumptions=True,real_dependencies_verified=False))
    if physical:
        side['format_version']='physical-capability-sidecar-1.0'
        side['physical_identity']=deepcopy(config['physical_identity'])
        if report.get('provenance',{}).get('source_kind')=='verified_team_optimization_single_member_stages':
            side['upstream_normal_report_sha256']=report['provenance']['source_sha256']
        side['policies'].update(node_identity='scenario_physical_capability',whole_member_failure=True)
        side['legacy_node_mapping']={node_id(config['scenario'],alias,s['capability']):n for n,s in states.items() for alias in s['source_aliases']}
    return network,side


def model_template(network,side):
    model=make_model(network)
    model['label']='成员＋能力共享状态依赖网'
    model['scope']='同一场景内成员＋能力唯一；任务作为引用；参数、根SE及评价目标需另行登记。'
    members=sorted({state['subject'] for state in side['capability_instances'].values()})
    subject_ids={member:'member_'+digest(member)[:24] for member in members}
    model['subjects']=[dict(id=subject_ids[member],label=member,source_refs=['equations:eq1_eq2']) for member in members]
    for node in model['nodes']:
        state=side['capability_instances'][node['id']]
        node.update(label=state['label'],role=state['role'],subject=subject_ids[state['subject']])
        node['indicator']['label']=state['metric']['definition'] if state.get('metric') else '能力发挥状态SE（指标待登记）'
        node['indicator']['direction']='benefit' if state.get('metric') else 'unspecified'
    # alpha/beta remain None. Scenario-level root SE and target weights are not invented.
    return model


def validate_sidecar(model,side):
    """Keep imported analysis inputs faithful to their declared state identity."""
    scenario=text(side.get('scenario'),'能力映射场景');instances=side.get('capability_instances',{})
    require(set(instances)=={n['id'] for n in model['nodes']},'能力状态映射与模型不一致')
    refs=defaultdict(list);model_nodes={n['id']:n for n in model['nodes']}
    physical=side.get('policies',{}).get('node_identity')=='scenario_physical_capability'
    if physical:
        from task_flow.physical_identity import validate
        identity=validate(side.get('physical_identity'))
        require(side.get('format_version')=='physical-capability-sidecar-1.0','未知物理能力侧车版本')
        require(side.get('legacy_node_mapping')=={node_id(scenario,a,s['capability']):n for n,s in instances.items() for a in s.get('source_aliases',[])},'旧新能力身份映射不一致')
    for n,state in instances.items():
        require(state.get('scenario')==scenario and n==state.get('id')==node_id(scenario,state.get('subject'),state.get('capability')),'能力状态身份不符合场景＋成员＋能力规则')
        text(state.get('subject'),'成员');text(state.get('capability'),'能力URI')
        if physical:
            require(state.get('physical_id')==state['subject'] and state['subject'] in identity['equipment'],'能力物理身份不一致')
            aliases=state.get('source_aliases')
            require(isinstance(aliases,list) and aliases and len(set(aliases))==len(aliases),'能力来源别名缺失或重复')
            require(all(identity['role_to_physical'].get(a)==state['subject'] for a in aliases),'能力别名与物理身份冲突')
            require(state.get('role') in state.get('roles',[]),'能力角色来源不一致')
            require(model_nodes[n].get('subject')=='member_'+digest(state['subject'])[:24],'模型主体未贯通物理身份')
        canonical_capability({},state.get('role'),state['capability'])
        require(state.get('kind')=='member_capability_state','能力映射节点类型不一致')
        require('role' not in model_nodes[n] or model_nodes[n]['role']==state['role'],'模型节点类型与能力映射不一致')
        require(isinstance(state.get('task_references'),list) and state['task_references'],'能力节点缺少任务引用')
        require(len({digest(r) for r in state['task_references']})==len(state['task_references']),'能力任务引用重复')
        require(state.get('tasks')==sorted({r['task'] for r in state['task_references']}),'能力节点任务归属不一致')
        for r in state['task_references']:refs[r['task']].append(dict(node=n,chain_id=r['chain_id'],slot_id=r['slot_id'],activity=r['activity']))
    require(dict(sorted(refs.items()))==side.get('task_references'),'任务到能力节点的反向引用不一致')
    require(side.get('policies',{}).get('dependency_aggregation')==AGGREGATION,'能力状态输入聚合口径不一致')

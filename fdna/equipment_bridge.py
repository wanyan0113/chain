"""Explicit, reviewed activity-flow adapter; equipment links alone are insufficient."""
from copy import deepcopy
from collections import defaultdict
from .model import ModelError
from .structure import digest
from .workflow_common import make_model, text


def chain_slots(chain):
    """Validated execution instances; repeated roles never collapse into one node."""
    plan = chain.get('plan', {})
    roles = ('insight', 'coordination', 'manifestation')
    if plan.get('mode') == 'single_unit_per_role':
        artifacts = chain.get('artifacts', {})
        if not isinstance(artifacts, dict) or set(artifacts) != set(roles):
            raise ModelError('已选链须完整声明三类角色装备')
        slots = [dict(key=r, role=r, subject=text(artifacts[r], '装备主体')) for r in roles]
    elif plan.get('mode') == 'ordered_steps':
        steps = plan.get('steps')
        if not isinstance(steps, list) or not steps:
            raise ModelError('顺序计划须声明非空环节数组')
        slots = []
        activity_roles = dict(observe='insight', decide='coordination', act='manifestation', assess='insight')
        for step in steps:
            if not isinstance(step, dict):
                raise ModelError('环节须为对象')
            sid = text(step.get('id'), '环节编号')
            role = step.get('role')
            if role not in roles or activity_roles.get(step.get('activity')) != role:
                raise ModelError('环节活动与角色不一致')
            slots.append(dict(key=sid, step_id=sid, role=role,
                              subject=text(step.get('artifact'), '环节装备主体'), activity=step['activity']))
        if len({s['key'] for s in slots}) != len(slots):
            raise ModelError('环节编号重复')
        if chain.get('artifacts') != {s['key']: s['subject'] for s in slots}:
            raise ModelError('链环节装备与活动计划不一致')
        if any(a['subject'] == b['subject'] for a, b in zip(slots, slots[1:])):
            raise ModelError('相邻环节不可使用同一装备')
        connections = plan.get('connections')
        if not isinstance(connections, list) or len(connections) != len(slots)-1:
            raise ModelError('顺序计划须完整声明相邻连接')
        for edge, a, b in zip(connections, slots, slots[1:]):
            if (edge.get('from'), edge.get('to')) != (a['subject'], b['subject']) or edge.get('relation') not in ('communication', 'control'):
                raise ModelError('顺序计划连接与环节不一致')
    else:
        raise ModelError('仅支持单装备角色计划或单成员顺序环节计划')
    expected = {r: list(dict.fromkeys(s['subject'] for s in slots if s['role'] == r)) for r in roles}
    members = plan.get('members', {})
    if not isinstance(members, dict) or any(members.get(r, []) != expected[r] for r in roles) or set(members)-set(roles):
        raise ModelError('链角色装备与活动计划成员不一致')
    return slots


def selected_chain_records(report):
    """Resolve only the final selected chains; candidate chains never leak in."""
    if not isinstance(report,dict):raise ModelError('上游报告须为JSON对象')
    if report.get('status') != 'complete':
        raise ModelError('上游报告未完成')
    selected = report.get('network',{}).get('chains')
    if not isinstance(selected,list) or not selected or any(not isinstance(c,str) or not c.strip() for c in selected):
        raise ModelError('上游已选链须为非空编号数组')
    if len(selected) != len(set(selected)):
        raise ModelError('上游已选链重复')
    chains = {}
    if not isinstance(report.get('tasks'),list):raise ModelError('上游任务须为数组')
    for task in report['tasks']:
        if not isinstance(task,dict) or not isinstance(task.get('chains'),list):raise ModelError('上游任务缺少候选链数组')
        for chain in task['chains']:
            if not isinstance(chain,dict) or not isinstance(chain.get('id'),str):raise ModelError('候选链缺少编号')
            if chain['id'] in selected:
                if chain['id'] in chains:
                    raise ModelError('已选链编号不唯一')
                text(task.get('task'),'任务编号')
                chain_slots(chain)
                chains[chain['id']] = (task['task'], chain)
    if set(chains) != set(selected):
        raise ModelError('已选链引用不存在')
    return chains


def cross_chain_evidence(report, config, rule, left, right, chains, source_document):
    """Reviewed product delivery across selected chains; never infer from sharing."""
    contract=rule.get('cross_chain')
    if config.get('format_version')!='bridge-review-1' or not isinstance(contract,dict):
        raise ModelError('跨链状态关系须显式登记cross_chain产品契约并使用审查格式')
    required={'before_task','after_task','source_input_sha256','availability_basis'}
    if set(contract)!=required:raise ModelError('跨链产品契约字段缺失或未知')
    if not isinstance(source_document,dict):raise ModelError('跨链产品契约需要绑定原始设计输入source_document')
    from design.engine import validate_document
    validate_document(source_document)
    source_sha=digest(source_document)
    if source_sha!=report.get('input_sha256') or contract['source_input_sha256']!=source_sha:
        raise ModelError('跨链源设计输入摘要不一致')
    before,first=chains[left['chain_id']];after,second=chains[right['chain_id']]
    if (contract['before_task'],contract['after_task'])!=(before,after):raise ModelError('跨链契约任务与实例归属不一致')
    text(contract['availability_basis'],'跨任务产品保持与交付依据')
    dependencies=[d for d in source_document.get('dependencies',[]) if (d['before'],d['after'])==(before,after)]
    if len(dependencies)!=1:raise ModelError('跨链消费须有唯一、显式的上游任务先后约束')
    if not any(r.get('kind')=='serial' and (r.get('from'),r.get('to'))==(left['chain_id'],right['chain_id']) for r in report['network'].get('relations',[])):
        raise ModelError('跨链先后约束不在最终已选网关系中')
    from .workflow_common import number
    end=first.get('end_s');start=second.get('start_s');gap=dependencies[0]['gap_s']
    number(end,'供给任务完成时间',0);number(start,'接收任务开始时间',0);number(gap,'产品交付间隔',0)
    if start<end+gap:raise ModelError('跨链产品尚未完成或未满足交付间隔')
    links=[]
    for link in source_document['links']:
        if (link['from'],link['to'])!=(left['subject'],right['subject']):continue
        if (link.get('communicates') is True and not link.get('blocking_issue_ids') and
                link['distance']['unit']==link['max_distance']['unit'] and
                0<=link['distance']['value']<link['max_distance']['value']):links.append(deepcopy(link))
    return links,dict(source_input_sha256=source_sha,before_task=before,after_task=after,
                      producer_complete_s=end,consumer_start_s=start,gap_s=gap,
                      availability_basis=contract['availability_basis'],
                      semantics='explicit task-conditioned product delivery; no state merging or implicit dependency inference')


def bridge(report, config, *, source_document=None):
    if not isinstance(config,dict):raise ModelError('能力映射须为JSON对象')
    version=config.get('format_version')
    if version in ('capability-state-review-1','capability-state-review-2'):
        from .capability_state_bridge import compile_states
        return compile_states(report,config)
    if version is not None and version!='bridge-review-1':raise ModelError('未知桥接审查格式')
    if 'source_report_sha256' in config and config['source_report_sha256']!=digest(report):
        raise ModelError('映射绑定的上游报告已变化，请重新生成或重新审查映射')
    if version=='bridge-review-1':
        if not config.get('source_report_sha256'):raise ModelError('审查映射必须绑定源报告摘要')
        gate=config.get('review_gate',{})
        if gate.get('status')!='approved_assumption':raise ModelError('映射草稿尚未完成模拟工作假设审查')
        for field in ('reviewed_by','note'):text(gate.get(field),'审查登记'+field)
        for item in config.get('activities',[])+config.get('state_sharing',[]):
            if item.get('review_status')!='approved_assumption':raise ModelError('能力实例或共享状态尚未完成审查')
            text(item.get('review_note'),'实例审查说明')
        for item in config.get('activities',[]):
            if item.get('metric',{}).get('definition','').startswith('待填写：'):raise ModelError('SE指标定义仍为占位文本')
            if any(item.get(f,'').startswith('待确认：') for f in ('context','state_identity_reason')):raise ModelError('能力场景或状态身份仍为待确认占位文本')
        for item in config.get('state_sharing',[]):
            if any(item.get(f,'').startswith('待确认：') for f in ('rationale','coupling','resource_scope')):raise ModelError('共享状态方案仍为待确认占位文本')
    chains=selected_chain_records(report)
    selected=list(chains)
    scope = config['chain_ids']
    if not scope or len(scope) != len(set(scope)) or not set(scope) <= set(chains):
        raise ModelError('分析范围须为已选链的非空子集')
    activities = {}; bindings = set()
    for item in config['activities']:
        n = text(item['id'], '能力实例id')
        if n in activities or item['chain_id'] not in scope:
            raise ModelError('能力实例重复或不在分析范围内')
        task, chain = chains[item['chain_id']]
        ordered = chain['plan']['mode'] == 'ordered_steps'
        slot_id = item.get('step_id') if ordered else item['role']
        slot = next((s for s in chain_slots(chain) if s['key'] == slot_id), None)
        if slot is None or slot['role'] != item['role'] or slot['subject'] != item['subject']:
            raise ModelError('能力主体不是该已选链对应角色装备')
        key = (item['chain_id'], slot_id)
        if key in bindings:
            raise ModelError('同一链角色或环节重复绑定；共享状态须另行审查')
        bindings.add(key)
        for field in ('context', 'state_identity_reason'):
            text(item[field], field)
        metric = item['metric']
        if metric.get('direction') != 'higher_is_better' or metric.get('normalization') != '100*x' or metric.get('raw_range') != [0, 1]:
            raise ModelError('首版SE须声明[0,1]正向质量指标乘100；不得使用链排名分数')
        text(metric['definition'], '指标定义')
        for field in ('inputs', 'outputs'):
            if not isinstance(item[field], list) or len(item[field]) != len(set(item[field])):
                raise ModelError('输入输出标识须为不重复数组')
            for token in item[field]: text(token, '数据产品标识')
        activities[n] = deepcopy(item)
    expected = {(c, s['key']) for c in scope for s in chain_slots(chains[c][1])}
    if bindings != expected:
        raise ModelError('范围内链角色或环节必须完整映射')
    # Reusing subjects across tasks or execution steps requires a state contract.
    shared=defaultdict(list)
    for n,item in activities.items(): shared[item['subject'],item['role']].append(n)
    required={key:set(value) for key,value in shared.items() if len(value)>1}
    registry={}
    for policy in config.get('state_sharing',[]):
        key=policy['subject'],policy['role']
        if key in registry or key not in required or set(policy['instance_ids'])!=required[key] or len(policy['instance_ids'])!=len(required[key]):
            raise ModelError('共享主体登记重复或实例覆盖不一致')
        if policy['mode']!='task_conditioned_outputs': raise ModelError('首版共享主体须显式采用不同任务产品状态')
        for field in ('rationale','coupling','resource_scope'):text(policy[field],field)
        registry[key]=deepcopy(policy)
    if set(registry)!=set(required): raise ModelError('共享装备跨任务或环节状态尚未登记，禁止自动复制或合并')
    # Product matching proposes candidates. Missing reviews remain pending.
    rules = deepcopy(config['reviews'])
    reviewed = {(r['feeder'], r['receiver'], r.get('product')) for r in rules}
    for a in sorted(activities):
        for b in sorted(activities):
            if a == b or activities[a]['chain_id'] != activities[b]['chain_id']: continue
            for token in sorted(set(activities[a]['outputs']) & set(activities[b]['inputs'])):
                if (a,b,token) not in reviewed:
                    rules.append(dict(id=f'auto_{a}_{b}_{token}', feeder=a, receiver=b, product=token,
                        status='pending', rationale='输入输出名称匹配自动提出；尚无人审查，不导出'))
    candidates = []; edges = []; pairs = set(); ids = set(); claims=set()
    for rule in rules:
        rid = text(rule['id'], '审查id')
        if rid in ids: raise ModelError('审查id重复')
        ids.add(rid)
        a, b = rule['feeder'], rule['receiver']
        if a not in activities or b not in activities or a == b:
            raise ModelError('候选边引用未知实例或自环')
        left, right = activities[a], activities[b]
        token = rule.get('product')
        if token is not None:text(token,'产品标识')
        claim=(a,b,token)
        if claim in claims:raise ModelError('同一产品依赖有重复或冲突审查记录')
        claims.add(claim)
        matched = bool(token and token in left['outputs'] and token in right['inputs'])
        chain = chains[left['chain_id']][1]
        crossing=left['chain_id']!=right['chain_id']
        cross_evidence=None
        if crossing:
            links,cross_evidence=cross_chain_evidence(report,config,rule,left,right,chains,source_document)
        else:
            if 'cross_chain' in rule:raise ModelError('同链依赖不能声明跨链契约')
            links = [e for e in chain['link_evidence']
                 if (e.get('used_from', e['from']), e.get('used_to', e['to'])) == (left['subject'], right['subject'])
                 and e.get('communicates') is True and not e.get('blocking_issue_ids')]
        status = rule['status']
        if status not in ('approved_assumption', 'pending', 'rejected'):
            raise ModelError('未知审查状态')
        text(rule['rationale'], '审查依据')
        export = status == 'approved_assumption'
        if export and (not matched or not links):
            raise ModelError('批准边必须同时具有直接设备连接与显式输入输出消费依据')
        if export:
            if (a, b) in pairs: raise ModelError('重复导出依赖边')
            pairs.add((a, b)); edges.append(dict(feeder=a, receiver=b))
        candidates.append(dict(**deepcopy(rule), product_matched=matched,
                               equipment_link_evidence=deepcopy(links), exported=export,
                               **({'cross_chain_evidence':cross_evidence} if crossing else {})))
    network = dict(id=config['id'], nodes=sorted(activities), edges=sorted(edges, key=lambda e:(e['feeder'],e['receiver'])))
    make_model(network)  # rejects cycles, unknown references and empty edge sets
    return network, dict(source_report_sha256=digest(report), scope_chain_ids=sorted(scope),
        excluded_selected_chain_ids=sorted(set(selected)-set(scope)), capability_instances=activities,
        candidates=candidates, state_sharing=list(registry.values()),
        review_gate=deepcopy(config.get('review_gate')),
        upstream_relations_not_exported=deepcopy(report['network'].get('relations', [])),
        policies=dict(topology_from_reviewed_assumptions=True, topology_learned_from_se=False,
                      transitive_edges_added=False, score_used_as_se=False, real_dependencies_verified=False))

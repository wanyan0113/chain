"""Literature-inspired route contribution and deletion validation on capability DAGs.

R counts weighted surviving dependency routes, not FDNA SE or executable task
chains. Reachability is an OR-of-routes structural measure, never an assertion
that one parent suffices for a multi-input FDNA capability. Targets remain
candidate capabilities (unlike the literature's external action targets).
"""
from itertools import combinations, product
import math

from .model import ModelError
from .structure import digest

REFERENCE='DOI:10.12305/j.issn.1001-506X.2023.03.14 sections 2.5, 3.3'


def require(ok,message):
    if not ok:raise ModelError(message)


def ordered(rows,key='score'):
    result=sorted(rows,key=lambda r:(-r[key],r['id']))
    anchor=None;rank=0
    for i,row in enumerate(result):
        if anchor is None or abs(row[key]-anchor)>1e-10:rank=i+1;anchor=row[key]
        row['rank']=rank
    return result


def tied_static_order(objects,scores,tolerance=1e-10):
    """Freeze IDs within declared ties, including floating-point roundoff."""
    ranked=sorted(objects,key=lambda x:(-scores[x],x));result=[];group=[];anchor=None
    for item in ranked:
        if anchor is not None and anchor-scores[item]>tolerance:
            result.extend(sorted(group));group=[];anchor=None
        if anchor is None:anchor=scores[item]
        group.append(item)
    return result+sorted(group)


def settings(model,config):
    raw=config.get('route_analysis',{})
    require(isinstance(raw,dict),'route_analysis须为对象')
    require(set(raw)<= {'edge_probabilities','probability_basis','max_routes','max_search_states','max_probability_states','max_operations','deletion_budget'},'路线分析配置含未知字段')
    policy=dict(max_routes=250,max_search_states=10000,max_probability_states=4096,max_operations=2000000,deletion_budget=3)
    policy.update({k:v for k,v in raw.items() if k in policy})
    for k,v in policy.items():require(type(v) is int and v>0,k+'须为正整数')
    require(policy['max_routes']<=10000 and policy['max_search_states']<=100000 and policy['deletion_budget']<=20,'路线搜索或移除预算过大')
    require(policy['max_probability_states']<=65536 and policy['max_operations']<=10000000,'路线分析预算过大，请拆分案例')
    edges=sorted((e['feeder'],e['receiver']) for e in model['edges'])
    probabilities={e:1. for e in edges}
    explicit='edge_probabilities' in raw
    if explicit:
        require(isinstance(raw['edge_probabilities'],list),'边概率须为记录数组')
        probabilities={}
        for r in raw['edge_probabilities']:
            require(isinstance(r,dict) and set(r)=={'feeder','receiver','probability'},'边概率记录字段错误')
            key=r['feeder'],r['receiver'];p=r['probability']
            require(key in edges and key not in probabilities,'边概率引用未知或重复边')
            require(type(p) in (int,float) and math.isfinite(p) and 0<=p<=1,'关系成功概率须在[0,1]')
            probabilities[key]=p
        require(set(probabilities)==set(edges),'须显式登记每条依赖边的概率')
        require(isinstance(raw.get('probability_basis'),str) and raw['probability_basis'].strip(),'须说明概率依据，不可由FDNA参数推断')
    elif 'probability_basis' in raw:raise ModelError('概率依据缺少逐边概率')
    return policy,edges,probabilities,('explicit_independent_edge_probabilities' if explicit else 'deterministic_topology_no_probability_estimate')


def route_contexts(model,config,mapping=None):
    """Bind source, target, nodes AND edges to one task/selected chain.

    Shared capability identities do not authorize cross-task substitutions.
    Unmapped synthetic DAGs retain explicitly labelled topology-only analysis.
    """
    ids={n['id'] for n in model['nodes']}
    edges={(e['feeder'],e['receiver']) for e in model['edges']}
    sources=set(config['path_sources']);targets=set(config['targets'])
    side=(mapping or {}).get('sidecar',mapping or {})
    if 'task_references' not in side:
        require(side.get('policies',{}).get('node_identity')!='scenario_member_capability','成员能力映射缺少任务引用，不能退回全源到全目标路线')
        return 'topology_only',[dict(id='topology',task=None,chain_id=None,nodes=sorted(ids),edges=[list(e) for e in sorted(edges)],sources=sorted(sources),targets=sorted(targets))]
    refs=side['task_references'];require(isinstance(refs,dict) and refs,'任务路线绑定须有非空任务引用')
    groups={}
    for task,rows in sorted(refs.items()):
        require(isinstance(rows,list) and rows,'任务节点引用须非空')
        for row in rows:
            require(row.get('node') in ids and isinstance(row.get('chain_id'),str) and row['chain_id'],'任务路线节点或链编号无效')
            groups.setdefault((task,row['chain_id']),set()).add(row['node'])
    memberships={key:set() for key in groups}
    for candidate in side.get('candidates',[]):
        if not candidate.get('exported'):continue
        pair=candidate['feeder'],candidate['receiver']
        require(pair in edges,'任务边引用与模型不一致')
        for ref in candidate.get('references',[]):
            key=ref.get('task'),ref.get('chain_id')
            require(key in groups and set(pair)<=groups[key],'依赖边的任务／链引用与节点归属不一致')
            memberships[key].add(pair)
    contexts=[]
    for (task,chain),nodes in sorted(groups.items()):
        own_targets=targets&nodes
        if not own_targets:continue
        own_sources=sources&nodes
        require(own_sources,'评价目标所在任务没有已登记供给源，不能借用其他任务来源')
        contexts.append(dict(id='task-'+digest([task,chain])[:20],task=task,chain_id=chain,nodes=sorted(nodes),edges=[list(e) for e in sorted(memberships[task,chain])],sources=sorted(own_sources),targets=sorted(own_targets)))
    require(set().union(*(set(c['targets']) for c in contexts))==targets,'任务路线绑定未覆盖全部评价目标')
    return 'task_bound',contexts


def enumerate_routes(model,sources,targets,policy,contexts=None):
    adjacency={n['id']:[] for n in model['nodes']}
    for e in model['edges']:adjacency[e['feeder']].append(e['receiver'])
    contexts=contexts or [dict(id='topology',task=None,chain_id=None,nodes=sorted(adjacency),edges=[[e['feeder'],e['receiver']] for e in model['edges']],sources=sources,targets=list(targets))]
    todo=[(c,[n]) for c in reversed(contexts) for n in sorted(c['sources'],reverse=True)];routes=[];visits=0
    allowed={c['id']:{tuple(e) for e in c['edges']} for c in contexts}
    while todo:
        context,path=todo.pop();visits+=1
        if visits>policy['max_search_states']:return [],False,visits
        if len(path)>1 and path[-1] in context['targets']:
            if len(routes)>=policy['max_routes']:return [],False,visits
            routes.append(dict(id='route-'+digest([context['id'],path])[:16],context_id=context['id'],task=context['task'],chain_id=context['chain_id'],nodes=path,edges=[list(e) for e in zip(path,path[1:])],source=path[0],target=path[-1],edge_count=len(path)-1))
        # A declared target may also be an intermediate capability for another target.
        todo.extend((context,path+[n]) for n in sorted(adjacency[path[-1]],reverse=True) if n not in path and (path[-1],n) in allowed[context['id']])
    return routes,True,visits


def analyze(model,config,structure,node_analysis,mapping=None):
    policy,edges,probabilities,kind=settings(model,config)
    weights=config['targets'];total=math.fsum(weights.values());weights={n:w/total for n,w in weights.items()}
    sources=sorted(config['path_sources']);ids=sorted(n['id'] for n in model['nodes'])
    require(set(sources)<=set(ids),'路线源引用未知能力')
    scope,contexts=route_contexts(model,config,mapping)
    routes,complete,visits=enumerate_routes(model,sources,weights,policy,contexts)
    result=dict(format_version='capability-route-criticality-1.1',reference=REFERENCE,route_scope=scope,contexts=contexts,
                adaptation='weighted successful dependency-route counts R; structural target reachability; exact edge-state enumeration; static deletion comparison',
                status='complete',mode=kind,search_complete=complete,search_visits=visits,policy=policy,
                sources=sources,weights=weights,edge_probabilities=[dict(feeder=a,receiver=b,probability=probabilities[a,b]) for a,b in edges],
                probability_basis=config.get('route_analysis',{}).get('probability_basis','No success probabilities supplied: all declared edges present; no estimated task reliability'),
                assumptions=['Directed dependency routes, not paper closed-loop templates or verified alternative execution plans.',
                             'At least one route means structural reachability only; FDNA parents may all be required.',
                             'External literature target T differs from the evaluated terminal capability; all ability endpoints remain candidates.',
                             'If probabilities are supplied, edge events are independent and shared once across routes; alpha/beta/SE are not probabilities.',
                             'Task-bound routes preserve task and chain identity on every edge; shared nodes do not permit task switching.',
                             'No probabilistic node failures, rerouting, scheduling or recovery are inferred.'],
                routes=[],node_rankings=[],edge_rankings=[],curves=[],cut_sets=[])
    if set(sources)&set(weights):result['status']='source_target_overlap_not_supported';return result
    if not complete:result['status']='route_search_truncated';return result
    variable=[e for e in edges if 0<probabilities[e]<1];state_count=2**len(variable)
    budget=min(policy['deletion_budget'],len(edges))
    objects=len(ids)+len(edges)
    cut_count=sum(math.comb(len(edges),k) for k in range(1,min(2,len(edges))+1))
    bound=state_count*max(1,len(routes))*(2+objects+7*(max(budget,min(policy['deletion_budget'],len(ids)))+1)+cut_count*(1+2*len(weights)))
    if state_count>policy['max_probability_states'] or bound>policy['max_operations']:
        result.update(status='budget_exceeded',estimated_operations=bound,probability_states=state_count)
        return result
    node_r=dict.fromkeys(ids,0.);edge_r=dict.fromkeys(edges,0.)
    for route in routes:
        p=math.prod(probabilities[tuple(e)] for e in route['edges'])
        route.update(survival_probability=p,exposure_probability=1-p,weighted_route_contribution=weights[route['target']]*p)
        for n in route['nodes']:node_r[n]+=route['weighted_route_contribution']
        for e in route['edges']:edge_r[tuple(e)]+=route['weighted_route_contribution']
    states=[]
    for bits in product((0,1),repeat=len(variable)):
        alive={e for e in edges if probabilities[e]==1}
        alive.update(e for e,b in zip(variable,bits) if b)
        mass=math.prod(probabilities[e] if b else 1-probabilities[e] for e,b in zip(variable,bits))
        if mass:states.append((alive,mass))
    calls=0
    def effectiveness(removed_nodes=(),removed_edges=()):
        nonlocal calls
        calls+=1;ns=set(removed_nodes);es={tuple(e) for e in removed_edges};value=0.;by_target=dict.fromkeys(weights,0.)
        for alive,mass in states:
            reachable=set()
            for route in routes:
                if not ns.intersection(route['nodes']) and all(tuple(e) in alive and tuple(e) not in es for e in route['edges']):reachable.add(route['target'])
            for target in reachable:by_target[target]+=mass
        value=math.fsum(weights[t]*by_target[t] for t in weights)
        return value,by_target
    base,coverage=effectiveness()
    nodes=[];edge_rows=[]
    for n in ids:
        after,per_target=effectiveness([n])
        nodes.append(dict(id=n,score=node_r[n],deletion_loss=base-after,after=after,per_target=per_target,is_evaluation_target=n in weights,route_count=sum(n in r['nodes'] for r in routes)))
    for a,b in edges:
        after,per_target=effectiveness(removed_edges=[(a,b)])
        edge_rows.append(dict(id=a+' → '+b,feeder=a,receiver=b,score=edge_r[a,b],deletion_loss=base-after,after=after,per_target=per_target,route_count=sum([a,b] in r['edges'] for r in routes)))
    result.update(routes=routes,probability_states=len(states),baseline_effectiveness=base,baseline_target_reachability=coverage,
                  node_rankings=ordered(nodes),edge_rankings=ordered(edge_rows),
                  node_deletion_rankings=ordered([dict(r) for r in nodes],'deletion_loss'),edge_deletion_rankings=ordered([dict(r) for r in edge_rows],'deletion_loss'))
    fdna={r['id']:r['mean_loss'] for r in node_analysis.get('rankings',[]) if r['fraction']==config['primary_fraction']}
    structural={r['id']:r for r in structure['nodes']}
    for kind_,objects_,r_scores in [('node',ids,node_r),('edge',edges,edge_r)]:
        methods={'route_R':tied_static_order(objects_,r_scores)}
        if kind_=='node':
            methods['degree']=sorted(ids,key=lambda n:(-(structural[n]['in_degree']+structural[n]['out_degree']),n))
            methods['betweenness']=sorted(ids,key=lambda n:(-structural[n]['betweenness'],n))
            methods['closeness_out']=sorted(ids,key=lambda n:(-structural[n]['closeness_out'],n))
            if set(fdna)==set(ids):methods['fdna_loss']=sorted(ids,key=lambda n:(-fdna[n],n))
        else:
            methods['single_deletion_loss']=[(r['feeder'],r['receiver']) for r in result['edge_deletion_rankings']]
        for method,order in methods.items():
            rows=[]
            for k in range(min(policy['deletion_budget'],len(order))+1):
                chosen=order[:k];after,_=effectiveness(chosen if kind_=='node' else (),chosen if kind_=='edge' else ())
                rows.append(dict(removed_count=k,removed=[list(v) if isinstance(v,tuple) else v for v in chosen],effectiveness=after,loss=base-after))
            result['curves'].append(dict(kind=kind_,method=method,ordering='initial_static; IDs resolve displayed ties only',points=rows))
    # Enumerate single/pair cuts, including pair losses not implied by single losses.
    singles={tuple([r['feeder'],r['receiver']]):r['deletion_loss'] for r in edge_rows}
    for k in range(1,min(2,len(edges))+1):
        for chosen in combinations(edges,k):
            after,per_target=effectiveness(removed_edges=chosen)
            disconnected=[t for t in weights if coverage[t]>0 and per_target[t]<=1e-12]
            minimal=[t for t in disconnected if all(effectiveness(removed_edges=sub)[1][t]>1e-12 for sub in combinations(chosen,k-1))]
            result['cut_sets'].append(dict(edges=[list(e) for e in chosen],budget=k,loss=base-after,
                                          sum_single_losses=sum(singles[e] for e in chosen),minimal_cut_targets=minimal))
    result['computation']=dict(effectiveness_evaluations=calls,probability_states=len(states),route_count=len(routes))
    result['interpretation']='R measures weighted route participation; deletion loss measures irreplaceability within this declared topology. Tied values remain tied. Curves do not establish a universally best method.'
    return result

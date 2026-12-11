"""Independent dynamic-programming R and reachability replay for route reports."""
from itertools import product
import math
from .model import ModelError,topology


def verify(model,config,result,mapping=None):
    if result['status']!='complete':
        return dict(status='not_verified',reason=result['status'])
    tol=1e-9;checks=0;max_error=0.
    def close(a,b):
        nonlocal checks,max_error
        checks+=1;error=abs(a-b);max_error=max(max_error,error)
        if error>tol:raise ModelError('路线分析独立核验不一致')
    ids=topology(model);edges=[(e['feeder'],e['receiver']) for e in model['edges']]
    if result.get('format_version')!='capability-route-criticality-1.1':
        raise ModelError('历史路线结果未核对任务绑定，请重新计算')
    side=(mapping or {}).get('sidecar',mapping or {})
    if 'task_references' in side:
        groups={}
        for task,rows in side['task_references'].items():
            for row in rows:groups.setdefault((task,row['chain_id']),set()).add(row['node'])
        expected_contexts=[]
        for (task,chain),nodes in sorted(groups.items()):
            targets=set(config['targets'])&nodes
            if not targets:continue
            owned={(e['feeder'],e['receiver']) for e in side['candidates'] if e.get('exported') and any(r.get('task')==task and r.get('chain_id')==chain for r in e.get('references',[]))}
            from .structure import digest
            expected_contexts.append(dict(id='task-'+digest([task,chain])[:20],task=task,chain_id=chain,nodes=sorted(nodes),edges=[list(e) for e in sorted(owned)],sources=sorted(set(config['path_sources'])&nodes),targets=sorted(targets)))
        scope='task_bound'
    else:
        expected_contexts=[dict(id='topology',task=None,chain_id=None,nodes=sorted(ids),edges=[list(e) for e in sorted(edges)],sources=sorted(config['path_sources']),targets=sorted(config['targets']))]
        scope='topology_only'
    if result.get('contexts')!=expected_contexts or result.get('route_scope')!=scope:
        raise ModelError('任务路线绑定与输入任务／链／边来源不一致')
    contexts={c['id']:c for c in expected_contexts}
    p={(r['feeder'],r['receiver']):r['probability'] for r in result['edge_probabilities']}
    raw=config.get('route_analysis',{}).get('edge_probabilities')
    expected={(r['feeder'],r['receiver']):r['probability'] for r in raw} if raw is not None else dict.fromkeys(edges,1.)
    if p!=expected:raise ModelError('路线概率与配置不一致')
    total=sum(config['targets'].values());w={n:v/total for n,v in config['targets'].items()}
    sources=set(config['path_sources']);incoming={n:[] for n in ids};outgoing={n:[] for n in ids}
    for a,b in edges:incoming[b].append(a);outgoing[a].append(b)
    node_r=dict.fromkeys(ids,0.);edge_r=dict.fromkeys(edges,0.);route_count=0
    for context in contexts.values():
        allowed={tuple(e) for e in context['edges']}
        forward={};counts={};back={}
        for n in ids:
            forward[n]=(1. if n in context['sources'] else 0.)+sum(forward[a]*p[a,n] for a in incoming[n] if (a,n) in allowed)
            counts[n]=int(n in context['sources'])+sum(counts[a] for a in incoming[n] if (a,n) in allowed)
        for n in reversed(ids):back[n]=(w.get(n,0.) if n in context['targets'] else 0.)+sum(p[n,b]*back[b] for b in outgoing[n] if (n,b) in allowed)
        route_count+=sum(counts[t] for t in context['targets'])
        for n in ids:node_r[n]+=forward[n]*back[n]
        for a,b in allowed:edge_r[a,b]+=forward[a]*p[a,b]*back[b]
    close(len(result['routes']),route_count)
    variable=[e for e in edges if 0<p[e]<1]
    states=[]
    for bits in product((0,1),repeat=len(variable)):
        alive={e for e in edges if p[e]==1}|{e for e,b in zip(variable,bits) if b}
        mass=math.prod(p[e] if bit else 1-p[e] for e,bit in zip(variable,bits))
        if mass:states.append((alive,mass))
    def ef(ns=(),es=()):
        ns=set(ns);es={tuple(e) for e in es};reliability=dict.fromkeys(w,0.)
        for alive,mass in states:
            reached=set()
            for context in contexts.values():
                allowed={tuple(e) for e in context['edges']}
                seen=set(context['sources'])-ns;pending=list(seen)
                for n in pending:
                    for nxt in outgoing[n]:
                        if nxt not in ns and nxt not in seen and (n,nxt) in alive and (n,nxt) not in es and (n,nxt) in allowed:
                            seen.add(nxt);pending.append(nxt)
                reached.update(set(context['targets'])&seen)
            for t in w:
                if t in reached:reliability[t]+=mass
        return sum(w[t]*reliability[t] for t in w),reliability
    base,coverage=ef();close(result['baseline_effectiveness'],base)
    for t in w:close(result['baseline_target_reachability'][t],coverage[t])
    for name,key,which in [('node_rankings','score','node'),('node_deletion_rankings','deletion_loss','node'),('edge_rankings','score','edge'),('edge_deletion_rankings','deletion_loss','edge')]:
        entries=result[name]
        if len(entries)!=(len(ids) if which=='node' else len(edges)):raise ModelError('路线排名漏项')
        for row in entries:
            item=row['id'] if which=='node' else (row['feeder'],row['receiver'])
            after,per_target=ef([item] if which=='node' else (),[item] if which=='edge' else ())
            close(row['score'],node_r[item] if which=='node' else edge_r[item]);close(row['deletion_loss'],base-after);close(row['after'],after)
            for t in w:close(row['per_target'][t],per_target[t])
            close(row['rank'],1+sum(r[key]>row[key]+1e-10 for r in entries))
    for route in result['routes']:
        ns=route['nodes'];es=list(zip(ns,ns[1:]))
        context=contexts.get(route.get('context_id'))
        if not context or route.get('task')!=context['task'] or route.get('chain_id')!=context['chain_id'] or ns[0] not in context['sources'] or ns[-1] not in context['targets'] or any(list(e) not in context['edges'] for e in es) or len(set(ns))!=len(ns):raise ModelError('非法或跨任务拼接的依赖路线')
        if route['edges']!=[list(e) for e in es] or route['source']!=ns[0] or route['target']!=ns[-1]:raise ModelError('路线节点与边记录不一致')
        close(route['survival_probability'],math.prod(p[e] for e in es));close(route['weighted_route_contribution'],w[ns[-1]]*math.prod(p[e] for e in es))
    if len({(r['context_id'],tuple(r['nodes'])) for r in result['routes']})!=len(result['routes']):raise ModelError('重复路线')
    for curve in result['curves']:
        if curve['method']=='route_R':
            scores=node_r if curve['kind']=='node' else edge_r
            # Independent DP may differ by machine epsilon from route products.
            # Resolve the declared tolerance ties by ID, not that roundoff.
            remaining=sorted(scores,key=lambda x:(-scores[x],x));expected_order=[]
            while remaining:
                anchor=scores[remaining[0]];tied=[x for x in remaining if anchor-scores[x]<=1e-10]
                expected_order.extend(sorted(tied));remaining=[x for x in remaining if x not in tied]
            expected_order=[list(x) if isinstance(x,tuple) else x for x in expected_order]
            for point in curve['points']:
                if point['removed']!=expected_order[:point['removed_count']]:raise ModelError('路线贡献累计顺序不一致')
        for point in curve['points']:
            removed=point['removed'];after,_=ef(removed if curve['kind']=='node' else (),removed if curve['kind']=='edge' else ())
            close(point['effectiveness'],after);close(point['loss'],base-after)
    for cut in result['cut_sets']:
        after,reliability=ef(es=cut['edges']);close(cut['loss'],base-after)
        close(cut['sum_single_losses'],sum(base-ef(es=[e])[0] for e in cut['edges']))
        expected=[]
        for t in w:
            if coverage[t]>0 and reliability[t]<=1e-12 and all(ef(es=[e for i,e in enumerate(cut['edges']) if i!=drop])[1][t]>1e-12 for drop in range(len(cut['edges']))):expected.append(t)
        if sorted(expected)!=sorted(cut['minimal_cut_targets']):raise ModelError('最小割集核验失败')
    return dict(status='passed',method='independent_forward_backward_route_counts_and_BFS_edge_state_replay',value_checks=checks,max_error=max_error)

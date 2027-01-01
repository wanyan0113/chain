"""Independent Floyd distances and shortest-path factorization for centrality."""
import math

from .graph_analysis import topology, topology_sha, METRICS, POLICY
from .model import ModelError
from .structure import digest


def verify(report, *, equipment=False):
    if digest({k:v for k,v in report.items() if k!='result_sha256'})!=report['result_sha256']:
        raise ModelError('结构结果摘要不一致')
    graph=topology(report['topology'],equipment=equipment);ids=[n['id'] for n in graph['nodes']];N=len(ids);inf=float('inf')
    if report.get('format_version')!=('formation-equipment-analysis-1.0' if equipment else 'capability-graph-analysis-1.0') or report.get('metric_labels')!=METRICS:raise ModelError('结构格式或指标定义不一致')
    if report['policy']!=POLICY or topology_sha(graph)!=report['topology_sha256']:raise ModelError('结构计算口径或拓扑绑定不一致')
    distance={s:{t:0 if s==t else inf for t in ids} for s in ids}
    outgoing={s:[] for s in ids};undirected={s:set() for s in ids}
    for e in graph['edges']:
        a,b=e['feeder'],e['receiver'];distance[a][b]=1;outgoing[a].append(b);undirected[a].add(b);undirected[b].add(a)
    for k in ids:
        for s in ids:
            if distance[s][k]==inf:continue
            for t in ids:distance[s][t]=min(distance[s][t],distance[s][k]+distance[k][t])
    counts={}
    for s in ids:
        own=dict.fromkeys(ids,0);own[s]=1
        for v in sorted(ids,key=lambda n:distance[s][n]):
            if distance[s][v]==inf:continue
            for w in outgoing[v]:
                if distance[s][w]==distance[s][v]+1:own[w]+=own[v]
        counts[s]=own
    expected={};checks=0;max_error=0.
    for v in ids:
        degree_in=sum(v in outgoing[s] for s in ids);degree_out=len(outgoing[v])
        B=math.fsum(counts[s][v]*counts[v][t]/counts[s][t] for s in ids for t in ids
                    if v not in (s,t) and s!=t and counts[s][t] and distance[s][v]+distance[v][t]==distance[s][t])
        values=dict(in_degree=degree_in,out_degree=degree_out,in_degree_normalized=degree_in/(N-1) if N>1 else 0.,
                    out_degree_normalized=degree_out/(N-1) if N>1 else 0.,betweenness=B,
                    betweenness_normalized=B/((N-1)*(N-2)) if N>2 else 0.)
        for direction,ds in [('out',[distance[v][u] for u in ids if u!=v and distance[v][u]!=inf]),
                             ('in',[distance[u][v] for u in ids if u!=v and distance[u][v]!=inf])]:
            R=len(ds);D=sum(ds);H=sum(1/d for d in ds)
            values.update({f'reachable_{direction}':R,f'distance_sum_{direction}':D,
                           f'reachable_fraction_{direction}':R/(N-1) if N>1 else 0.,
                           f'closeness_reachable_{direction}':R/D if R else 0.,
                           f'closeness_{direction}':(R/(N-1))*(R/D) if R else 0.,
                           f'harmonic_raw_{direction}':H,f'harmonic_{direction}':H/(N-1) if N>1 else 0.})
        expected[v]=values
    rows=report['nodes']
    if len(rows)!=N or {r['id'] for r in rows}!=set(ids):raise ModelError('结构节点结果缺失或重复')
    def close(a,b):
        nonlocal checks,max_error
        if type(b) not in (int,float) or not math.isfinite(b):raise ModelError('结构结果不是有限数值')
        error=abs(a-b);checks+=1;max_error=max(max_error,error)
        if error>1e-9*max(1,abs(a)):raise ModelError('结构独立核验数值不一致')
    for row in rows:
        node=next(n for n in graph['nodes'] if n['id']==row['id'])
        if row['label']!=node['label'] or row['mapping']!=node.get('mapping'):raise ModelError('结构结果来源映射不一致')
        for m,value in expected[row['id']].items():close(value,row[m])
    if set(report['rankings'])!=set(METRICS):raise ModelError('结构指标排名缺失')
    tolerance=report['tie_tolerance']
    for m in METRICS:
        ordered=sorted(ids,key=lambda n:(-expected[n][m],n));anchor=None;ranks={};position=0
        for i,n in enumerate(ordered):
            if anchor is None or (expected[n][m]!=anchor if m in ('in_degree','out_degree') else abs(expected[n][m]-anchor)>tolerance):position=i+1;anchor=expected[n][m]
            ranks[n]=position
        actual=report['rankings'][m]
        if [r['id'] for r in actual]!=sorted(ids,key=lambda n:(ranks[n],n)):raise ModelError('结构排名顺序不一致')
        for row in actual:
            close(expected[row['id']][m],row['value']);close(expected[row['id']][m],row[m])
            if row['rank']!=ranks[row['id']] or row['tie_size']!=sum(r==ranks[row['id']] for r in ranks.values()):raise ModelError('结构并列排名不一致')
    components=[];remaining=set(ids)
    while remaining:
        found={min(remaining)}
        while True:
            expanded=found|{w for v in found for w in undirected[v]}
            if expanded==found:break
            found=expanded
        components.append(sorted(found));remaining-=found
    summary=dict(nodes=N,edges=len(graph['edges']),weak_components=components,isolates=[v for v in ids if not undirected[v]])
    if report['graph_summary']!=summary:raise ModelError('结构分量或规模不一致')
    for row in rows:
        if row['component']!=next(i+1 for i,c in enumerate(components) if row['id'] in c):raise ModelError('结构节点分量不一致')
    return dict(status='passed',method='independent_Floyd_distances_and_shortest_path_factorization',
                node_checks=N,value_checks=checks,max_error=max_error,result_sha256=report['result_sha256'])

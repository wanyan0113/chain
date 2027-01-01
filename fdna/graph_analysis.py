"""Directed, unweighted capability DAG centrality. No FDNA parameter is a length."""
from collections import deque
from copy import deepcopy
import math

from .model import ModelError
from .structure import digest

VERSION = 'capability-topology-1.0'
EQUIPMENT_VERSION='formation-equipment-topology-1.0'
METRICS = {
    'in_degree': '入度', 'out_degree': '出度',
    'in_degree_normalized': '归一化入度', 'out_degree_normalized': '归一化出度',
    'betweenness': '节点介数原始值', 'betweenness_normalized': '归一化节点介数',
    'closeness_out': '下游接近中心性（可达比例修正）',
    'closeness_in': '上游接近中心性（可达比例修正）',
    'harmonic_out': '下游调和中心性', 'harmonic_in': '上游调和中心性',
}
POLICY = dict(directed=True, weighted=False, edge_length=1,
              direction='u->v means v depends on u', endpoints_in_betweenness=False,
              degree_denominator='N-1', betweenness_denominator='(N-1)*(N-2), directed ordered pairs',
              closeness='reachable/(N-1) * reachable/distance_sum; zero if unreachable',
              harmonic='sum(1/d)/(N-1); unreachable contributes zero',
              normalization_scope='all declared nodes, not per component',
              rankings='descending competition ranks; ID only breaks display order',
              excluded_as_weights=['alpha','beta','delta','task weights','member performance','chain scores'])


def require(ok, message):
    if not ok: raise ModelError(message)


def topology(raw, *, max_nodes=200, max_edges=2000, equipment=False):
    version=EQUIPMENT_VERSION if equipment else VERSION
    require(isinstance(raw,dict), '拓扑须为对象')
    require(set(raw)<= {'format_version','id','nodes','edges','directed','weighted','edge_length','source'}, '无权拓扑包含未知字段或边权请求')
    require(raw.get('format_version')==version, '未知拓扑格式')
    require(raw.get('directed',True) is True and raw.get('weighted',False) is False, '仅支持有向无权图')
    require(type(raw.get('edge_length',1)) is int and raw.get('edge_length',1)==1, '无权边长度必须为1')
    require(isinstance(raw.get('id'),str) and raw['id'].strip(), '拓扑须声明id')
    require(isinstance(raw.get('nodes'),list) and 0<len(raw['nodes'])<=max_nodes, f'拓扑节点须为1至{max_nodes}个')
    nodes=[]
    for item in raw['nodes']:
        n={'id':item} if isinstance(item,str) else deepcopy(item)
        require(isinstance(n,dict) and set(n)<= {'id','label','mapping'}, '节点仅支持id、label与可选mapping')
        require(isinstance(n.get('id'),str) and n['id'].strip(), '节点id须为非空文本')
        n.setdefault('label',n['id'])
        require(isinstance(n['label'],str) and n['label'].strip(), '节点标签须为非空文本')
        require('mapping' not in n or isinstance(n['mapping'],dict), '节点映射须为对象')
        nodes.append(n)
    ids=[n['id'] for n in nodes]
    require(len(set(ids))==len(ids), '拓扑节点重复')
    require(isinstance(raw.get('edges'),list) and len(raw['edges'])<=max_edges, f'拓扑最多{max_edges}条边')
    edges=[];seen=set();adj={n:[] for n in ids};indegree=dict.fromkeys(ids,0)
    for e in raw['edges']:
        require(isinstance(e,dict) and set(e)=={'feeder','receiver'}, '无权边仅接受feeder和receiver，不接受weight等边权')
        a,b=e['feeder'],e['receiver']
        require(isinstance(a,str) and isinstance(b,str) and a in adj and b in adj, '依赖边引用未知端点')
        require(a!=b, '不接受自环')
        require((a,b) not in seen, '不接受重复边')
        seen.add((a,b));adj[a].append(b);indegree[b]+=1;edges.append(dict(feeder=a,receiver=b))
    queue=deque(sorted(n for n in ids if not indegree[n]));order=[]
    while queue:
        n=queue.popleft();order.append(n)
        for v in sorted(adj[n]):
            indegree[v]-=1
            if not indegree[v]:queue.append(v)
    require(equipment or len(order)==len(ids), '首版仅支持DAG，不接受有向环')
    result=dict(format_version=version,id=raw['id'],directed=True,weighted=False,edge_length=1,
                nodes=sorted(nodes,key=lambda n:n['id']),edges=sorted(edges,key=lambda e:(e['feeder'],e['receiver'])))
    if 'source' in raw:
        require(isinstance(raw['source'],dict), '来源元数据须为对象')
        result['source']=deepcopy(raw['source'])
    digest(result)  # Reject non-finite or non-JSON metadata too.
    return result


def topology_sha(graph):
    return digest(dict(nodes=sorted(n['id'] for n in graph['nodes']),
                       edges=sorted([e['feeder'],e['receiver']] for e in graph['edges']),directed=True,weighted=False,edge_length=1))


def from_model(model, mapping=None):
    """Explicit projection, independent of unknown FDNA parameters/scenarios."""
    require(isinstance(model,dict) and isinstance(model.get('nodes'),list) and isinstance(model.get('edges'),list), '模型缺少拓扑')
    require(model.get('weighted',False) is False and model.get('directed',True) is True, '仅支持有向无权模型投影')
    require(mapping is None or isinstance(mapping,dict), '映射须为对象')
    side=(mapping or {}).get('sidecar',mapping or {})
    if side.get('policies',{}).get('node_identity') in ('scenario_member_capability','scenario_physical_capability'):
        from .capability_state_bridge import validate_sidecar
        validate_sidecar(model,side)
    instances=(mapping or {}).get('sidecar',mapping or {}).get('capability_instances',{})
    ids={n['id'] for n in model['nodes']}
    require(not instances or set(instances)==ids, '来源映射与拓扑节点不一致')
    graph=dict(format_version=VERSION,id=model.get('id','projected_model'),
               nodes=[dict(id=n['id'],label=n.get('label',n['id']),**({'mapping':deepcopy(instances[n['id']])} if instances else {})) for n in model['nodes']],
               edges=[dict(feeder=e['feeder'],receiver=e['receiver']) for e in model['edges']],
               source=dict(adapter='explicit_fdna_topology_projection',model_sha256=digest(model),
                           mapping_sha256=digest(mapping) if mapping else None,
                           excluded_edge_fields=sorted({k for e in model['edges'] for k in e}-{'feeder','receiver'}),
                           excluded_model_fields=sorted(set(model)-{'id','nodes','edges'})))
    require(not any(k in e for e in model['edges'] for k in ('weight','length','distance')), '首版不接受模型中的显式结构边权')
    return topology(graph)


def rank_values(rows, metric, tolerance):
    rows=sorted(rows,key=lambda r:(-r[metric],r['id']));anchor=None;position=0
    exact=metric in ('in_degree','out_degree')
    for i,row in enumerate(rows):
        if anchor is None or (row[metric]!=anchor if exact else abs(row[metric]-anchor)>tolerance):position=i+1;anchor=row[metric]
        row['rank']=position
    for row in rows:row['tie_size']=sum(r['rank']==row['rank'] for r in rows)
    return sorted(rows,key=lambda r:(r['rank'],r['id']))


def analyze(raw, tolerance=1e-10, *, cache=None, equipment=False):
    require(type(tolerance) in (int,float) and math.isfinite(tolerance) and tolerance>0, '排名容差须为正有限值')
    graph=topology(raw,equipment=equipment);ids=[n['id'] for n in graph['nodes']];N=len(ids)
    key=(topology_sha(graph),tolerance,equipment)
    if cache is not None and key in cache:
        result=deepcopy(cache[key]);result['topology']=graph;result['input_sha256']=digest(raw)
        metadata={n['id']:n for n in graph['nodes']}
        for node in result['nodes']:node.update(label=metadata[node['id']]['label'],mapping=metadata[node['id']].get('mapping'))
        result['result_sha256']=digest({k:v for k,v in result.items() if k!='result_sha256'})
        return result
    adjacency={n:[] for n in ids};incoming={n:[] for n in ids}
    for e in graph['edges']:adjacency[e['feeder']].append(e['receiver']);incoming[e['receiver']].append(e['feeder'])
    distances={};scores=dict.fromkeys(ids,0.)
    for s in ids:
        dist={s:0};count=dict.fromkeys(ids,0);count[s]=1;pred={n:[] for n in ids};queue=[s]
        for v in queue:
            for w in adjacency[v]:
                if w not in dist:dist[w]=dist[v]+1;queue.append(w)
                if dist[w]==dist[v]+1:count[w]+=count[v];pred[w].append(v)
        dependency=dict.fromkeys(ids,0.)
        for w in reversed(queue):
            for v in pred[w]:dependency[v]+=count[v]/count[w]*(1+dependency[w])
            if w!=s:scores[w]+=dependency[w]
        distances[s]=dist
    components=[];remaining=set(ids)
    while remaining:
        start=min(remaining);todo=[start];component={start};remaining.remove(start)
        for v in todo:
            for w in adjacency[v]+incoming[v]:
                if w in remaining:remaining.remove(w);component.add(w);todo.append(w)
        components.append(sorted(component))
    rows=[]
    for node in graph['nodes']:
        v=node['id'];row=dict(id=v,label=node['label'],mapping=node.get('mapping'),
                             in_degree=len(incoming[v]),out_degree=len(adjacency[v]),
                             in_degree_normalized=len(incoming[v])/(N-1) if N>1 else 0.,
                             out_degree_normalized=len(adjacency[v])/(N-1) if N>1 else 0.,
                             betweenness=scores[v],betweenness_normalized=scores[v]/((N-1)*(N-2)) if N>2 else 0.,
                             component=next(i+1 for i,c in enumerate(components) if v in c))
        for direction,values in [('out',[d for u,d in distances[v].items() if u!=v]),
                                 ('in',[distances[u][v] for u in ids if u!=v and v in distances[u]])]:
            R=len(values);D=sum(values);H=math.fsum(1/d for d in values)
            row.update({f'reachable_{direction}':R,f'distance_sum_{direction}':D,
                        f'reachable_fraction_{direction}':R/(N-1) if N>1 else 0.,
                        f'closeness_reachable_{direction}':R/D if R else 0.,
                        f'closeness_{direction}':R*R/((N-1)*D) if R else 0.,
                        f'harmonic_raw_{direction}':H,f'harmonic_{direction}':H/(N-1) if N>1 else 0.})
        rows.append(row)
    result=dict(format_version='formation-equipment-analysis-1.0' if equipment else 'capability-graph-analysis-1.0',status='complete',topology=graph,topology_sha256=topology_sha(graph),
                input_sha256=digest(raw),policy=deepcopy(POLICY),tie_tolerance=tolerance,metric_labels=deepcopy(METRICS),
                graph_summary=dict(nodes=N,edges=len(graph['edges']),weak_components=components,
                                   isolates=[n for n in ids if not adjacency[n] and not incoming[n]]),
                nodes=rows,rankings={m:rank_values([dict(id=r['id'],value=r[m],**{m:r[m]}) for r in rows],m,tolerance) for m in METRICS})
    result['result_sha256']=digest(result)
    if cache is not None:cache[key]=deepcopy(result)
    return result


def compare(structure, fdna_job, config):
    """One topology; each FDNA model, fraction and population stays separate."""
    require(structure['topology_sha256']==topology_sha(from_model(fdna_job['model_snapshot']['model'])), '结构与FDNA拓扑不一致，禁止按交集拼接')
    data=fdna_job.get('nodes_analysis',{});comparisons=[]
    for population,baseline_key in [('rankings','common_baselines'),('covered_rankings','covered_baselines'),('node_edge_common_rankings','node_edge_common_baselines')]:
        for fraction in config['retained_fractions']:
            functional={r['id']:r for r in data.get(population,[]) if r['fraction']==fraction}
            require(not functional or set(functional)=={n['id'] for n in structure['nodes']}, 'FDNA排名节点未完整覆盖结构图')
            rows=[]
            for node in structure['nodes']:
                own=functional.get(node['id'])
                rows.append(dict(id=node['id'],label=node['label'],mapping=node['mapping'],
                                 structural_values={m:node[m] for m in METRICS},
                                 structural_ranks={m:next(r['rank'] for r in structure['rankings'][m] if r['id']==node['id']) for m in METRICS},
                                 fdna_rank=own['rank'] if own else None,mean_loss=own['mean_loss'] if own else None,
                                 worst_loss=own['worst_loss'] if own else None,
                                 functional_status='available' if own else 'unavailable_no_common_valid_baselines'))
            comparisons.append(dict(population=population,fraction=fraction,baselines=data.get(baseline_key,[]),rows=rows))
    return dict(status='available' if data else 'unavailable',fdna_job=fdna_job['id'],
                model_name=fdna_job['model_snapshot'].get('model_name'),fit_group=fdna_job['model_snapshot'].get('fit_group'),
                topology_sha256=structure['topology_sha256'],structure_input_sha256=structure['input_sha256'],
                fdna_source_sha256=digest(fdna_job['model_snapshot']),weights=deepcopy(fdna_job['weights']),
                weight_basis=config['weight_basis'],baseline_policy=config['baseline_policy'],
                data_kind=fdna_job['model_snapshot'].get('data_kind'),domain=data.get('domain'),comparisons=comparisons,
                interpretation='Separate structural positions and scenario-dependent functional loss; no composite score or algorithm correctness claim')

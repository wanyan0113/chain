"""Explicit structural baselines on a physical-member/target projection.

These are structural comparison measures, not new executable routes.
Reference [11] loop betweenness and activity-loop importance use the same
explicit physical-member/target projection as the other structural baselines.
"""
from collections import defaultdict, deque
from .contracts import require


METHODS=('member_degree','member_strength','directed_betweenness','loop_betweenness','activity_loop_importance')


def activity_loop_metrics(vertices,cycles,complete):
    """Reference [11], equations (1)-(4),(6)-(7), explicit no-cycle rules.

    d[i,j] is the minimum forward arc length among simple cycles containing
    both vertices. It is NOT an arbitrary global shortest path. Equation (4)
    fixes the row/column orientation; the printed n in (6) is inconsistent.
    """
    counts=dict.fromkeys(vertices,0);lengths=dict.fromkeys(vertices,0)
    distance={v:{v:1} for v in vertices}
    for cycle in cycles:
        size=len(cycle)
        for i,a in enumerate(cycle):
            counts[a]+=1;lengths[a]+=size
            for j,b in enumerate(cycle):
                if a!=b:
                    d=(j-i)%size
                    distance[a][b]=min(distance[a].get(b,d),d)
    lb={v:counts[v]/len(cycles) if cycles else 0. for v in vertices}
    longest=max(map(len,cycles),default=0)
    impact={v:lengths[v]/counts[v]/longest if counts[v] else None for v in vertices}
    relative={v:sum(lb[w]/d for w,d in distance[v].items()) for v in vertices}
    importance={v:relative[v]/impact[v] if impact[v] is not None else 0. for v in vertices}
    low=min(importance.values(),default=0);high=max(importance.values(),default=0)
    normalized={v:(importance[v]-low)/(high-low) if high>low else 0. for v in vertices}
    return dict(loop_count=len(cycles),longest_loop_edges=longest,loop_counts=counts,
        loop_betweenness=lb,cycle_distance=distance,
        dependency_matrix={a:{b:1/d for b,d in row.items()} for a,row in distance.items()},
        dependency_matrix_storage='sparse rows; omitted entries are zero; row i column j = 1/d_ij',
        relative_importance=relative,
        impact_factor=impact,importance=importance,normalized_importance=normalized,
        status='complete' if complete else 'provisional_partial_cycles',
        convention='self distance 1; absent co-cycle means infinite distance/zero dependency; no-cycle impact undefined (null), importance 0; tied min-max range maps to 0 without implying discrimination',
        normalization_scope='all projected vertices including target nodes',
        source=dict(reference='11',authors='Li Qingwei, Liu Junxian, Chen Tao',year=2019,
            doi='10.3969/j.issn.1002-0640.2019.08.003',equations=[1,2,3,4,6,7],
            orientation='equation (4) D times lb uses d_ij; equation (6) prints d_nj, treated as an index typo',
            table1_discrepancy='Fig.3 has longest elementary cycle 9 edges as stated in text; table impact values imply divisor 10. Use equation (3) edge count 9; resulting raw importance differs by factor 9/10, final min-max values agree with table rounding',
            projection_extension='paper activities adapted to whole physical members and target closure; not original article case reproduction'))


def project(graph,resolved):
    nodes={n['id']:n for n in graph['nodes']}
    roles={r:m['id'] for m in graph['members'] for r in m['role_ids']}
    probabilities={r['edge_id']:r['value'] for r in resolved}
    def owner(identifier):
        n=nodes[identifier]
        return n.get('physical_id') or 'target:'+n['task_id']
    links=defaultdict(dict);members=set()
    for edge in graph['edges']:
        route=[owner(edge['from'])]+[roles[r] for r in edge.get('relay_roles',[])]+[owner(edge['to'])]
        members.update(edge['required_members'])
        for a,b in zip(route,route[1:]):
            if a!=b:links[a,b][edge['draw_group']]=probabilities[edge['id']]
    vertices=members|{owner(n) for n in nodes}
    return dict(nodes=sorted(vertices),members=sorted(members),edges=[dict(
        source=a,target=b,strength=sum(groups.values()),draw_groups=sorted(groups))
        for (a,b),groups in sorted(links.items())])


def calculate(graph,resolved,*,max_states=100000,max_cycles=10000):
    projection=project(graph,resolved);vertices=projection['nodes'];members=projection['members']
    adjacency={v:set() for v in vertices};incoming={v:set() for v in vertices};strength={m:0. for m in members}
    for e in projection['edges']:
        a,b=e['source'],e['target'];adjacency[a].add(b);incoming[b].add(a)
        for v in (a,b):
            if v in strength:strength[v]+=e['strength']
    # Directed Brandes, unnormalized ordered pairs, endpoints excluded.
    bc=dict.fromkeys(vertices,0.)
    for source in vertices:
        stack=[];pred={v:[] for v in vertices};sigma=dict.fromkeys(vertices,0.);sigma[source]=1.
        dist={source:0};queue=deque([source])
        while queue:
            v=queue.popleft();stack.append(v)
            for w in sorted(adjacency[v]):
                if w not in dist:dist[w]=dist[v]+1;queue.append(w)
                if dist[w]==dist[v]+1:sigma[w]+=sigma[v];pred[w].append(v)
        delta=dict.fromkeys(vertices,0.)
        while stack:
            w=stack.pop()
            for v in pred[w]:delta[v]+=sigma[v]/sigma[w]*(1+delta[w])
            if w!=source:bc[w]+=delta[w]
    cycles=[];states=0;complete=True
    # Minimum vertex canonicalization removes rotational duplicates, while
    # opposite directed cycles remain distinct. Iterative DFS avoids recursion.
    for start in vertices:
        pending=[(start,(start,))]
        while pending:
            if states>=max_states:complete=False;break
            v,path=pending.pop();states+=1
            for w in sorted(adjacency[v],reverse=True):
                if w==start and len(path)>1:
                    if len(cycles)>=max_cycles:complete=False;break
                    cycles.append(list(path))
                elif w>start and w not in path:pending.append((w,path+(w,)))
            if not complete:break
        if not complete:break
    values=dict(member_degree={m:len(adjacency[m])+len(incoming[m]) for m in members},
                member_strength=strength,directed_betweenness={m:bc[m] for m in members},
                simple_cycle_share={m:sum(m in c for c in cycles)/len(cycles) if cycles else 0. for m in members})
    activity=activity_loop_metrics(vertices,cycles,complete)
    values['loop_betweenness']={m:activity['loop_betweenness'][m] for m in members}
    values['activity_loop_importance']={m:activity['importance'][m] for m in members}
    return dict(format_version='member-structural-comparison-1.1',projection=projection,values=values,activity_loop=activity,
        cycles=cycles,cycle_search=dict(complete=complete,states=states,max_states=max_states,max_cycles=max_cycles),
        definitions=dict(projection='merge whole physical members and reunite each task target source/sink; expand declared relays; drop member self-loops; structural paths are not executable routes',
            member_degree='directed in-degree plus out-degree on distinct projected ordered pairs',
            member_strength='sum incident relation probabilities; deduplicate same draw group per directed pair; relay hops each inherit the relation value; not a combined success probability',
            directed_betweenness='unnormalized directed hop-shortest-path betweenness; ordered endpoint pairs include targets; endpoints excluded; no inverse-probability distances',
            simple_cycle_share='fraction of enumerated directed elementary cycles containing member; rotations counted once, reversed direction distinct; zero if no cycles',
            loop_betweenness='reference [11] equation (1): number of elementary directed cycles containing member divided by all cycles; legacy simple_cycle_share is the same formula',
            activity_loop_importance='reference [11] equations (2)-(4),(6): sum_j lb_j/d_ij divided by mean incident cycle length / longest cycle length',
            paper_alignment='reference [11] supplied and confirmed by user; formulas aligned, physical-member/target projection and no-cycle conventions are declared extensions',
            incomplete_cycles='partial cycle shares and rankings are provisional, not lower bounds; no superiority claim'))


def verify(comparison):
    """Bounded independent path/cycle permutation oracle for small projections."""
    from itertools import permutations
    from math import isclose
    p=comparison['projection'];vertices=p['nodes'];edges={(e['source'],e['target']) for e in p['edges']}
    require(len(vertices)<=30,'independent full path oracle limited to 30 vertices')
    bc=dict.fromkeys(p['members'],0.);reference_cycles=set()
    reach={}
    for a in vertices:
        distances={a:0};queue=[a]
        for v in queue:
            for x,y in edges:
                if x==v and y not in distances:distances[y]=distances[v]+1;queue.append(y)
        reach[a]=distances
    checked=0
    for a in vertices:
        for b in vertices:
            if a==b or b not in reach[a]:continue
            middle=[v for v in vertices if v not in (a,b)];paths=[]
            # Only vertices at successive shortest-path layers can contribute.
            layers=[[v for v in middle if reach[a].get(v)==i and reach[v].get(b)==reach[a][b]-i]
                    for i in range(1,reach[a][b])]
            from itertools import product
            for row in product(*layers):
                checked+=1;require(checked<=1000000,'independent path oracle budget exceeded')
                path=(a,)+row+(b,)
                if all(pair in edges for pair in zip(path,path[1:])):paths.append(path)
            for m in bc:
                if paths:bc[m]+=sum(m in path[1:-1] for path in paths)/len(paths)
    remaining=set(vertices);cycle_reference_complete=True
    while remaining:
        a=min(remaining);component=sorted(v for v in vertices if v in reach[a] and a in reach[v]);remaining.difference_update(component)
        if len(component)>9:cycle_reference_complete=False;continue
        for length in range(2,len(component)+1):
            for cycle in permutations(component,length):
                if cycle[0]!=min(cycle):continue
                if all((cycle[i],cycle[(i+1)%length]) in edges for i in range(length)):reference_cycles.add(cycle)
    saved_cycles={tuple(c) for c in comparison['cycles']}
    require(len(saved_cycles)==len(comparison['cycles']),'duplicate cycle')
    for cycle in saved_cycles:
        require(len(cycle)>1 and len(cycle)==len(set(cycle)) and cycle[0]==min(cycle), 'invalid elementary cycle')
        require(all((cycle[i],cycle[(i+1)%len(cycle)]) in edges for i in range(len(cycle))), 'invalid cycle edge')
    if cycle_reference_complete:
        require(saved_cycles<=reference_cycles,'unknown enumerated cycle')
    for m in p['members']:
        degree=sum(m in pair for pair in edges)
        strength=sum(e['strength'] for e in p['edges'] if m in (e['source'],e['target']))
        for key,value in [('member_degree',degree),('member_strength',strength),('directed_betweenness',bc[m])]:
            require(isclose(comparison['values'][key][m],value,abs_tol=1e-10),'independent centrality differs: '+key)
        if comparison['cycle_search']['complete'] and cycle_reference_complete:
            require(saved_cycles==reference_cycles,'cycle set differs')
        value=sum(m in c for c in saved_cycles)/len(saved_cycles) if saved_cycles else 0.
        require(isclose(comparison['values']['simple_cycle_share'][m],value,abs_tol=1e-10),'cycle share differs')
    if 'activity_loop' in comparison:
        # Independent pairwise scans, not activity_loop_metrics or its caches.
        detail=comparison['activity_loop'];all_lb={v:sum(v in c for c in saved_cycles)/len(saved_cycles) if saved_cycles else 0. for v in vertices}
        longest=max((len(c) for c in saved_cycles),default=0);imc={}
        require(detail['loop_count']==len(saved_cycles) and detail['longest_loop_edges']==longest,'loop size changed')
        require(detail['status']==('complete' if comparison['cycle_search']['complete'] else 'provisional_partial_cycles'),'loop status changed')
        for a in vertices:
            owned=[c for c in saved_cycles if a in c];relative=0.;expected_distance={a:1}
            for b in vertices:
                distances=[(c.index(b)-c.index(a))%len(c) for c in owned if b in c and b!=a]
                if b==a:relative+=all_lb[b]
                elif distances:expected_distance[b]=min(distances);relative+=all_lb[b]/min(distances)
            impact=sum(map(len,owned))/len(owned)/longest if owned else None
            imc[a]=relative/impact if impact is not None else 0.
            require(detail['cycle_distance'][a]==expected_distance,'co-cycle distance changed')
            require(detail['dependency_matrix'][a]=={b:1/d for b,d in expected_distance.items()},'cycle dependency matrix changed')
            require(detail['loop_counts'][a]==len(owned),'loop membership count changed')
            for key,value in [('loop_betweenness',all_lb[a]),('relative_importance',relative),('impact_factor',impact),('importance',imc[a])]:
                actual=detail[key][a]
                require(actual is None if value is None else actual is not None and isclose(actual,value,abs_tol=1e-10),'reference [11] arithmetic differs: '+key)
        low=min(imc.values(),default=0);high=max(imc.values(),default=0)
        for a in vertices:
            expected=(imc[a]-low)/(high-low) if high>low else 0.
            require(isclose(detail['normalized_importance'][a],expected,abs_tol=1e-10),'IMC normalization changed')
        for m in p['members']:
            require(isclose(comparison['values']['loop_betweenness'][m],all_lb[m],abs_tol=1e-10),'LB member mapping changed')
            require(isclose(comparison['values']['activity_loop_importance'][m],imc[m],abs_tol=1e-10),'IMC member mapping changed')
    return dict(status='passed',scope='independent shortest-layer path products and SCC cycle permutations',
                cycle_reference_complete=cycle_reference_complete,
                cycle_search_exhaustion_verified=cycle_reference_complete and comparison['cycle_search']['complete'])

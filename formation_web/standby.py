"""Joint outage preview in a copy of the accepted joint network."""
import json
from math import fsum
from time import monotonic
from threading import BoundedSemaphore

search_slot=BoundedSemaphore(1)
from design.engine import network_conflicts
from task_flow.capacity_execution import enabled, reference_attachment
from task_flow.capacity_ledger import evaluate, derive_demands
from task_flow.capacity_reference import reconstruct, reference_evaluate



def preview(joint, pool_for, failures, limit, emergency=False, *, budget=15000, seconds=35):
    """Search scored chains with all requested failures active in the same schedule."""
    scene=json.loads((joint/'resource_scene.json').read_bytes())
    chosen=json.loads((joint/'selected_chains.json').read_bytes())['chains'].values()
    primary={c['task']:c for c in chosen}
    physical={a['id']:a['attributes']['physical_id'] for a in scene['artifacts']}
    if not enabled(scene):
        raise ValueError('当前实验未启用多角色容量规则')
    if not limit and not emergency:
        raise ValueError('本轮未配置静态备用，可明确选择临时重选')
    if not isinstance(failures,list) or not 1<=len(failures)<=100:
        raise ValueError('请指定 1 到 100 个受阻对象')

    def layout(c):
        members=[physical[s['members'][0]] for s in c['plan']['steps']]
        routes=[tuple(physical[m] for m in link['route']['via']) for link in c['execution']['messages']]
        return members,routes

    original={t:layout(c) for t,c in primary.items()}
    occupied={u for members,routes in original.values() for u in members+sum(map(list,routes),[])}
    blocked=set()
    failed_parts=set()
    roles=('insight','coordination','manifestation')
    used_parts={(u,roles[i]) for a,b in original.values() for i,u in enumerate(a)}
    used_parts.update((u,'relay') for a,b in original.values() for route in b for u in route)
    for item in failures:
        if not isinstance(item,dict):raise ValueError('缺少受阻对象')
        if item.get('type')=='equipment' and item.get('uid') in occupied:
            blocked.add(item['uid'])
        elif item.get('type')=='member' and item.get('task') in primary and type(item.get('index')) is int and item['index'] in range(3):
            i=item['index']
            failed_parts.add((original[item['task']][0][i],roles[i]))
        elif item.get('type')=='part' and (item.get('uid'),item.get('role')) in used_parts:
            failed_parts.add((item['uid'],item['role']))
        else:
            raise ValueError('受阻对象与已发布网络不符')
    relay_failures=blocked|{u for u,role in failed_parts if role=='relay'}
    affected={}
    for t,(members,routes) in original.items():
        indices={i for i,u in enumerate(members) if u in blocked or (u,roles[i]) in failed_parts}
        if indices or any(relay_failures.intersection(path) for path in routes):
            affected[t]=indices
    unchanged=[c for t,c in primary.items() if t not in affected]
    policy=scene['policies']['multi_role_capacity']
    resources=policy['resources']
    pools={}
    counts={}
    deadline=monotonic()+seconds
    checks=0

    def check(variant):
        nonlocal checks
        if checks>=budget or monotonic()>deadline:raise TimeoutError
        checks+=1
        if network_conflicts(variant,scene):return False
        works=[work for c in variant for work in c['execution']['capacity_ledger']['works']]
        demands=derive_demands(resources,works,policy['rules'])
        return evaluate(resources,works,demands)['feasible']

    # The network objective is the mean per-task score. Unaffected scores are constant.
    # The highest score still available for each remaining task gives an upper bound.
    def solve(names):
        best=None
        maximum=None
        def visit(i,partial,values):
            nonlocal best,maximum
            if i==len(names):
                total=fsum(values)
                if maximum is None or total>maximum:
                    best=partial
                    maximum=total
                return
            rest=[pools[t][0]['score'] for t in names[i+1:]]
            for candidate in pools[names[i]]:
                scores=values+[candidate['score']]
                if maximum is not None and fsum(scores+rest)<=maximum:break
                trial=partial+[candidate]
                if check(trial):visit(i+1,trial,scores)
        if all(pools.values()):visit(0,unchanged,[])
        return best

    def describe(chain):
        name=chain['task']
        expected=reference_attachment(name,chain['plan']['steps'],chain['execution'],scene)
        if expected!=chain['execution']['capacity_ledger']:raise ValueError('候选容量不一致')
        units,links=layout(chain)
        return dict(candidate=chain['id'],members=units,relays=links,metrics=chain['metrics'],
                    schedule=chain['execution']['schedule'],score=chain['score'])

    def verify(variant):
        works=[item for c in variant for item in c['execution']['capacity_ledger']['works']]
        audit=reference_evaluate(resources,works,reconstruct(resources,works,policy['rules']))
        if not audit['feasible'] or len(variant)!=len(primary):
            raise ValueError('联合替换未通过独立容量检查')

    try:
        for name,indices in affected.items():
            if monotonic()>deadline:raise TimeoutError
            members,routes=original[name]
            seen=[set() for _ in members]
            candidates=[]
            records=json.loads((pool_for(name)/'candidates.json').read_bytes())
            for c in sorted(records,key=lambda v:(-v['score'],v['id'])):
                if c['task']!=name or c['resource_feasibility']!='passed':continue
                units,links=layout(c)
                if len(units)!=len(members) or len(links)!=len(routes):continue
                if any((a!=b)!=(i in indices) for i,(a,b) in enumerate(zip(members,units))):continue
                if limit and any(units[i] not in seen[i] and len(seen[i])>=limit for i in indices):continue
                for i in indices:seen[i].add(units[i])
                if blocked.intersection(units) or any(relay_failures.intersection(path) for path in links):continue
                if any((u,roles[i]) in failed_parts for i,u in enumerate(units)):continue
                candidates.append(c)
            candidates.sort(key=lambda c:(-c['score'],sum(a!=b for a,b in zip(routes,layout(c)[1])),c['id']))
            pools[name]=candidates
            counts[name]=len(candidates)
        solution=solve(sorted(pools,key=lambda t:len(pools[t])))
    except TimeoutError:
        return dict(status='bounded',counts=counts,checked=checks,changes={})
    if not solution:
        return dict(status='unavailable',counts=counts,checked=checks,changes={})
    verify(solution)
    changes={c['task']:describe(c) for c in solution if c['task'] in affected}
    ranked={name:[selected] for name,selected in changes.items()}
    incomplete=[]
    # A row can be applied by itself while all other chains keep their accepted places.
    for name,entries in ranked.items():
        fixed=[c for c in solution if c['task']!=name]
        seen={(tuple(entries[0]['members']),tuple(entries[0]['relays']))}
        try:
            for alt in pools[name]:
                if len(entries)>=3:break
                members,routes=layout(alt)
                key=(tuple(members),tuple(routes))
                if key in seen:continue
                if not check(fixed+[alt]):continue
                verify(fixed+[alt])
                entries.append(describe(alt))
                seen.add(key)
        except TimeoutError:
            incomplete.append(name)
    return dict(status='feasible',counts=counts,checked=checks,changes=changes,ranked=ranked,
                incomplete=incomplete,mean_score=fsum(c['score'] for c in solution)/len(solution))


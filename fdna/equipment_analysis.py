"""Joint equipment clamps and joint structural deletion; never sums node losses."""
from copy import deepcopy
from itertools import product
import math
import statistics

from task_flow.physical_identity import validate, expand
from .model import ModelError
from .structure import digest
from .task_conditioned import evaluate_job


def groups(job):
    side=job.get('mapping',{}).get('sidecar',{})
    identity=validate(side.get('physical_identity'))
    instances=side['capability_instances'];result=[]
    for p,item in identity['equipment'].items():
        nodes=sorted(n for n,s in instances.items() if s['physical_id']==p)
        if not nodes:continue
        aliases=sorted({a for n in nodes for a in instances[n]['source_aliases']})
        result.append(dict(id=p,nodes=nodes,role_ids=item['role_ids'],selected_role_ids=aliases,
                           out_of_scope_roles=sorted(set(item['role_ids'])-set(aliases)),declared=item['declared']))
    return identity,result


def values(core):
    return {n['id']:n['value'] for n in core['nodes']}


def contexts(core):
    return {c['context']['id']:values(c['core']) for c in core.get('task_cores',[])}


def invalid(core):
    rows=[dict(node=n['id'],value=n['value']) for n in core['nodes']]
    rows.extend(dict(node=n,context=c,value=v) for c,vs in contexts(core).items() for n,v in vs.items())
    return [r for r in rows if r['value'] is None or not math.isfinite(r['value']) or not 0<=r['value']<=100]


def state_space(route):
    probabilities={(r['feeder'],r['receiver']):r['probability'] for r in route['edge_probabilities']}
    variable=[e for e,p in probabilities.items() if 0<p<1]
    for bits in product((False,True),repeat=len(variable)):
        alive={e for e,p in probabilities.items() if p==1}
        alive.update(e for e,b in zip(variable,bits) if b)
        mass=math.prod(probabilities[e] if b else 1-probabilities[e] for e,b in zip(variable,bits))
        if mass:yield alive,mass


def route_effectiveness(route,removed=()):
    removed=set(removed);total=0.
    for alive,mass in state_space(route):
        targets={r['target'] for r in route['routes'] if not removed.intersection(r['nodes']) and all(tuple(e) in alive for e in r['edges'])}
        total+=mass*math.fsum(route['weights'][t] for t in targets)
    return total


def analyze(session,route):
    identity,equipment=groups(session.job)
    records=[];common=[];excluded=[]
    declared=[g for g in equipment if g['declared']]
    count=len(declared)*len(session.config['retained_fractions'])*len(session.scenarios)*2
    if session.counter['evaluations']+count>session.config['max_evaluations']:
        raise ModelError('整装备联合重算超出显式计算预算')
    for scene in session.scenarios:
        base=evaluate_job(session.job,scene);before=values(base);task_before=contexts(base)
        own=[]
        for g in declared:
            expand(identity,g['id'])
            for fraction in session.config['retained_fractions']:
                session.counter['evaluations']+=2  # baseline plus joint recomputation
                fractions=dict.fromkeys(g['nodes'],fraction)
                # Unknown/out-of-domain clamp baselines remain excluded, never imputed.
                base_valid=not invalid(base)
                after_core=evaluate_job(session.job,scene,fractions=fractions) if base_valid else base
                after=values(after_core);task_after=contexts(after_core)
                reasons=invalid(base)+invalid(after_core)
                j0=None if any(before[n] is None for n in session.weights) else math.fsum(w*before[n]/100 for n,w in session.weights.items())
                j1=None if any(after[n] is None for n in session.weights) else math.fsum(w*after[n]/100 for n,w in session.weights.items())
                loss=None if j0 is None or j1 is None else j0-j1
                if not reasons and loss < -session.config['tolerance']:raise ModelError('整装备退化出现非单调响应')
                own.append(dict(id=g['id'],sample=scene['id'],fraction=fraction,
                    event_id='equipment-'+digest([identity['identity_sha256'],g['id'],scene['id'],fraction])[:24],
                    intervention_type='physical_equipment_joint_clamp',nodes=g['nodes'],
                    baseline_values=before,values=after,task_baseline_values=task_before,task_values=task_after,
                    clamps={n:before[n]*fraction if before[n] is not None else None for n in g['nodes']} if not task_before else {},
                    task_clamps={c:{n:v[n]*fraction if v[n] is not None else None for n in g['nodes'] if n in v} for c,v in task_before.items()},
                    J_base=j0,J_after=j1,loss=loss,valid=not reasons,reasons=reasons,
                    per_target={n:dict(before=before[n],after=after[n],loss=before[n]-after[n] if before[n] is not None and after[n] is not None else None) for n in session.weights}))
        records.extend(own)
        if own and all(r['valid'] for r in own):common.append(scene['id'])
        else:excluded.append(dict(sample=scene['id'],reason='equipment_common_domain_failure'))
    rankings=[]
    for fraction in session.config['retained_fractions']:
        rows=[]
        for g in declared:
            selected=[r for r in records if r['id']==g['id'] and r['fraction']==fraction and r['sample'] in common]
            if selected:rows.append(dict(id=g['id'],fraction=fraction,count=len(selected),mean_loss=statistics.fmean(r['loss'] for r in selected),worst_loss=max(r['loss'] for r in selected)))
        from .edge_analysis import rank
        rankings.extend(rank(rows,'mean_loss',session.config['tie_tolerance']))
    structure=[]
    if route.get('status')=='complete':
        bound=len(declared)*route['probability_states']*max(1,len(route['routes']))
        if bound>route['policy']['max_operations']:raise ModelError('整装备结构移除超出路线计算预算')
        for g in declared:
            touched=[r for r in route['routes'] if set(g['nodes']).intersection(r['nodes'])]
            after=route_effectiveness(route,g['nodes'])
            structure.append(dict(id=g['id'],intervention_type='physical_equipment_structural_removal',removed_nodes=g['nodes'],
                route_ids=[r['id'] for r in touched],score=math.fsum(r['weighted_route_contribution'] for r in touched),
                after=after,deletion_loss=route['baseline_effectiveness']-after))
    return dict(format_version='physical-equipment-analysis-1.0',identity_sha256=identity['identity_sha256'],
                status='rankable' if common else 'not_rankable',equipment=equipment,records=records,rankings=rankings,
                common_baselines=common,exclusions=excluded,structural_status=route.get('status'),structure=structure,
                policies=dict(baseline='each intact capability in its own task context',joint_recomputation=True,
                    independent_equipment_failure_probabilities=False,timed_recovery=False,route_R='union of touched routes, counted once per equipment'))


def verify(job,config,result,route):
    """Scalar recurrence + remaining-graph BFS + route-count DP, independently."""
    from .edge_analysis_verify import reference, reference_tasks
    from .model import topology
    identity,equipment=groups(job);expected_groups={g['id']:g for g in equipment if g['declared']}
    if result['identity_sha256']!=identity['identity_sha256'] or result['equipment']!=equipment:raise ModelError('装备分析身份覆盖错误')
    tol=config['tolerance'];checks=0;error=0.
    def close(a,b):
        nonlocal checks,error
        checks+=1
        if a is None or b is None:
            if a is not b:raise ModelError('装备独立核验未知状态不一致')
            return
        if not math.isfinite(b):raise ModelError('装备核验存在非有限结果')
        error=max(error,abs(a-b))
        if abs(a-b)>tol:raise ModelError('整装备独立核验数值不一致')
    weights=config['targets'];total=math.fsum(weights.values());weights={n:w/total for n,w in weights.items()}
    scenes={s['id']:s for s in job['scenarios']};seen=set()
    for r in result['records']:
        key=r['id'],r['sample'],r['fraction']
        if key in seen or r['id'] not in expected_groups or r['fraction'] not in config['retained_fractions']:raise ModelError('装备响应重复或未知')
        seen.add(key);scene=scenes[r['sample']];nodes=expected_groups[r['id']]['nodes']
        if r['nodes']!=nodes:raise ModelError('装备干预能力展开错误')
        fractions=dict.fromkeys(nodes,r['fraction']);base=reference(job,scene)
        task_base=reference_tasks(job,scene) if job.get('task_conditioning') else {}
        base_valid=all(v is not None and math.isfinite(v) and 0<=v<=100 for vs in [base,*task_base.values()] for v in vs.values())
        after=reference(job,scene,forced_fractions=fractions) if base_valid else base
        task_after=reference_tasks(job,scene,forced_fractions=fractions) if job.get('task_conditioning') and base_valid else task_base
        expected_valid=base_valid and all(v is not None and math.isfinite(v) and 0<=v<=100 for vs in [after,*task_after.values()] for v in vs.values())
        if r['valid'] is not expected_valid:raise ModelError('装备响应有效性标记不一致')
        for n,v in base.items():close(v,r['baseline_values'][n]);close(after[n],r['values'][n])
        if job.get('task_conditioning'):
            tasks=task_base;responses=reference_tasks(job,scene,forced_fractions=fractions) if base_valid else tasks
            if set(tasks)!=set(r['task_values']) or set(tasks)!=set(r['task_clamps']):raise ModelError('装备任务上下文缺失')
            for c,vs in tasks.items():
                for n,v in vs.items():close(v,r['task_baseline_values'][c][n]);close(responses[c][n],r['task_values'][c][n])
                for n in set(vs)&set(nodes):close(None if vs[n] is None else vs[n]*r['fraction'],r['task_clamps'][c][n])
        else:
            for n in nodes:close(None if base[n] is None else base[n]*r['fraction'],r['clamps'][n])
        j0=None if any(base[n] is None for n in weights) else math.fsum(w*base[n]/100 for n,w in weights.items())
        j1=None if any(after[n] is None for n in weights) else math.fsum(w*after[n]/100 for n,w in weights.items())
        close(j0,r['J_base']);close(j1,r['J_after']);close(None if j0 is None or j1 is None else j0-j1,r['loss'])
        for n in weights:
            close(base[n],r['per_target'][n]['before']);close(after[n],r['per_target'][n]['after'])
            close(None if base[n] is None or after[n] is None else base[n]-after[n],r['per_target'][n]['loss'])
    samples=sorted(scenes)
    if config['baseline_policy']=='first_holdout':samples=samples[:1]
    elif config['baseline_policy']=='evenly_spaced_holdout':
        count=min(config['baseline_count'],len(samples));samples=[samples[i*(len(samples)-1)//(count-1)] for i in range(count)] if count>1 else samples
    expected={(g,s,f) for g in expected_groups for s in samples for f in config['retained_fractions']}
    if seen!=expected:raise ModelError('装备响应覆盖不完整')
    common=[s for s in samples if all(r['valid'] for r in result['records'] if r['sample']==s)] if expected_groups else []
    if common!=result['common_baselines']:raise ModelError('装备共同比较基准错误')
    if result['status']!=('rankable' if common else 'not_rankable') or result['structural_status']!=route.get('status'):raise ModelError('装备分析状态不一致')
    from .edge_analysis import rank
    rankings=[]
    for f in config['retained_fractions']:
        rows=[]
        for p in expected_groups:
            losses=[r['loss'] for r in result['records'] if r['id']==p and r['fraction']==f and r['sample'] in common]
            if losses:rows.append(dict(id=p,fraction=f,count=len(losses),mean_loss=statistics.fmean(losses),worst_loss=max(losses)))
        rankings.extend(rank(rows,'mean_loss',config['tie_tolerance']))
    if rankings!=result['rankings']:raise ModelError('装备损失排名汇总错误')
    if route.get('status')=='complete':
        order=topology(job['model']);prob={(r['feeder'],r['receiver']):r['probability'] for r in route['edge_probabilities']}
        if {r['id'] for r in result['structure']}!=set(expected_groups):raise ModelError('装备结构响应覆盖错误')
        def bfs(removed):
            answer=0.
            for alive,mass in state_space(route):
                targets=set()
                for c in route['contexts']:
                    reached=set(c['sources'])-removed;todo=list(reached)
                    for a in todo:
                        for u,v in c['edges']:
                            if u==a and (u,v) in alive and v not in removed and v not in reached:reached.add(v);todo.append(v)
                    targets.update(reached&set(c['targets']))
                answer+=mass*math.fsum(weights[t] for t in targets)
            return answer
        base=bfs(set())
        for row in result['structure']:
            removed=set(expected_groups[row['id']]['nodes']);after=bfs(removed)
            if row['removed_nodes']!=sorted(removed):raise ModelError('装备结构移除集合错误')
            close(after,row['after']);close(base-after,row['deletion_loss'])
            score=0.
            for c in route['contexts']:
                full=dict.fromkeys(c['nodes'],0.);avoiding=dict(full)
                for s in c['sources']:full[s]=1.;avoiding[s]=0. if s in removed else 1.
                for n in order:
                    if n not in full:continue
                    for a,b in c['edges']:
                        if a==n:
                            full[b]+=full[a]*prob[a,b]
                            if b not in removed:avoiding[b]+=avoiding[a]*prob[a,b]
                score+=math.fsum(weights[t]*(full[t]-avoiding[t]) for t in c['targets'])
            close(score,row['score'])
    return dict(status='passed',checks=checks,max_error=error,methods=['independent scalar recurrence','remaining-graph BFS','all-routes minus avoiding-equipment dynamic programming'])

"""Independent scalar replay and derivative checks for archived edge analysis."""
import math

from .model import ModelError, topology
from .structure import digest


def reference_tasks(job,scenario,changes=(),forced=None,forced_fractions=None,context_forced=None):
    results={}
    for c in job['task_contexts']:
        pairs={tuple(e) for e in c['edges']};nodes=set(c['nodes'])
        model=dict(job['model'],nodes=[n for n in job['model']['nodes'] if n['id'] in nodes],edges=[e for e in job['model']['edges'] if (e['feeder'],e['receiver']) in pairs])
        roots=nodes-{e['receiver'] for e in model['edges']}
        local=dict(model=model,extension=job.get('extension'))
        scene=dict(scenario,node_values={n:v for n,v in scenario['node_values'].items() if n in roots})
        clamps={n:v for n,v in (forced or {}).items() if n in nodes}
        clamps.update((context_forced or {}).get(c['id'],{}))
        if forced_fractions:
            baseline=reference(local,scene)
            clamps.update({n:baseline[n]*r for n,r in forced_fractions.items() if n in nodes})
        results[c['id']]=reference(local,scene,[change for change in changes if tuple(change[:2]) in pairs],clamps)
    return results


def reference(job, scenario, changes=(), forced=None,forced_fractions=None,context_forced=None):
    """Independent recurrence: no calls to the production evaluator or supply helper."""
    if job.get('task_conditioning'):
        task_values=reference_tasks(job,scenario,changes,forced,forced_fractions,context_forced)
        aggregate={}
        for node in job['model']['nodes']:
            values=[v[node['id']] for v in task_values.values() if node['id'] in v]
            aggregate[node['id']]=None if any(v is None for v in values) else math.fsum(values)/len(values)
        return aggregate
    if forced_fractions:
        base=reference(job,scenario)
        forced={n:base[n]*r for n,r in forced_fractions.items()}
    model = job['model']
    edges = model['edges']
    factors = {(a,b):r for a,b,r in changes}
    delta = (job.get('extension') or {}).get('delta_values', {})
    result = {}
    for n in topology(model):
        incoming = [e for e in edges if e['receiver']==n]
        if forced and n in forced:
            result[n]=forced[n]
        elif not incoming:
            result[n]=scenario['node_values'].get(n)
        else:
            inputs=[]
            valid=True
            for e in incoming:
                x=result[e['feeder']]
                if x is None or e['alpha'] is None or e['beta'] is None:
                    valid=False
                    break
                key=e['feeder'],n
                if key in factors:
                    if not 0<=x<=100:
                        valid=False
                        break
                    x*=factors[key]
                inputs.append((x,e['alpha'],e['beta']))
            d=delta.get(n) if job.get('extension') is not None else 0.
            result[n]=(min(sum(a*x+100*(1-a) for x,a,b in inputs)/len(inputs),
                           min(x+b for x,a,b in inputs))+d) if valid and d is not None else None
    return result


def _branches(inputs, tolerance):
    terms=[sum(a*x+100*(1-a) for x,a,b in inputs)/len(inputs)]+[x+b for x,a,b in inputs]
    low=min(terms)
    return [i for i,t in enumerate(terms) if abs(t-low)<=tolerance]


def verify(report):
    from .node_analysis import verify_nodes
    unhashed={k:v for k,v in report.items() if k!='result_sha256'}
    if digest(unhashed)!=report['result_sha256']:
        raise ModelError('分析结果摘要不一致')
    config=report['config_snapshot']
    tol=config['tolerance']
    audit=dict(status='passed', scalar_state_checks=0, scalar_value_checks=0,
               non_descendant_checks=0, monotonicity_checks=0, intact_checks=0,
               local_difference_checks=0, local_difference_skipped=0,
               path_product_checks=0, path_sum_difference_checks=0,
               path_sum_difference_skipped=0, max_scalar_error=0., max_difference_error=0.,
               max_path_sum_error=0., result_sha256=report['result_sha256'])
    def close(a,b,label):
        if a is None or b is None:
            if a is not b:
                raise ModelError(label+'缺失状态不一致')
            return 0.
        error=abs(a-b)
        if error>tol:
            raise ModelError(label+f'独立数值差超限：{error}')
        return error
    for result in report['jobs']:
        if 'equipment_analysis' in result:
            from .equipment_analysis import verify as verify_equipment
            audit.setdefault('equipment_analysis',[]).append(verify_equipment(result['model_snapshot'],config,result['equipment_analysis'],result['route_criticality']))
        if 'route_criticality' in result:
            from .route_criticality_verify import verify as verify_routes
            audit.setdefault('route_criticality',[]).append(verify_routes(result['model_snapshot']['model'],config,result['route_criticality'],result['model_snapshot'].get('mapping')))
            if result['model_snapshot'].get('task_conditioning') and result['model_snapshot'].get('task_contexts')!=result['route_criticality'].get('contexts'):raise ModelError('分任务FDNA上下文与已核验任务绑定不一致')
        if 'structure' in result:
            from .graph_analysis_verify import verify as verify_structure
            from .graph_analysis import compare
            audit.setdefault('structure',[]).append(verify_structure(result['structure']))
            if result.get('structure_comparison')!=compare(result['structure'],result,config):
                raise ModelError('结构与FDNA对照绑定或数值不一致')
        if 'nodes_analysis' in result:
            audit.setdefault('node_analysis', []).append(verify_nodes(result, config))
        job=result['model_snapshot']; model=job['model']
        scenarios={s['id']:s for s in job['scenarios']}
        bases={s:reference(job,scene) for s,scene in scenarios.items()}
        states={(s['sample'],tuple(tuple(c) for c in s['changes'])):s for s in result['states']}
        adjacency={n['id']:set() for n in model['nodes']}
        for e in model['edges']:
            adjacency[e['feeder']].add(e['receiver'])
        for state in result['states']:
            expected=reference(job,scenarios[state['sample']],state['changes'])
            if job.get('task_conditioning'):
                expected_tasks=reference_tasks(job,scenarios[state['sample']],state['changes'])
                if set(expected_tasks)!=set(state.get('task_values',{})):raise ModelError('分任务状态记录缺失')
                for cid,values in expected_tasks.items():
                    for n,v in values.items():close(v,state['task_values'][cid][n],'分任务状态')
            for n,value in expected.items():
                audit['max_scalar_error']=max(audit['max_scalar_error'],close(value,state['values'][n],'整网递推'))
                audit['scalar_value_checks']+=1
            expected_J=None if any(expected[n] is None for n in result['weights']) else sum(w*expected[n]/100 for n,w in result['weights'].items())
            close(expected_J,state['J'],'评价量')
            audit['scalar_state_checks']+=1
            if state['changes']:
                affected={c[1] for c in state['changes']}
                pending=list(affected)
                while pending:
                    for n in adjacency[pending.pop()]:
                        if n not in affected:
                            affected.add(n);pending.append(n)
                for n in expected:
                    if n not in affected:
                        close(expected[n],bases[state['sample']][n],'非后代不变')
                        audit['non_descendant_checks']+=1
                    before=bases[state['sample']][n]
                    if before is not None and expected[n] is not None:
                        if expected[n]>before+tol:
                            raise ModelError('独立重算出现非单调响应')
                        audit['monotonicity_checks']+=1
                if all(c[2]==1 for c in state['changes']):
                    for n in expected:
                        if bases[state['sample']][n] is not None and 0<=bases[state['sample']][n]<=100:
                            # Enabled r=1 can explicitly block an outside upstream in delta cases.
                            if expected[n] is not None:
                                close(expected[n],bases[state['sample']][n],'完整保留')
                    audit['intact_checks']+=1
        slopes={}
        for state in result['states']:
            if state['changes'] or not state['valid']:
                continue
            sample=state['sample']
            views=[(None,state['values'],state['branches'],model['edges'])]
            if job.get('task_conditioning'):
                views=[(c['id'],state['task_values'][c['id']],state['task_branches'][c['id']],[e for e in model['edges'] if [e['feeder'],e['receiver']] in c['edges']]) for c in job['task_contexts']]
            for context_id,values,branches,edges in views:
                for n,branch in branches.items():
                    incoming=[e for e in edges if e['receiver']==n]
                    if not incoming:continue
                    inputs=[(values[e['feeder']],e['alpha'],e['beta']) for e in incoming]
                    for i,e in enumerate(incoming):
                        stored=next(s for s in branch['edge_slopes'] if s['feeder']==e['feeder'])
                        active=_branches(inputs,config['branch_tolerance'])
                        if len(active)!=1:
                            if stored['slope'] is not None:raise ModelError('并列分支被错误报告为唯一导数')
                            audit['local_difference_skipped']+=1;continue
                        analytic=e['alpha']/len(inputs) if active==[0] else float(active==[i+1])
                        close(analytic,stored['slope'],'局部导数')
                        slopes[sample,context_id,e['feeder'],n]=analytic
                        h=config['difference_step'];plus=list(inputs);minus=list(inputs)
                        x,a,b=inputs[i];plus[i]=(x+h,a,b);minus[i]=(x-h,a,b)
                        if (_branches(plus,config['branch_tolerance'])!=active or _branches(minus,config['branch_tolerance'])!=active):
                            audit['local_difference_skipped']+=1;continue
                        def value(v):return min(sum(a*x+100*(1-a) for x,a,b in v)/len(v),min(x+b for x,a,b in v))
                        numerical=(value(plus)-value(minus))/(2*h);error=abs(numerical-analytic)
                        if error>max(tol,1e-7):raise ModelError('局部斜率独立差分核验失败')
                        audit['max_difference_error']=max(audit['max_difference_error'],error);audit['local_difference_checks']+=1
        paths={p['id']:p for p in result['paths']['paths']}
        for row in result['paths']['local_records']:
            if row['gain'] is None:
                continue
            gain=1.
            for a,b in paths[row['id']]['edges']:
                gain*=slopes[row['sample'],paths[row['id']].get('context_id'),a,b]
            close(gain,row['gain'],'路径局部增益')
            audit['path_product_checks']+=1
        if result['paths']['search_complete']:
            grouped={}
            for row in result['paths']['local_records']:
                p=paths[row['id']]
                grouped.setdefault((row['sample'],p.get('context_id'),p['nodes'][0],p['target']),[]).append(row)
            for (sample,context_id,source,target),rows in grouped.items():
                if any(r['gain'] is None for r in rows):
                    audit['path_sum_difference_skipped']+=1
                    continue
                baseline=bases[sample];h=config['difference_step']
                edges=model['edges']
                if context_id is not None:
                    baseline=reference_tasks(job,scenarios[sample])[context_id]
                    plus=reference_tasks(job,scenarios[sample],context_forced={context_id:{source:baseline[source]+h}})[context_id]
                    minus=reference_tasks(job,scenarios[sample],context_forced={context_id:{source:baseline[source]-h}})[context_id]
                    context=next(c for c in job['task_contexts'] if c['id']==context_id)
                    edges=[e for e in model['edges'] if [e['feeder'],e['receiver']] in context['edges']]
                else:
                    plus=reference(job,scenarios[sample],forced={source:baseline[source]+h})
                    minus=reference(job,scenarios[sample],forced={source:baseline[source]-h})
                # Only verify a finite difference when all affected local branches stay unique.
                stable=True
                for p in [paths[r['id']] for r in rows]:
                    for n in p['nodes'][1:]:
                        incoming=[e for e in edges if e['receiver']==n]
                        bs=[_branches([(v[e['feeder']],e['alpha'],e['beta']) for e in incoming],config['branch_tolerance']) for v in (baseline,plus,minus)]
                        if any(len(b)!=1 for b in bs) or not bs[0]==bs[1]==bs[2]:
                            stable=False
                if not stable:
                    audit['path_sum_difference_skipped']+=1
                    continue
                numerical=(plus[target]-minus[target])/(2*h)
                error=abs(numerical-sum(r['gain'] for r in rows))
                if error>max(tol,1e-7):
                    raise ModelError('完整路径局部增益和与整网差分不一致')
                audit['max_path_sum_error']=max(audit['max_path_sum_error'],error)
                audit['path_sum_difference_checks']+=1
        # Independently recompute each exported loss, including invalid exploratory rows.
        experiments=[result['edges'],result['combinations'],result['combinations']['curves']]+result['paths']['joint_by_budget']
        for experiment in experiments:
            for row in experiment['records']:
                values=reference(job,scenarios[row['sample']],row['changes'])
                base=bases[row['sample']]
                loss=None if any(values[n] is None or base[n] is None for n in result['weights']) else sum(w*(base[n]-values[n])/100 for n,w in result['weights'].items())
                close(loss,row['loss'],'导出损失')
                valid=all(v is not None and math.isfinite(v) and 0<=v<=100 for v in values.values()) and all(v is not None and 0<=v<=100 for v in base.values())
                if job.get('task_conditioning'):
                    valid=valid and all(v is not None and math.isfinite(v) and 0<=v<=100 for states in (reference_tasks(job,scenarios[row['sample']],row['changes']),reference_tasks(job,scenarios[row['sample']])) for local in states.values() for v in local.values())
                if valid!=row['valid']:
                    raise ModelError('有效性标记与独立标量重算不一致')
            for sample in experiment['common_baselines']:
                own=[r for r in experiment['records'] if r['sample']==sample]
                if not own or not all(r['valid'] for r in own):
                    raise ModelError('共同基准包含无效或缺失记录')
            for summary in experiment['summaries']:
                entries=[r['loss'] for r in experiment['records'] if r['id']==summary['id'] and r['sample'] in experiment['common_baselines']]
                if not entries or any(v is None for v in entries):
                    raise ModelError('汇总包含缺失或不存在的共同基准')
                close(sum(entries)/len(entries),summary['mean_loss'],'共同基准均值')
        lookup={(r['sample'],r['id']):r for r in result['combinations']['records']}
        for row in result['combinations']['interactions']:
            # Recompute the single-edge losses independently, not from stored sums.
            sample=row['sample'];scene=scenarios[sample]
            baseline=bases[sample]
            separate=0.
            for a,b in row['edges']:
                changed=reference(job,scene,[(a,b,config['combination_fraction'])])
                separate+=sum(w*(baseline[n]-changed[n])/100 for n,w in result['weights'].items())
            close(separate,row['sum_single_losses'],'组合单边对照')
            close(lookup[sample,row['id']]['loss']-separate,row['interaction'],'组合非加性')
    return audit

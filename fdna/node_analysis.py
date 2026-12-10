"""Whole-network node criticality under explicit output-state clamps.

A retained fraction clamps a node to that fraction of its intact baseline
output, suspending its incoming recurrence. It is not edge degradation,
physical member failure, or threshold cascade failure.
"""
import math
import statistics

from .additive import evaluate_additive
from .engine import evaluate
from .model import ModelError
from .edge_analysis import rank, reachable, _summary
from .edge_analysis_verify import reference


def analyze_nodes(session, edge_baselines):
    config, job = session.config, session.job
    nodes = sorted(n['id'] for n in session.model['nodes'])
    records, common, covered, exclusions = [], [], [], []
    for scenario in session.scenarios:
        base = session.evaluate(scenario)
        sample_records = []
        for node in nodes:
            for fraction in config['retained_fractions']:
                session.counter['evaluations'] += 1
                if session.counter['evaluations'] > config['max_evaluations']:
                    raise ModelError('节点与边分析共享重算预算超限，未发布不完整排名')
                original = base['values'][node]
                if any(v.get(node) is None or not 0<=v[node]<=100 for v in base.get('task_values',{}).values() if node in v):original=None
                forced = None if original is None or not 0 <= original <= 100 else original*fraction
                core = None
                if forced is not None:
                    intervention = dict(basis='baseline-relative node output clamp; suspend incoming recurrence', node_values={node:forced})
                    from .task_conditioned import evaluate_job
                    core=evaluate_job(job,scenario,fractions={node:fraction})
                values = {n['id']:n['value'] for n in core['nodes']} if core else dict(base['values'])
                reasons = [dict(node=n, value=v, code='unknown_or_outside_se_range') for n,v in values.items()
                           if v is None or not math.isfinite(v) or not 0 <= v <= 100]
                if forced is None: reasons.append(dict(node=node, code='invalid_baseline_clamp'))
                for state in (core or {}).get('nodes',[]):
                    for cid,v in state.get('task_values',{}).items():
                        if v is None or not math.isfinite(v) or not 0<=v<=100:reasons.append(dict(node=state['id'],task_context=cid,code='task_state_unknown_or_outside_range'))
                extrapolation, unchecked = [], []
                for state in (core or {}).get('nodes', []):
                    for term in state['terms']:
                        bounds = job.get('training_ranges', {}).get(state['id'], {}).get(term['feeder'])
                        x = term['operability']
                        if bounds is None: unchecked.append([term['feeder'], state['id']])
                        elif x is not None and not bounds[0]-config['tolerance'] <= x <= bounds[1]+config['tolerance']:
                            extrapolation.append([term['feeder'], state['id']])
                valid = base['valid'] and not reasons
                J = None if any(values[n] is None for n in session.weights) else math.fsum(w*values[n]/100 for n,w in session.weights.items())
                loss = None if J is None or base['J'] is None else base['J']-J
                if valid and loss < -config['tolerance']: raise ModelError('节点退化产生非单调目标响应')
                row = dict(id=node, sample=scenario['id'], fraction=fraction, forced_value=forced,
                           values=values, J_base=base['J'], J_after=J, loss=loss, valid=valid,
                           relative_loss=loss/base['J'] if loss is not None and base['J'] > config['tolerance'] else None,
                           per_node_loss={n:None if v is None or base['values'][n] is None else base['values'][n]-v for n,v in values.items()},
                           reasons=reasons, baseline_reasons=base['reasons'],
                           extrapolated=bool(base['extrapolation'] or extrapolation),
                           coverage_checked=not (base['coverage_unchecked'] or unchecked))
                if core and core.get('task_cores'):
                    row.update(task_values={c['context']['id']:{n['id']:n['value'] for n in c['core']['nodes']} for c in core['task_cores']},task_baseline_values=base['task_values'],task_forced_values={c['context']['id']:next(n['value'] for n in c['core']['nodes'] if n['id']==node) for c in core['task_cores'] if node in c['context']['nodes']})
                sample_records.append(row)
        records.extend(sample_records)
        if all(r['valid'] for r in sample_records):
            common.append(scenario['id'])
            if all(r['coverage_checked'] and not r['extrapolated'] for r in sample_records): covered.append(scenario['id'])
        else: exclusions.append(dict(sample=scenario['id'], invalid_cases=[dict(node=r['id'],fraction=r['fraction']) for r in sample_records if not r['valid']]))
    def rankings(population):
        result = []
        for fraction in config['retained_fractions']:
            rows=[]
            for node in nodes:
                selected=[r for r in records if r['sample'] in population and r['id']==node and r['fraction']==fraction]
                if selected:
                    own_ranks=[]
                    for sample in population:
                        own=rank([dict(id=r['id'],loss=r['loss']) for r in records if r['sample']==sample and r['fraction']==fraction], 'loss', config['tie_tolerance'])
                        own_ranks.append(next(r['rank'] for r in own if r['id']==node))
                    from .task_conditioned import affected_nodes
                    rows.append(dict(id=node,fraction=fraction,count=len(selected),**_summary([r['loss'] for r in selected]),
                                     is_evaluation_target=node in session.weights,
                                     direct_target_mean_loss=statistics.fmean(session.weights.get(node,0)*r['per_node_loss'][node]/100 for r in selected),
                                     downstream_target_mean_loss=statistics.fmean(math.fsum(w*r['per_node_loss'][n]/100 for n,w in session.weights.items() if n!=node) for r in selected),
                                     min_rank=min(own_ranks),max_rank=max(own_ranks),top_rank_frequency=sum(r==1 for r in own_ranks)/len(own_ranks),
                                     reachable_targets=sorted(set(session.weights)&affected_nodes(job,node)),
                                     per_node_mean_loss={n:statistics.fmean(r['per_node_loss'][n] for r in selected) for n in nodes}))
            result.extend(rank(rows,'mean_loss',config['tie_tolerance']))
        return result
    intersection=sorted(set(common)&set(edge_baselines))
    edge_common_rankings=[]
    for fraction in config['retained_fractions']:
        rows=[]
        for a,b in session.edges:
            selected=[session.response(s,[(a,b,fraction)]) for s in session.scenarios if s['id'] in intersection]
            if selected:rows.append(dict(id=a+' → '+b,feeder=a,receiver=b,fraction=fraction,count=len(selected),**_summary([r['loss'] for r in selected])))
        edge_common_rankings.extend(rank(rows,'mean_loss',config['tie_tolerance']))
    return dict(status='rankable' if common else 'not_rankable', records=records, rankings=rankings(common),
                covered_rankings=rankings(covered), common_baselines=common, covered_baselines=covered,
                available_baselines=len(session.scenarios), exclusions=exclusions,
                node_edge_common_baselines=intersection, node_edge_common_rankings=rankings(intersection),
                node_edge_common_edge_rankings=edge_common_rankings,
                semantics='clamp output to intact baseline output times fraction; incoming recurrence suspended; frozen downstream equations',
                domain='all declared nodes finite in [0,100]; common population across all nodes and fractions; no clipping')


def verify_nodes(result, config):
    """Replay clamps using independent scalar recurrence and rebuild rankings."""
    job=result['model_snapshot']; weights=result['weights']; data=result['nodes_analysis']; tol=config['tolerance']
    scenarios={s['id']:s for s in job['scenarios']}
    audit=dict(status='passed',states=0,values=0,max_error=0.)
    def close(a,b):
        if a is None or b is None:
            if a is not b: raise ModelError('节点分析独立核验缺失状态不一致')
        else:
            error=abs(a-b);audit['max_error']=max(audit['max_error'],error)
            if error>tol: raise ModelError('节点分析独立核验数值不一致')
    valid_by_sample={}
    covered_by_sample={}
    expected_keys={(s['sample'],n['id'],f) for s in result['states'] if not s['changes'] for n in job['model']['nodes'] for f in config['retained_fractions']}
    keys=[(r['sample'],r['id'],r['fraction']) for r in data['records']]
    if len(keys)!=len(set(keys)) or set(keys)!=expected_keys:raise ModelError('节点响应记录缺失或重复')
    for row in data['records']:
        scene=scenarios[row['sample']];base=reference(job,scene);v=base[row['id']]
        if job.get('task_conditioning'):
            from .edge_analysis_verify import reference_tasks
            all_baseline_tasks=reference_tasks(job,scene)
            if any(values.get(row['id']) is None or not 0<=values[row['id']]<=100 for values in all_baseline_tasks.values() if row['id'] in values):v=None
        force=v*row['fraction'] if v is not None and 0<=v<=100 else None
        expected=reference(job,scene,forced_fractions={row['id']:row['fraction']}) if force is not None else base
        if job.get('task_conditioning') and force is not None:
            from .edge_analysis_verify import reference_tasks
            expected_tasks=reference_tasks(job,scene,forced_fractions={row['id']:row['fraction']})
            baseline_tasks=reference_tasks(job,scene)
            if set(expected_tasks)!=set(row.get('task_values',{})):raise ModelError('节点分任务记录缺失')
            for cid,values in expected_tasks.items():
                for n,v in values.items():close(v,row['task_values'][cid][n]);close(baseline_tasks[cid][n],row['task_baseline_values'][cid][n])
                if row['id'] in values:close(values[row['id']],row['task_forced_values'][cid])
        close(force,row['forced_value'])
        affected={row['id']}|reachable(job['model'],row['id'])
        for n,x in expected.items():
            close(x,row['values'][n]);audit['values']+=1
            if n not in affected:close(x,base[n])
            if row['valid'] and x>base[n]+tol:raise ModelError('节点分析非单调响应')
            close(None if x is None or base[n] is None else base[n]-x,row['per_node_loss'][n])
        J=lambda values:None if any(values[n] is None for n in weights) else math.fsum(w*values[n]/100 for n,w in weights.items())
        before,after=J(base),J(expected)
        close(before,row['J_base']);close(after,row['J_after']);close(None if before is None or after is None else before-after,row['loss'])
        valid=force is not None and all(x is not None and math.isfinite(x) and 0<=x<=100 for x in [*base.values(),*expected.values()])
        if job.get('task_conditioning') and force is not None:valid=valid and all(x is not None and math.isfinite(x) and 0<=x<=100 for states in (baseline_tasks,expected_tasks) for values in states.values() for x in values.values())
        if valid!=row['valid']:raise ModelError('节点分析有效域不一致')
        valid_by_sample.setdefault(row['sample'],[]).append(valid)
        unchecked=False;outside=False
        coverage_states=[(base,None),(expected,row['id'] if force is not None else None)]
        if job.get('task_conditioning') and force is not None:
            coverage_states=[(values,skip,cid) for states,skip in [(baseline_tasks,None),(expected_tasks,row['id'])] for cid,values in states.items()]
        for coverage_entry in coverage_states:
            values,skip=coverage_entry[:2]
            scoped_edges={tuple(e) for c in job.get('task_contexts',[]) if len(coverage_entry)==3 and c['id']==coverage_entry[2] for e in c['edges']}
            for edge in job['model']['edges']:
                if len(coverage_entry)==3 and (edge['feeder'],edge['receiver']) not in scoped_edges:continue
                if edge['receiver']==skip:continue
                bounds=job.get('training_ranges',{}).get(edge['receiver'],{}).get(edge['feeder'])
                x=values[edge['feeder']]
                if bounds is None:unchecked=True
                elif x is not None and not bounds[0]-tol<=x<=bounds[1]+tol:outside=True
        if row['coverage_checked']!= (not unchecked) or row['extrapolated']!=outside:raise ModelError('节点覆盖核验不一致')
        covered_by_sample.setdefault(row['sample'],[]).append(not unchecked and not outside)
        if row['fraction']==1 and valid:
            for n in base:close(expected[n],base[n])
        audit['states']+=1
    common=sorted(s for s,flags in valid_by_sample.items() if all(flags))
    if common!=sorted(data['common_baselines']):raise ModelError('节点分析共同有效基准不一致')
    covered=[s for s in common if all(covered_by_sample[s])]
    if sorted(covered)!=sorted(data['covered_baselines']):raise ModelError('节点覆盖基准不一致')
    intersection=sorted(set(common)&set(result['edges']['common_baselines']))
    if intersection!=data['node_edge_common_baselines']:raise ModelError('节点边共同基准不一致')
    for field,population in [('rankings',common),('covered_rankings',covered),('node_edge_common_rankings',intersection)]:
        for fraction in config['retained_fractions']:
            expected_rows=[]
            for node in sorted(n['id'] for n in job['model']['nodes']):
                rows=[r for r in data['records'] if r['sample'] in population and r['fraction']==fraction and r['id']==node]
                if rows:expected_rows.append(dict(id=node,mean_loss=statistics.fmean(r['loss'] for r in rows)))
            ranked=rank(expected_rows,'mean_loss',config['tie_tolerance'])
            actual=[r for r in data[field] if r['fraction']==fraction]
            if [(r['id'],r['rank']) for r in ranked]!=[(r['id'],r['rank']) for r in actual]:raise ModelError('节点排名不一致')
            for a,b in zip(ranked,actual):
                selected=[r for r in data['records'] if r['sample'] in population and r['fraction']==fraction and r['id']==a['id']]
                if b['count']!=len(population):raise ModelError('节点排名样本数不一致')
                for key,value in _summary([r['loss'] for r in selected]).items():close(value,b[key])
                if 'direct_target_mean_loss' in b:
                    node=a['id']
                    direct=statistics.fmean(result['weights'].get(node,0)*r['per_node_loss'][node]/100 for r in selected)
                    propagated=statistics.fmean(math.fsum(w*r['per_node_loss'][n]/100 for n,w in result['weights'].items() if n!=node) for r in selected)
                    close(direct,b['direct_target_mean_loss']);close(propagated,b['downstream_target_mean_loss'])
                    close(direct+propagated,b['mean_loss'])
                positions=[]
                for sample in population:
                    own=rank([dict(id=r['id'],loss=r['loss']) for r in data['records'] if r['sample']==sample and r['fraction']==fraction],'loss',config['tie_tolerance'])
                    positions.append(next(r['rank'] for r in own if r['id']==a['id']))
                close(min(positions),b['min_rank']);close(max(positions),b['max_rank'])
                close(sum(p==1 for p in positions)/len(positions),b['top_rank_frequency'])
                for n in b['per_node_mean_loss']:close(statistics.fmean(r['per_node_loss'][n] for r in selected),b['per_node_mean_loss'][n])
    for row in data['node_edge_common_edge_rankings']:
        losses=[]
        for sample in intersection:
            base=reference(job,scenarios[sample]);after=reference(job,scenarios[sample],[(row['feeder'],row['receiver'],row['fraction'])])
            losses.append(math.fsum(w*(base[n]-after[n])/100 for n,w in weights.items()))
        close(statistics.fmean(losses),row['mean_loss'])
    return audit

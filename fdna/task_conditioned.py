"""Evaluate task-local FDNA recurrences, sharing intervention identity only.

The mean shown for a shared node is a display summary. It is NEVER fed back
into another task: each downstream receives its own task's state.
"""
from copy import deepcopy
import math

from .engine import evaluate
from .additive import evaluate_additive
from .model import ModelError


def affected_nodes(job,start,edge=None):
    contexts=job.get('task_contexts') if job.get('task_conditioning') else None
    groups=[c['edges'] for c in contexts if start in c['nodes'] and (edge is None or list(edge) in c['edges'])] if contexts else [[[e['feeder'],e['receiver']] for e in job['model']['edges']]]
    affected={start}
    for edges in groups:
        seen={start};pending=[start]
        for n in pending:
            for a,b in edges:
                if a==n and b not in seen:seen.add(b);pending.append(b)
        affected.update(seen)
    return affected


def local_job(job,context):
    nodes=set(context['nodes']);edges={tuple(e) for e in context['edges']}
    model=deepcopy(job['model'])
    model['nodes']=[n for n in model['nodes'] if n['id'] in nodes]
    model['edges']=[e for e in model['edges'] if (e['feeder'],e['receiver']) in edges]
    receivers={e['receiver'] for e in model['edges']}
    model['case_extension']['delta']={n:v for n,v in model['case_extension']['delta'].items() if n in receivers}
    model['reported_fit']=[r for r in model['reported_fit'] if r['receiver'] in receivers]
    model['chains']=[]
    extension=deepcopy(job.get('extension'))
    if extension is not None:
        receivers={e['receiver'] for e in model['edges']}
        extension['delta_values']={n:v for n,v in extension['delta_values'].items() if n in receivers}
    return dict(model=model,extension=extension)


def evaluate_job(job,scenario,changes=(),forced=None,fractions=None):
    contexts=job.get('task_contexts') if job.get('task_conditioning') else None
    if not contexts:
        if fractions:
            baseline=evaluate_job(job,scenario)
            baseline_values={n['id']:n['value'] for n in baseline['nodes']}
            forced={n:baseline_values[n]*r for n,r in fractions.items()}
        intervention=dict(basis='explicit task-local node output clamp',node_values=forced) if forced else None
        edge_intervention=dict(basis='receiver-specific input quality',edges=[dict(feeder=a,receiver=b,retained_fraction=r) for a,b,r in changes]) if changes else None
        return (evaluate_additive(job['model'],scenario,job['extension'],intervention=intervention,edge_intervention=edge_intervention)
                if job.get('extension') is not None else evaluate(job['model'],scenario,intervention=intervention,edge_intervention=edge_intervention))
    cores=[];by_node={n['id']:[] for n in job['model']['nodes']}
    for context in contexts:
        local=local_job(job,context);roots=set(context['nodes'])-{e['receiver'] for e in local['model']['edges']}
        own_scenario=dict(scenario,node_values={n:v for n,v in scenario['node_values'].items() if n in roots})
        allowed={tuple(e) for e in context['edges']}
        own_changes=[c for c in changes if tuple(c[:2]) in allowed]
        own_forced={n:v for n,v in (forced or {}).items() if n in context['nodes']}
        own_fractions={n:v for n,v in (fractions or {}).items() if n in context['nodes']}
        core=evaluate_job(local,own_scenario,own_changes,own_forced,own_fractions)
        cores.append(dict(context=deepcopy(context),core=core))
        for node in core['nodes']:by_node[node['id']].append((context,node))
    merged=[]
    for identifier,entries in by_node.items():
        if not entries:raise ModelError('分任务计算未覆盖能力节点')
        row=deepcopy(entries[0][1]);values=[n['value'] for _,n in entries]
        row['value']=None if any(v is None for v in values) else math.fsum(values)/len(values)
        row['terms']=[dict(t,task_context=c['id']) for c,n in entries for t in n['terms']]
        row['blockers']=[dict(b,task_context=c['id']) for c,n in entries for b in n['blockers']]
        row['task_values']={c['id']:n['value'] for c,n in entries}
        row['display_aggregation']='task-local values; arithmetic mean for shared-node display only'
        merged.append(row)
    return dict(nodes=merged,task_cores=cores,status='complete' if all(n['value'] is not None for n in merged) else 'blocked')

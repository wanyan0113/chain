"""Production audits for this fixed simulation protocol and single-parent study.

Reference arithmetic shares identities and RNG primitives, not the production
node generator or cached sweep recurrence. No empirical validation is claimed.
"""
import math
from pathlib import Path

from .formation_source import parse, file_hash, require


def audit_samples(network, side, config, generated):
    from .formation_simulation import run
    # Deterministic replay includes RNG streams, observations and base-case split.
    replay=run(network,side,config)
    require(replay==generated,'deterministic SE replay differs')
    profiles={p['node_id']:p for p in config['node_profiles']}
    parents={e['receiver']:e['feeder'] for e in network['edges']}
    cases={c['base_case_id']:c for c in generated['base_cases']}
    from .formation_simulation import _rng
    roots=sorted(set(network['nodes'])-set(parents));maximum=0.;count=0
    for row in generated['rows']:
        case=cases[row['base_case_id']];rep=int(row['sample_id'].rsplit(':r',1)[1])
        environment=config['condition_groups'][row['fit_group']]
        expected={}
        for i,node in enumerate(roots):
            offset=(((i*3+case['pattern'])%7)-3)*.8
            jitter=float(_rng(config['seed'],'root_jitter',case['base_case_id'],rep,node).uniform(-.15,.15))
            retained=case['retention'] if node in case['target_roots'] else 1.
            expected[node]=(profiles[node]['profile']['root_se']+offset+jitter)*retained*(1-.06*environment)
        for role,penalty in [('coordination',.08),('manifestation',.12)]:
            for node,p in profiles.items():
                if p['role']!=role:continue
                expected[node]=expected[parents[node]]*(.75+.25*p['profile']['intrinsic_condition'])*(.90+.10*p['task_condition'])*(1-penalty*environment)
        require(set(expected)==set(network['nodes']),'SE reference identity coverage differs')
        for node,value in expected.items():
            maximum=max(maximum,abs(value-row['predictor_values'][node]));count+=1
            require(abs(row['node_values'][node]-value)<=.200000001,'observation noise outside declared bounds')
    require(maximum<=1e-10,'independent single-parent clean SE differs')
    return dict(status='passed',checked_values=count,max_clean_difference=maximum,deterministic_replay=True,
        scope='fixed synthetic protocol; shared RNG/identity primitives; independently expanded scalar clean equations')


def audit_sweep(directory, network, side):
    directory=Path(directory)
    data=parse((directory/'curves.json').read_bytes());grid=data['grid_x'];series=data['series']
    require(grid==list(range(101)),'unexpected sweep grid')
    nodes={n['id']:n for n in side['outputs']}
    bindings=parse((directory/'input_bindings.json').read_bytes())
    require(len(bindings)==6 and {(b['model'],b['group']) for b in bindings}==
        {(m,g) for m in ('base','free_delta') for g in ('normal','environment_mild','environment_hard')},
        'sweep model binding coverage differs')
    expected={(m,g,n) for m in ('base','free_delta') for g in ('normal','environment_mild','environment_hard') for n in nodes}
    require(len(series)==len(expected) and {(s['model'],s['group'],s['source']) for s in series}==expected,'sweep model/environment/node coverage incomplete')
    maximum=0.;points=negative=inside_negative=0
    for binding in bindings:
        path=Path(binding['model_file'])
        require(file_hash(path)==binding['model_sha256'],'sweep model binding changed')
        model=parse(path.read_bytes());parents={e['receiver']:e for e in model['edges']}
        require(len(parents)==len(model['edges']),'single-parent audit does not support multi-parent graphs')
        require({(e['feeder'],e['receiver']) for e in model['edges']}=={(e['feeder'],e['receiver']) for e in network['edges']},'audit topology differs')
        delta=parse((path.parents[1]/'extensions'/path.name).read_bytes())['delta_values'] if binding['model']=='free_delta' else {}
        order=[];pending=set(nodes)
        while pending:
            ready=sorted(n for n in pending if n not in parents or parents[n]['feeder'] in order)
            require(ready,'audit dependency cycle');order.extend(ready);pending.difference_update(ready)
        for s in [s for s in series if (s['model'],s['group'])==(binding['model'],binding['group'])]:
            source=s['source'];affected=set()
            require(all(s[field]==nodes[source][key] for field,key in (
                ('task_id','task_id'),('source_role','role'),('source_alias','artifact_id'),('source_physical_id','physical_id'))),
                'sweep source labels differ from bound task identity')
            for n in order:
                if n in parents and (parents[n]['feeder']==source or parents[n]['feeder'] in affected):affected.add(n)
            target=s['target']
            require(nodes[target]['role']=='manifestation' and nodes[target]['task_id']==nodes[source]['task_id'],'sweep terminal identity differs')
            require(s['target_alias']==nodes[target]['artifact_id'],'sweep target label differs')
            for index,x in enumerate(grid):
                values={}
                for n in order:
                    if n==source:values[n]=float(x)
                    elif n not in parents:values[n]=100.
                    else:
                        edge=parents[n];v=values[edge['feeder']]
                        values[n]=min(edge['alpha']*v+100*(1-edge['alpha']),v+edge['beta'])+delta.get(n,0.)
                maximum=max(maximum,abs(values[target]-s['grid_y'][index]))
                for n,curve in s['intermediate_outputs'].items():maximum=max(maximum,abs(values[n]-curve[index]))
                issues=[]
                for n in sorted(affected):
                    p=parents[n]['feeder'];lo,hi=binding['training_predictor_ranges'][n][p]
                    if not lo-1e-8<=values[p]<=hi+1e-8:
                        issues.append(dict(receiver=n,feeder=p,value=values[p],training_min=lo,training_max=hi))
                require(s['inside_affected_training_support'][index]==(not issues) and s['support_issues'][index]==issues,'sweep support mask differs')
                require(s['outside_se_range'][index]==(not 0<=values[target]<=100),'sweep range flags differ')
                points+=1;negative+=values[target]<0;inside_negative+=values[target]<0 and not issues
    require(points==len(series)*len(grid) and maximum<=1e-8,'full-grid scalar audit failed')
    return dict(status='passed',points_checked=points,max_closed_form_difference=maximum,
        negative_points=negative,negative_points_inside_marked_support=inside_negative,
        scope='all grid values and affected-equation marginal support; not empirical reliability or parameter uniqueness')

"""Isolated fixed-plan paired evaluation for the fifteen-task run."""
import json
import hashlib
import math
import time
from pathlib import Path
from .formation_simulation import NetworkGenerator
from .engine import evaluate

policy=Path(__file__).with_name('relay_plan.json')

def require(ok,message):
    if not ok:
        raise ValueError(message)

def load(path):
    return json.loads(path.read_bytes())

def generate(structure,config):
    begin=time.perf_counter()
    spec=load(policy)
    expected=spec['expected']
    network=load(structure/'network.json')
    side=load(structure/'sidecar.json')
    reviews={(e['chain_id'],e['message_index']):e for e in side['dependency_reviews']}
    rates={}
    for row in spec['rows'].values():
        edge=reviews[row['chain_id'],int(row['ordinal'])]
        ids=row['physical_path'].split(' / ')
        key=row['parent_id'],row['receiver_id']
        require(key not in rates and edge['physical_path']==ids and edge['id']==row['id'] and key==(edge['feeder'],edge['receiver']),'binding')
        start,end=map(int,row['window_ms'][1:-1].split(','))
        if row['category']=='internal':
            require(len(ids)==2 and ids[0]==ids[1] and start==end,'internal')
            value=1
        else:
            require(len(ids)==3 and start<end and row['category']=='relay','path')
            intervals=spec['curves'][ids[1]]
            prior=None
            matches=[]
            for lo,hi,fraction in intervals:
                require(type(lo)==type(hi)==int and lo<hi and (prior is None or lo>=prior),'interval')
                require(type(fraction) in (int,float) and 0<=fraction<=1,'state')
                if lo<=start and end<=hi:
                    matches.append(fraction)
                prior=hi
            require(len(matches)==1,'coverage')
            value=matches[0]
        rates[key]=value
    require(len(reviews)==len(rates)==len(network['edges']),'scope')
    gen=NetworkGenerator(dict(format_version='1.0',basis='isolated fixed plan',**network),config['mechanism'])
    profiles={n['node_id']:n for n in config['node_profiles']}
    conditions={n:dict(C=profiles[n]['profile']['intrinsic_condition'],M=profiles[n]['task_condition'],E=config['condition_groups']['normal']) for n in gen.receivers}
    roots={n:profiles[n]['profile']['root_se'] for n in gen.roots}
    result=gen.evaluate(roots,condition_values_by_node=conditions,relay_factors=rates)
    require(all(math.isclose(result['node_values_clean'][k],v,abs_tol=1e-10,rel_tol=0) for k,v in expected['generator'].items()),'generator mismatch')
    edges=[dict(feeder=f,receiver=t,retained_fraction=v) for (f,t),v in rates.items()]
    return dict(edges=edges,values=result['node_values_clean'],seconds=time.perf_counter()-begin,
                plan_sha256=hashlib.sha256(policy.read_bytes()).hexdigest())

def propagate(se,fit):
    begin=time.perf_counter()
    data=load(se/'planning.json')
    require(data['plan_sha256']==hashlib.sha256(policy.read_bytes()).hexdigest(),'changed policy')
    model=load(fit/'base/fitted_models/normal.json')
    scenario=load(fit/'base/nominal_root_scenario.json')
    result=evaluate(model,scenario,edge_intervention=dict(basis='planning simulation',edges=data['edges']))
    expected=load(policy)['expected']['fdna']
    values={n['id']:n['value'] for n in result['nodes']}
    require(set(values)==set(expected) and all(math.isclose(values[k],v,abs_tol=1e-10,rel_tol=0) for k,v in expected.items()),'FDNA mismatch')
    return dict(generator=data['values'],fdna=values,terms=[t for n in result['nodes'] for t in n['terms']],
                seconds=time.perf_counter()-begin,generation_seconds=data['seconds'],plan_sha256=data['plan_sha256'])

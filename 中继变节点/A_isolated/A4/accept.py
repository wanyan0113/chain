import sys,pathlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from trial import *
from copy import deepcopy
def require(ok,reason):
    if not ok:
        raise ValueError(reason)

def validate():
    audit=json.loads((here.parent/'audit.json').read_bytes())
    check=json.loads((here.parent/'relay-a3-control-20261226-01.json').read_bytes())
    require(not audit['differences'],'audit')
    rows=audit['rows']
    for name,digest in check['outputs'].items():
        if Path(name).name in {'network.json','simulation_config.json','normal.json','nominal_root_scenario.json','sidecar.json'}:
            stage,relative=name.split('/',1)
            path,=(root/stage).glob('*/'+relative)
            require(hashlib.sha256(path.read_bytes()).hexdigest()==digest,name)
    network=read('network')
    side=read('sidecar')
    edges={(e['chain_id'],e['message_index']):e for e in side['dependency_reviews']}
    def bound_plan(records,states):
        if records!=rows:
            raise ValueError('unbound identity')
        return plan(records,states)
    for row in rows.values():
        e=edges[row['chain_id'],int(row['ordinal'])]
        require((e['feeder'],e['receiver'],e['physical_path'],e['id'])==(row['parent_id'],row['receiver_id'],row['physical_path'].split(' / '),row['id']),'identity')
    config=read('simulation_config')
    folder,=(root/'fit_and_publish').glob('*/payload/base')
    model=json.loads((folder/'fitted_models/normal.json').read_bytes())
    scenario=json.loads((folder/'nominal_root_scenario.json').read_bytes())
    gen=NetworkGenerator(dict(format_version='1.0',basis='isolated fixed plan',**network),config['mechanism'])
    profiles={n['node_id']:n for n in config['node_profiles']}
    conditions={n:dict(C=profiles[n]['profile']['intrinsic_condition'],M=profiles[n]['task_condition'],E=config['condition_groups']['normal']) for n in gen.receivers}
    roots={n:profiles[n]['profile']['root_se'] for n in gen.roots}
    base=gen.evaluate(roots,condition_values_by_node=conditions)['node_values_clean']
    original={n['id']:n['value'] for n in evaluate(model,scenario)['nodes']}
    curves={}
    for i,uid in enumerate(sorted(audit['services'])):
        spans=sorted(tuple(map(int,rows[k]['window_ms'][1:-1].split(','))) for k in audit['services'][uid])
        split=spans[0][1]
        curves[uid]=[[0,split,1],[split,1000000,.4+i*.04]]
    curves['uid-77'][1][2]=.5
    blocked=[]
    for reason,bad in [('missing',[]),('partial',[[0,1200,1]]),('conflict',[[0,2500,1],[1500,20000,.5]]),('invalid',[[0,20000,1.5]])]:
        try:
            plan(rows,{**curves,'uid-77':bad})
        except ValueError:
            blocked.append(reason)
        else:
            raise ValueError(reason)
    corrupt=deepcopy(rows)
    first=next(iter(corrupt.values()))
    first['physical_path']='uid-1 / uid-77 / uid-2'
    try:
        bound_plan(corrupt,curves)
    except (KeyError,ValueError):
        blocked.append('unknown identity')
    else:
        raise ValueError('identity')
    factors=bound_plan(rows,curves)
    require(len(factors)==len(network['edges'])==30,'scope')
    sim=gen.evaluate(roots,condition_values_by_node=conditions,relay_factors=factors)
    intervention=dict(basis='planning only',edges=[dict(feeder=f,receiver=t,retained_fraction=v) for (f,t),v in factors.items()])
    try:
        evaluate(model,scenario,edge_intervention={**intervention,'edges':intervention['edges']*2})
    except ValueError:
        blocked.append('duplicate')
    else:
        raise ValueError('duplicate')
    fd=evaluate(model,scenario,edge_intervention=intervention)
    values=dict(roots)
    computed=dict(scenario['node_values'])
    evidence=[]
    affected=set()
    for node in sim['topological_order']:
        if node in roots:
            continue
        row,=[r for r in rows.values() if r['receiver_id']==node]
        parent=row['parent_id']
        ids=row['physical_path'].split(' / ')
        start,end=map(int,row['window_ms'][1:-1].split(','))
        fraction=1 if len(ids)==2 else next(v for a,b,v in curves[ids[1]] if a<=start and b>=end)
        require(factors[parent,node]==fraction,node)
        if fraction!=1 or parent in affected:
            affected.add(node)
        received=values[parent]*fraction
        cfg=config['mechanism']['nodes'][node]
        require(cfg['mechanism_type']=='weighted' and cfg['weights']=={parent:1},node)
        f=cfg['condition_function']
        c=conditions[node]
        values[node]=received*(f['capability_base']+f['capability_gain']*c['C'])*(f['task_base']+f['task_gain']*c['M'])*(1-f['environment_penalty']*c['E'])
        edge,=[x for x in model['edges'] if x['receiver']==node and x['feeder']==parent]
        supply=computed[parent]*fraction
        computed[node]=min(100-edge['alpha']*(100-supply),supply+edge['beta'])
        actual,=[x for x in fd['nodes'] if x['id']==node]
        require(math.isclose(sim['node_details'][node]['parent_clean'][parent],received,abs_tol=1e-10,rel_tol=0),'generator input')
        require(math.isclose(actual['terms'][0]['operability'],supply,abs_tol=1e-10,rel_tol=0),'FDNA input')
        evidence.append(dict(task=row['task'],edge=row['id'],fraction=fraction,generator_input=received,fdna_input=supply))
    actuals={n['id']:n['value'] for n in fd['nodes']}
    for calculated,observed,reference in [(values,sim['node_values_clean'],base),(computed,actuals,original)]:
        require(set(calculated)==set(observed)==set(reference),'nodes')
        for k,v in calculated.items():
            require(math.isclose(v,observed[k],abs_tol=1e-10,rel_tol=0),k)
            if k not in affected:
                require(reference[k]==observed[k],k)
    single=bound_plan(rows,{uid:(curve if uid=='uid-77' else [[0,1000000,1]]) for uid,curve in curves.items()})
    single_gen=gen.evaluate(roots,condition_values_by_node=conditions,relay_factors=single)['node_values_clean']
    single_fd={n['id']:n['value'] for n in evaluate(model,scenario,edge_intervention=dict(basis='single service',edges=[dict(feeder=f,receiver=t,retained_fraction=v) for (f,t),v in single.items()]))['nodes']}
    downstream=set()
    for n in sim['topological_order']:
        for (f,t),v in single.items():
            if t==n and (v!=1 or f in downstream):
                downstream.add(t)
    for case,reference in [(single_gen,base),(single_fd,original)]:
        require(any(case[k]!=reference[k] for k in downstream),'no effect')
        require(all(case[k]==reference[k] for k in set(reference)-downstream),'unrelated drift')
    return dict(single_unaffected=len(base)-len(downstream),curves=curves,blocked=blocked,edges=evidence,unaffected=len(values)-len(affected),generator=values,fdna=computed)
if __name__=='__main__':
    print(json.dumps(validate(),sort_keys=True))


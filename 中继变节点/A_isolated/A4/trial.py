from pathlib import Path
import sys,json,hashlib,math
here=Path(__file__).resolve().parent
sys.path.insert(1,str(here.parent/'A3-tuw2n5iy'))
from fdna.formation_simulation import NetworkGenerator
from fdna.engine import evaluate
root=Path('D:/formation-runs/relay-a3-control-20261226-01/stages')
def read(name):
    path,=root.rglob(name+'.json')
    return json.loads(path.read_bytes())
def plan(rows,curves):
    factors={}
    services=set()
    for key,row in rows.items():
        edge=row['parent_id'],row['receiver_id']
        if edge in factors or key!=row['review_key']:
            raise ValueError('duplicate')
        ids=row['physical_path'].split(' / ')
        start,end=map(int,row['window_ms'][1:-1].split(','))
        if row['category']=='internal' and len(ids)==2 and ids[0]==ids[1] and start==end:
            factors[edge]=1
            continue
        if row['category']!='relay' or len(ids)!=3 or start>=end:
            raise ValueError('identity')
        service=ids[1]
        services.add(service)
        previous=None
        matches=[]
        for lo,hi,value in curves[service]:
            if type(lo)!=int or type(hi)!=int or lo>=hi or (previous is not None and previous>lo):
                raise ValueError('interval')
            if type(value) not in (float,int) or not 0<=value<=1:
                raise ValueError('fraction')
            previous=hi
            if lo<=start and end<=hi:
                matches.append(value)
        if len(matches)!=1:
            raise ValueError('coverage')
        factors[edge]=matches[0]
    if services!=set(curves):
        raise ValueError('service')
    return factors

def run():
    audit=json.loads((here.parent/'audit.json').read_bytes())
    if audit['differences']:
        raise ValueError('audit')
    network=read('network')
    config=read('simulation_config')
    model=json.loads(next((root/'fit_and_publish').glob('*/payload/base/fitted_models/normal.json')).read_bytes())
    scenario=read('nominal_root_scenario') if len(list(root.rglob('nominal_root_scenario.json')))==1 else json.loads(next((root/'fit_and_publish').glob('*/payload/base/nominal_root_scenario.json')).read_bytes())
    generator=NetworkGenerator(dict(format_version='1.0',basis='isolated fixed plan',**network),config['mechanism'])
    profiles={n['node_id']:n for n in config['node_profiles']}
    conditions={n:dict(C=profiles[n]['profile']['intrinsic_condition'],M=profiles[n]['task_condition'],E=config['condition_groups']['normal']) for n in generator.receivers}
    roots={n:profiles[n]['profile']['root_se'] for n in generator.roots}
    results={}
    for rate in [1,.5]:
        curves={uid:[[0,1000000,rate]] for uid in audit['services']}
        factors=plan(audit['rows'],curves)
        if set(factors)!={(e['feeder'],e['receiver']) for e in network['edges']}:
            raise ValueError('edge scope')
        sim=generator.evaluate(roots,condition_values_by_node=conditions,relay_factors=factors)
        intervention=dict(basis='fixed plan',edges=[dict(feeder=f,receiver=t,retained_fraction=v) for (f,t),v in factors.items()])
        fd=evaluate(model,scenario,edge_intervention=intervention)
        results[str(rate)]=dict(generator=sim['node_values_clean'],fdna=fd['nodes'])
        if rate==1:
            if sim!=generator.evaluate(roots,condition_values_by_node=conditions):
                raise ValueError('generator drift')
            if [v['value'] for v in fd['nodes']] != [v['value'] for v in evaluate(model,scenario)['nodes']]:
                raise ValueError('FDNA drift')
    (here/'paired.json').write_text(json.dumps(results,indent=2),encoding='utf8')
if __name__=='__main__':
    run()



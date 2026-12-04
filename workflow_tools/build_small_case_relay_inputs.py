"""Prepare source-topology relay inputs; execute only through generic task_flow."""
from pathlib import Path
from copy import deepcopy
from itertools import permutations
import json,hashlib
from task_flow.team_contracts import prepare
from task_flow.team_execution import prepare_execution
from task_flow.primary_standby import validate_scene
from design.engine import validate_document

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'formation_generator/selected_small_case'

def build(destination=BASE/'relay_inputs'):
    if destination.exists():raise ValueError('choose a new input directory')
    read=lambda p:json.loads(p.read_text(encoding='utf-8'))
    source=BASE/'declared_work_inputs'
    raw=read(BASE/'network_n15_t3_seed770000.json')
    scene=read(source/'scene.json');config=read(source/'config.json');mapping=read(source/'mapping.json')
    ref=['small-case-source-relay-v1']
    relays=raw['layers']['C'];ends=raw['layers']['R']+raw['layers']['D']+raw['layers']['A']
    incidence={n:{relays[j]for j,v in enumerate(row)if v>0}for n,row in zip(ends,raw['comm'])}
    uid={node:u['uid']for u in raw['units']for node in u['nodes'].values()}
    artifacts={a['id']:a for a in scene['artifacts']}
    for name in relays:
        artifacts[name]['available']=True
        artifacts[name]['source_refs']+=ref
    for a in scene['artifacts']:
        a['attributes']['communication_protocol']='source-relay-topology-v1'
        a['attributes'].pop('communication_range',None)
    scene['scope']='Same task/member/quality input as declared_work_inputs; actual source relay incidence replaces the earlier simulated inter-unit direct links.'
    routes=[];rejected=[]
    for left in ends:
        for right in ends:
            if left==right:continue
            paths=[]
            if uid[left]==uid[right]:paths.append(dict(via=[],latency_s=0,source_refs=ref))
            for relay in sorted(incidence[left]&incidence[right]):
                ids=[left,relay,right]
                if len({uid[x]for x in ids})==len(ids):paths.append(dict(via=[relay],source_refs=ref))
                else:rejected.append(dict(left=left,right=right,via=[relay],reason='physical_alias_capacity_conflict'))
            for a,b in permutations(relays,2):
                if a not in incidence[left]or b not in incidence[right]:continue
                ids=[left,a,b,right]
                if len({uid[x]for x in ids})==len(ids):paths.append(dict(via=[a,b],source_refs=ref))
                else:rejected.append(dict(left=left,right=right,via=[a,b],reason='physical_alias_capacity_conflict'))
            routes.append(dict(**{'from':left,'to':right},paths=paths))
    for link in scene['links']:
        local=uid[link['from']]==uid[link['to']]
        link.update(communicates=local,distance=dict(value=0 if local else 1,unit='declared-relation'),
            max_distance=dict(value=1,unit='declared-relation'),source_refs=link['source_refs']+ref)
    config['execution']['routing']=dict(closed_world=True,direct_latency_s=0,routes=routes)
    relay_metrics=[dict(artifact=n,duration_s=t,cost=dict(value=c,unit=scene['policies']['cost_unit']),source_refs=ref)
                   for n,t,c in [('C33',.100,.10),('C89',.060,.14),('C98',.040,.18)]]
    config['execution']['relay_metrics']=relay_metrics
    # Candidate generation is complete; phase-one network sampling is deliberately bounded.
    # The scored optimizer subsequently searches over every generated candidate.
    config['budgets'].update(network_nodes=100,networks=1)
    scene['policies']['max_network_search_nodes']=1000000
    validate_document(scene);prepare(mapping,config);prepare_execution(scene,config);validate_scene(scene,config)
    destination.mkdir(parents=True)
    def save(name,value):(destination/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for p in source.iterdir():
        if p.name=='jobs.json'or p.name.startswith(('catalog-','request-')):
            (destination/p.name).write_bytes(p.read_bytes())
    save('scene.json',scene);save('mapping.json',mapping);save('config.json',config)
    save('relay_provenance.json',dict(format_version='small-case-relay-input-1.0',origin='source_topology_and_declared_simulation',
        source_sha256=hashlib.sha256((BASE/'network_n15_t3_seed770000.json').read_bytes()).hexdigest(),
        incidence={k:sorted(v)for k,v in incidence.items()},
        backbone=dict(all_C_pairs_connected=True,source='inherited source kc backbone assumption; not measured from comm matrix'),
        relay_metrics=relay_metrics,excluded_alias_paths=rejected,
        paths=sum(len(r['paths'])for r in routes),pairs=len(routes),
        quality_policy='relay has no activity output quality; add time and per-message cost, not a quality multiplier',
        preliminary_network_sampling=dict(network_nodes=100,networks=1,scope='not exhaustive; scored optimizer searches all generated candidates')))
    print(json.dumps(dict(input_dir=str(destination),pairs=len(routes),paths=sum(len(r['paths'])for r in routes),excluded_paths=len(rejected))))

if __name__=='__main__':build()

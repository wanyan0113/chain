"""Separate stage-4 step-2 synthetic fixture; does not edit prior cases."""
from copy import deepcopy
import json
from pathlib import Path

from task_flow.contracts import canonical_sha256
from design.vocabulary import KW

ROOT=Path(__file__).resolve().parents[1]


def inputs():
    raw=json.loads((ROOT/'data/physical_candidates/step1/input.json').read_text(encoding='utf8'))
    base=ROOT/'task_flow/examples/observatory_multistage'
    catalogue=json.loads((base/'catalog-1.json').read_text(encoding='utf8'))
    template=json.loads((base/'request-1.json').read_text(encoding='utf8'))
    source=['physical-chains-step2-explicit-simulation']
    caps={'observe':str(KW.AirInsightCapability),'decide':str(KW.RapidResponseCoordinationCapability),'stabilize':str(KW.ShortRangeManifestationCapability)}
    catalogue['capabilities']=[dict(uri=c,mapping_status='unmapped',source_refs=source) for c in sorted(caps.values())]
    catalogue['catalog_id']='physical-chain-step2';catalogue['objects']['rift']=['target-A','target-B']
    catalogue['activities']=[a for a in catalogue['activities'] if a['id'] in caps]
    for a in catalogue['activities']:a['required_capabilities']=[caps[a['id']]]
    jobs=[]
    for task in raw['tasks']:
        request=json.loads(json.dumps(template).replace('North-Rift',task['target']))
        request.update(request_id='request-'+task['id'],catalog_id=catalogue['catalog_id'],catalog_sha256=canonical_sha256(catalogue))
        for fact in request['static_facts']:fact['value']=False
        request['search'].update(max_length=3,max_nodes=1000)
        jobs.append(dict(task_id=task['id'],catalog=deepcopy(catalogue),request=request))
    for e in raw['equipment']:
        e['attributes'].update(target_types=['physical-demo'],level_observe=dict(value=.9,unit='1'),level_decide=dict(value=.9,unit='1'),level_act=dict(value=.9,unit='1'))
    activities={'observe':('observe','insight'),'decide':('decide','coordination'),'stabilize':('act','manifestation')}
    mapping=dict(format_version='task-flow-team-mapping-1.0',mapping_id='physical-chains-step2',version='1.0',
        communication_model='directed',allow_nonadjacent_reuse=True,evaluation=dict(mode='feasibility_only',source_refs=source),source_refs=source,
        entries=[dict(catalog_id=catalogue['catalog_id'],activity_id=a,activity_version='1.0',target_parameter='rift',activity=activity,role=role,
            min_level=.8,incoming_relation='control' if activity=='act' else 'communication',source_refs=source) for a,(activity,role) in activities.items()])
    rules=[dict(id='business-'+activity,role=role,capability=caps[action],when=[dict(field='artifact.ontology_capabilities',op='contains',value=caps[action])],source_refs=source,blocking_issue_ids=[])
        for action,(activity,role) in activities.items()]
    def cost(v):return dict(value=v,unit='sim-credit/use')
    member=[dict(artifact=p,activity=a,duration_s=1.,accuracy=.9,cost=cost(1),source_refs=source) for p,a in [('equipment-multi','observe'),('equipment-multi','decide'),('equipment-act','act')]]
    config=dict(format_version='task-flow-team-config-1.0',max_members=1,internal_policy='member_to_hub_routes',
        control_policy='all_contributing_controllers_to_all_executors_direct',schedules={},
        budgets=dict(flows_per_task=20,flow_analyses=20,team_nodes=1000,plans_per_stage=100,chain_nodes=1000,chains_per_task=100,network_nodes=1000,networks=100),
        execution=dict(format_version='team-execution-1.0',timing_policy='serial_member_timed',allow_adjacent_reuse=True,member_metrics=member,
            fusion_metrics=[dict(activity=a,duration_s=0.,cost=cost(0),source_refs=source) for a in ('observe','decide','act')],relay_metrics=[],
            routing=dict(closed_world=False,direct_latency_s=0.,routes=[]),source_refs=source))
    def link(a,b,latency):return dict(**{'from':a,'to':b},communicates=True,controls=True,distance=dict(value=0 if a==b else 1,unit='sim-distance'),
        max_distance=dict(value=10,unit='sim-distance'),latency_s=latency,source_refs=source,blocking_issue_ids=[])
    return dict(format_version='physical-chain-input-1.0',physical_input=raw,jobs=jobs,mapping=mapping,config=config,
        artifact_rules=rules,task_starts={'task-A':0.,'task-B':5.},physical_links=[link('equipment-multi','equipment-multi',.2),link('equipment-multi','equipment-act',.1)],
        policies=dict(equal_metric_score=.5,cost_unit='sim-credit/use',max_chain_combinations=1000,max_network_combinations=1000,article_table10=False),
        weights=dict(time=.3,accuracy=.4,cost=.3),source_refs=source)


if __name__=='__main__':
    out=ROOT/'data/physical_candidates/step2/input.json'
    if out.exists():raise ValueError('fixture already exists; refusing to overwrite')
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(inputs(),ensure_ascii=False,indent=2)+'\n',encoding='utf8')

"""Prepare explicit comparison fixtures, never used by the production entry.

Original member IDs are used here to translate frozen declarations only. The
emitted protocol uses physical identities and scopes, never those member IDs.
"""
import argparse
from copy import deepcopy
from pathlib import Path
import json


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def prepare(case, communication):
    case=Path(case)
    small=case/'input/planning_request.json'
    if small.exists():
        payload=read(small);data=payload['data']
        rows=data['config']['execution'].pop('member_metrics')
        data['activity_metrics']=dict(format_version='equipment-activity-metrics-1.0',member_metrics=rows,source_refs=['frozen-declared-metrics'])
        for group in data['scene']['resource_groups']:
            group['members']=[dict(physical_id=p) for p in group.pop('artifacts')]
        for row in data['scene']['contexts']:row['artifact']=dict(physical_id=row['artifact'])
        services=[]
    else:
        raw=read(case/'input/equipment_input.json')
        folders={read(p/'scene.json')['tasks'][0]['id']:p for p in (case/'reference-only/original-inputs').iterdir() if p.is_dir()}
        paths=[folders[t['id']] for t in raw['tasks']]
        first=read(paths[0]/'scene.json');config=read(paths[0]/'config.json')
        by_old={a['id']:a for a in first['artifacts']}
        def selector(name):
            a=by_old[name]
            return dict(physical_id=a['attributes']['physical_id'],scope='forwarding' if a['attributes']['source_role']=='C' else a['role'])
        scene={k:deepcopy(v) for k,v in first.items() if k not in ('artifacts','ontology_relations','knowledge','tasks')}
        model=scene['policies']['multi_role_capacity'];model.pop('role_codes')
        scene['resource_groups']=[dict(id=g['id'],capacity=g['capacity'],members=[selector(n) for n in g['artifacts']]) for g in first['resource_groups']]
        scene['contexts']=[];jobs=[];entries=[];starts={}
        mapping=read(paths[0]/'mapping.json');mapping['mapping_id']='equipment-resource-integration';mapping['entries']=entries
        for path in paths:
            current=read(path/'scene.json');tid=current['tasks'][0]['id']
            for key in first:
                if key not in ('tasks','contexts','links','ontology_relations'):
                    assert current[key]==first[key], ('nonuniform scene',tid,key)
            current_config=read(path/'config.json')
            for key in config:
                if key!='execution':assert current_config[key]==config[key],('nonuniform config',tid,key)
            for key in config['execution']:
                if key not in ('member_metrics','relay_metrics','routing','local_handoffs','declared_routes_only'):
                    assert current_config['execution'][key]==config['execution'][key],('nonuniform execution',tid,key)
            for row in current['contexts']:scene['contexts'].append(dict(deepcopy(row),artifact=selector(row['artifact'])))
            for row in read(path/'jobs.json')['jobs']:
                jobs.append(dict(task_id=row['task_id'],catalog=read(path/row['catalog_file']),request=read(path/row['request_file'])))
            task_mapping=read(path/'mapping.json')
            for key in mapping:
                if key not in ('mapping_id','entries'):assert task_mapping[key]==mapping[key],('nonuniform mapping',tid,key)
            entries.extend(deepcopy(task_mapping['entries']))
            starts[tid]=current['tasks'][0]['start_s']
        rows=[]
        for row in read(case/'input/activity_and_relay_metrics.json'):
            if row['metric_category']!='member_metrics':continue
            item={k:deepcopy(v) for k,v in row.items() if k not in ('physical_uid','functional_scope','task_identity','metric_category')}
            item.update(artifact=row['physical_uid'],task_id=row['task_identity']);rows.append(item)
        projection={}
        for role,prefix,activity,enabled in [('insight','sensor','observe','sensor_supports_moonwell'),('coordination','processor','decide','processor_present'),('manifestation','effector','act','effector_supports_moonwell')]:
            projection[role]=dict(enabled_field=enabled,fields={k:prefix+'_'+k for k in ('target_types','energy_budget','source_capability','level_'+activity)})
        data=dict(physical_input=raw,attribute_projections=projection,scene=scene,jobs=jobs,mapping=mapping,config=config,
                  task_starts=starts,max_network_nodes=100000,max_reference_combinations=100000,metrics=None,
                  activity_metrics=dict(format_version='equipment-activity-metrics-1.0',member_metrics=rows,source_refs=['frozen-simulated-metrics']))
        services=[dict(id='declared-forwarding-fixture-v1',entailed_type='urn:partial-equipment-attributes:v1:ForwardingDevice',scope='forwarding',
                       attribute_fields={k:'forwarding_'+k for k in ('target_types','source_capability','energy_budget')},source_refs=['synthetic-role-free-fixture-v1'])]
        payload=dict(format_version='planning-input-1.0',input_mode='equipment_only',data=data)
    data['format_version']='flat-native-task-input-1.2';payload['operation']='preview'
    for key in ('member_metrics','routing','relay_metrics','local_handoffs','declared_routes_only'):data['config']['execution'].pop(key,None)
    data['scene']['links']=[];data['communication']=read(communication);data['transport_service_rules']=services
    return payload


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case',type=Path,required=True);p.add_argument('--communication',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--operation',choices=('preview','chains'),default='preview')
    a=p.parse_args()
    if a.output.exists():raise ValueError('Use a fresh output file')
    payload=prepare(a.case,a.communication);payload['operation']=a.operation;a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(a.output)


if __name__=='__main__':main()

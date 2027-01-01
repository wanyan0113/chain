"""Read only the active case and published candidate records."""
import json
from collections import defaultdict

PREFIX={'sensor':'传感器','processor':'处理器','effector':'作用装置','forwarding':'转发模块'}

def load_case(root,runtime,payload=None):
    case=json.loads((runtime/'case.json').read_bytes())
    d=(payload if payload is not None else json.loads((root/case['source']).read_bytes()))['data']
    physical=d['physical_input']
    by_unit=defaultdict(list)
    for item in d['activity_metrics']['member_metrics']:
        model=item['distance_model']
        base=model['base']
        by_unit[item['artifact']].append([item['activity'],base['duration_s'],base['accuracy'],
            base['cost']['value'],model['time_per_distance_s'],model['accuracy_loss_per_distance'],model['cost_per_distance']])
    units=[]
    for u in physical['equipment']:
        fields=[]
        for key,v in u['attributes'].items():
            prefix,name=key.split('_',1)
            if isinstance(v,dict):
                v=str(v['value'])+' '+v['unit']
            elif isinstance(v,list):
                v='、'.join(v)
            elif isinstance(v,bool):
                v='是' if v else '否'
            fields.append([PREFIX[prefix],key,v])
        units.append(dict(uid=u['id'],available=u['available'],capacity=u['capacity'],cooldown=u['cooldown_s'],
                          fields=fields,metrics=by_unit[u['id']]))
    targets=[]
    for t in physical['tasks']:
        key=t['id']
        contexts=[]
        for c in d['scene']['contexts']:
            if c['task']!=key:continue
            a=c['attributes']
            contexts.append([c['artifact']['physical_id'],c['artifact']['scope'],
                *[a[n]['value'] for n in ('target_distance','quality','minimum_quality','max_duration','energy')],
                a['source_relation'],a['source_bound_passed']])
        distances=sorted({v[2] for v in contexts})
        targets.append(dict(task=key,target=t['target'],kind=t['attributes']['target_type'],
                            start=d['task_starts'][key],distance=' / '.join(map(str,distances)),contexts=contexts))
    return dict(units=units,targets=targets)


def alternatives(joint,score,task):
    primary=json.loads((joint/'selected_chains.json').read_bytes())['chains']
    chosen=next(c['id'] for c in primary.values() if c['task']==task)
    report=json.loads((joint.parent/task.split('-')[-1]/'selected_native_record.json').read_bytes())['report']
    groups=report['input_snapshot']['scene']['resource_groups']
    ids={a:g['id'] for g in groups for a in g['artifacts']}
    rows=[]
    for c in json.loads((score/'candidates.json').read_bytes()):
        if c['id']==chosen or c['resource_feasibility']!='passed':continue
        members=[' + '.join(ids[x] for x in s['members']) for s in c['plan']['steps']]
        routes=[' → '.join(ids[x] for x in m['route']['via']) or '直连' for m in c['execution']['messages']]
        rows.append([members,routes,c['metrics'],c['score']])
    return sorted(rows,key=lambda x:-x[-1])

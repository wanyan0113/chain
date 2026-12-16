"""Format-only contracts shared by communication mapping and its verifier."""
from copy import deepcopy
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from fdna.structure import digest
from .contracts import require

INPUT='equipment-communication-1.0'
OUTPUT='equipment-communication-projection-1.0'
RULE='equipment_endpoint_explicit_scope_v1'
_ROOT=Path(__file__).resolve().parents[1]
_SCENE=json.loads((_ROOT/'design/schema.json').read_text(encoding='utf-8'))
_EXEC=json.loads(Path(__file__).with_name('team_execution.schema.json').read_text(encoding='utf-8'))


def validate_native(kind,value):
    if kind=='link':schema=dict(_SCENE['properties']['links']['items'],**{'$defs':_SCENE['$defs']})
    elif kind=='routing':schema=_EXEC['properties']['routing']
    elif kind=='relay':schema=_EXEC['properties']['relay_metrics']['items']
    else:schema=_EXEC['properties']['local_handoffs']['items']
    errors=list(Draft202012Validator(schema).iter_errors(value))
    require(not errors,'invalid communication '+kind+': '+'; '.join(e.message for e in errors[:3]))


def endpoint(value,equipment_ids):
    require(isinstance(value,dict) and {'physical_id'}<=set(value)<= {'physical_id','scope','interface_id'},'invalid equipment communication endpoint')
    require(value['physical_id'] in equipment_ids,'communication endpoint references unknown equipment')
    for key in ('scope','interface_id'):
        require(key not in value or type(value[key]) is str and bool(value[key].strip()),'invalid endpoint '+key)


def validate_inputs(document,*,equipment_ids,members,relay_members,task_ids,cost_unit):
    require(isinstance(document,dict) and {'format_version','tasks','source_refs'}<=set(document)<= {'format_version','tasks','source_refs','interfaces'}
        and document['format_version']==INPUT,'invalid equipment communication input')
    digest([document,equipment_ids,members,relay_members,task_ids,cost_unit])
    for values in (equipment_ids,task_ids):
        require(isinstance(values,list) and values and all(type(v) is str and v.strip() for v in values)
            and len(set(values))==len(values),'invalid communication context identities')
    require(isinstance(members,dict) and members,'verified communication members required')
    for name,row in members.items():
        require(type(name) is str and bool(name) and isinstance(row,dict) and set(row)=={'physical_id','scope'}
            and row['physical_id'] in equipment_ids and type(row['scope']) is str and bool(row['scope']),'invalid communication member binding')
    require(isinstance(relay_members,list) and all(type(n) is str and n in members for n in relay_members)
        and len(set(relay_members))==len(relay_members),'invalid proven relay members')
    require(type(cost_unit) is str and bool(cost_unit.strip()),'communication cost unit missing')
    require(isinstance(document['source_refs'],list) and document['source_refs'] and all(type(r) is str and r.strip() for r in document['source_refs']),'communication source missing')
    seen=set()
    interfaces=document.get('interfaces',[])
    require(isinstance(interfaces,list),'interfaces must be a list')
    for interface in interfaces:
        require(isinstance(interface,dict) and {'physical_id','interface_id','allowed_scopes','source_refs'}<=set(interface)<= {'physical_id','interface_id','allowed_scopes','source_refs','resource_id'},'invalid declared interface')
        require(interface['physical_id'] in equipment_ids and type(interface['interface_id']) is str and bool(interface['interface_id']),'invalid interface identity')
        scopes=interface['allowed_scopes'];refs=interface['source_refs']
        require(isinstance(scopes,list) and scopes and all(type(s) is str and s for s in scopes) and len(set(scopes))==len(scopes),'invalid interface applicability')
        require(isinstance(refs,list) and refs and all(type(r) is str and r for r in refs),'interface source missing')
        require('resource_id' not in interface or type(interface['resource_id']) is str and interface['resource_id'],'invalid interface resource identity')
        key=(interface['physical_id'],interface['interface_id']);require(key not in seen,'duplicate declared interface');seen.add(key)
    tasks=document['tasks']
    require(isinstance(tasks,list) and all(isinstance(t,dict) for t in tasks)
        and [t.get('task_id') for t in tasks]==task_ids,'communication task scope/order mismatch')
    for task in tasks:
        require({'task_id','links','routing','relay_metrics'}<=set(task)<= {'task_id','links','routing','relay_metrics','local_handoffs','declared_routes_only'},'invalid communication task fields')
        require('declared_routes_only' not in task or type(task['declared_routes_only']) is bool,'invalid declared-route policy')
        for key in ('links','relay_metrics','local_handoffs'):
            require(key not in task or isinstance(task[key],list),'invalid communication '+key)
        require(isinstance(task['routing'],dict) and set(task['routing'])=={'closed_world','direct_latency_s','routes'}
            and isinstance(task['routing']['routes'],list),'invalid equipment routing policy')
        # Validate existing scalar fields with existing schemas. Endpoint values
        # are temporarily represented as strings for format validation only.
        routing=deepcopy(task['routing']);routing['routes']=[];validate_native('routing',routing)
        for row in task['links']:
            require(isinstance(row,dict) and 'from' in row and 'to' in row,'invalid equipment link')
            endpoint(row['from'],equipment_ids);endpoint(row['to'],equipment_ids)
            clone=deepcopy(row);clone.update({'from':'format-left','to':'format-right'});validate_native('link',clone)
        for route in task['routing']['routes']:
            require(isinstance(route,dict) and set(route)=={'from','to','paths'} and isinstance(route['paths'],list),'invalid equipment route')
            endpoint(route['from'],equipment_ids);endpoint(route['to'],equipment_ids)
            clone=deepcopy(route);clone.update({'from':'format-left','to':'format-right'})
            for i,path in enumerate(route['paths']):
                require(isinstance(path,dict) and 'via' in path and isinstance(path['via'],list),'invalid equipment path')
                for hop in path['via']:endpoint(hop,equipment_ids)
                clone['paths'][i]['via']=['format-hop-'+str(j) for j in range(len(path['via']))]
            validate_native('routing',dict(routing,routes=[clone]))
        for key,kind in (('relay_metrics','relay'),('local_handoffs','local')):
            for row in task.get(key,[]):
                require(isinstance(row,dict) and 'artifact' in row,'invalid equipment communication metric')
                endpoint(row['artifact'],equipment_ids)
                clone=deepcopy(row);clone['artifact']='format-member';validate_native(kind,clone)
                if kind=='relay':require(row['cost']['unit']==cost_unit,'relay metric cost unit mismatch')

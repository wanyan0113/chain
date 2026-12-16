"""Independent endpoint scan; never uses the production communication resolver."""
from copy import deepcopy
from fdna.structure import digest
from .contracts import require
from .communication_contracts import OUTPUT,RULE,validate_inputs


def verify(result,document,*,equipment_ids,members,relay_members,task_ids,cost_unit):
    ctx=dict(equipment_ids=equipment_ids,members=members,relay_members=relay_members,task_ids=task_ids,cost_unit=cost_unit)
    validate_inputs(document,**ctx)
    require(isinstance(result,dict) and set(result)=={'format_version','rule','binding','tasks','endpoint_trace','source_refs','scope','result_sha256'},'invalid communication projection fields')
    require(result['result_sha256']==digest({k:v for k,v in result.items() if k!='result_sha256'}),'communication projection digest mismatch')
    require(result['format_version']==OUTPUT and result['rule']==RULE and result['binding']==dict(input_sha256=digest(document),context_sha256=digest(ctx)),'communication projection binding mismatch')
    trace=[]
    def lookup(ep,task,location):
        # Scan source declarations and member records; no generator indexes.
        matching=[];physical_interfaces=[]
        for interface in document.get('interfaces',[]):
            if interface['physical_id']==ep['physical_id']:physical_interfaces.append(interface)
        for name,binding in members.items():
            if binding['physical_id']!=ep['physical_id']:continue
            if 'scope' in ep and ep['scope']!=binding['scope']:continue
            matching.append((name,binding['scope']))
        selected=None
        if 'interface_id' in ep:
            choices=[i for i in physical_interfaces if i['interface_id']==ep['interface_id']]
            require(len(choices)==1,'independent interface identity not unique');selected=choices[0]
        elif physical_interfaces:
            choices=[]
            for interface in physical_interfaces:
                if any(scope in interface['allowed_scopes'] for _,scope in matching):choices.append(interface)
            require(len(choices)==1,'independent implicit interface not unique');selected=choices[0]
        if selected is not None:matching=[(name,scope) for name,scope in matching if scope in selected['allowed_scopes']]
        require(len(matching)==1,'independent member endpoint not unique')
        trace.append(dict(task_id=task,location=location,endpoint=deepcopy(ep),member_id=matching[0][0],interface=deepcopy(selected),rule=RULE))
        return matching[0][0]
    expected=[]
    for source in document['tasks']:
        tid=source['task_id'];target=dict(task_id=tid,links=[],routing=deepcopy(source['routing']),relay_metrics=[])
        for i,row in enumerate(source['links']):
            item=deepcopy(row)
            for key in ('from','to'):item[key]=lookup(row[key],tid,'links/'+str(i)+'/'+key)
            target['links'].append(item)
        target['routing']['routes']=[]
        for i,row in enumerate(source['routing']['routes']):
            item=deepcopy(row)
            for key in ('from','to'):item[key]=lookup(row[key],tid,'routes/'+str(i)+'/'+key)
            for j,path in enumerate(row['paths']):
                item['paths'][j]['via']=[]
                for k,ep in enumerate(path['via']):item['paths'][j]['via'].append(lookup(ep,tid,'routes/'+str(i)+'/paths/'+str(j)+'/via/'+str(k)))
            target['routing']['routes'].append(item)
        for field in ('relay_metrics','local_handoffs'):
            if field not in source:continue
            target[field]=[]
            for i,row in enumerate(source[field]):
                item=deepcopy(row);item['artifact']=lookup(row['artifact'],tid,field+'/'+str(i)+'/artifact');target[field].append(item)
        if 'declared_routes_only' in source:target['declared_routes_only']=source['declared_routes_only']
        # Independent output invariants, not a call to the generator validator.
        for field in ('links',):
            pairs=[(r['from'],r['to']) for r in target[field]]
            require(len(pairs)==len(set(pairs)),'independent duplicate link')
        pairs=[]
        for route in target['routing']['routes']:
            pair=(route['from'],route['to']);require(pair[0]!=pair[1] and pair not in pairs,'independent duplicate/self route');pairs.append(pair)
            paths=[]
            for path in route['paths']:
                nodes=path['via']
                require(len(nodes)==len(set(nodes)) and not set(nodes)&set(pair),'independent repeated route node')
                require(set(nodes)<={r['artifact'] for r in target['relay_metrics']},'independent missing relay metric')
                require(('latency_s' in path)==(not nodes),'independent path latency policy mismatch')
                require(tuple(nodes) not in paths,'independent duplicate path');paths.append(tuple(nodes))
        relays=[r['artifact'] for r in target['relay_metrics']]
        require(len(relays)==len(set(relays)) and all(n in relay_members for n in relays),'independent relay proof mismatch')
        local=[r['artifact'] for r in target.get('local_handoffs',[])]
        require(len(local)==len(set(local)),'independent duplicate local handoff')
        expected.append(target)
    require(result['tasks']==expected,'communication declaration mapping mismatch')
    require(result['endpoint_trace']==trace and result['source_refs']==document['source_refs']
        and result['scope']=='allowed declarations only; no execution or feasibility conclusion','communication provenance or scope mismatch')
    return dict(status='passed',tasks=len(expected),links=sum(len(t['links']) for t in expected),routes=sum(len(t['routing']['routes']) for t in expected),
        method='independent source endpoint/interface scan',result_sha256=result['result_sha256'])

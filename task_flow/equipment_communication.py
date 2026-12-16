"""Equipment/interface declarations to native communication fields only."""
from copy import deepcopy
from fdna.structure import digest
from .contracts import require
from .communication_contracts import INPUT,OUTPUT,RULE,validate_inputs


def prepare(document,*,equipment_ids,members,relay_members,task_ids,cost_unit):
    ctx=dict(equipment_ids=equipment_ids,members=members,relay_members=relay_members,task_ids=task_ids,cost_unit=cost_unit)
    validate_inputs(document,**ctx)
    by_equipment={p:[] for p in equipment_ids}
    for name,binding in members.items():by_equipment[binding['physical_id']].append((name,binding['scope']))
    interfaces=document.get('interfaces',[]);trace=[]
    def resolve(ep,task,location):
        candidates=[(n,s) for n,s in by_equipment[ep['physical_id']] if 'scope' not in ep or ep['scope']==s]
        applicable=[i for i in interfaces if i['physical_id']==ep['physical_id']]
        interface=None
        if 'interface_id' in ep:
            choices=[i for i in applicable if i['interface_id']==ep['interface_id']]
            require(len(choices)==1,'unknown declared communication interface');interface=choices[0]
        elif applicable:
            choices=[i for i in applicable if any(s in i['allowed_scopes'] for _,s in candidates)]
            require(len(choices)==1,'ambiguous or unavailable communication interface');interface=choices[0]
        if interface is not None:candidates=[(n,s) for n,s in candidates if s in interface['allowed_scopes']]
        require(len(candidates)==1,'ambiguous or unproven communication member endpoint')
        member=candidates[0][0]
        trace.append(dict(task_id=task,location=location,endpoint=deepcopy(ep),member_id=member,
            interface=deepcopy(interface),rule=RULE))
        return member
    tasks=[]
    for source in document['tasks']:
        tid=source['task_id'];links=[];routes=[];relays=[];local=[]
        for i,row in enumerate(source['links']):
            item=deepcopy(row)
            for end in ('from','to'):item[end]=resolve(row[end],tid,'links/'+str(i)+'/'+end)
            links.append(item)
        for i,row in enumerate(source['routing']['routes']):
            item=deepcopy(row)
            for end in ('from','to'):item[end]=resolve(row[end],tid,'routes/'+str(i)+'/'+end)
            for j,path in enumerate(row['paths']):
                item['paths'][j]['via']=[resolve(ep,tid,'routes/'+str(i)+'/paths/'+str(j)+'/via/'+str(k)) for k,ep in enumerate(path['via'])]
            routes.append(item)
        for key,target in (('relay_metrics',relays),('local_handoffs',local)):
            for i,row in enumerate(source.get(key,[])):
                item=deepcopy(row);item['artifact']=resolve(row['artifact'],tid,key+'/'+str(i)+'/artifact');target.append(item)
        for rows,label in ((links,'link'),(routes,'route')):
            pairs=[(r['from'],r['to']) for r in rows]
            require(len(pairs)==len(set(pairs)),'duplicate mapped '+label+'; native protocol cannot distinguish collapsed interfaces')
        require(all(r['from']!=r['to'] for r in routes),'self route requires explicit local_handoffs')
        relay_ids=[r['artifact'] for r in relays]
        require(len(set(relay_ids))==len(relay_ids),'duplicate mapped relay metric')
        require(set(relay_ids)<=set(relay_members),'relay metric requires proven transport service')
        require(len({r['artifact'] for r in local})==len(local),'duplicate mapped local handoff')
        for route in routes:
            via=[]
            for path in route['paths']:
                nodes=path['via'];via.append(tuple(nodes))
                require(set(nodes)<=set(relay_ids),'route hop lacks proven relay metric')
                require(len(nodes)==len(set(nodes)) and not set(nodes)&{route['from'],route['to']},'route repeats endpoint or hop')
                require(('latency_s' in path)==(not nodes),'direct/local paths need latency; relayed paths derive relay time')
            require(len(via)==len(set(via)),'duplicate mapped route path')
        target=dict(task_id=tid,links=links,routing=dict(deepcopy(source['routing']),routes=routes),relay_metrics=relays)
        if 'local_handoffs' in source:target['local_handoffs']=local
        if 'declared_routes_only' in source:target['declared_routes_only']=source['declared_routes_only']
        tasks.append(target)
    result=dict(format_version=OUTPUT,rule=RULE,binding=dict(input_sha256=digest(document),context_sha256=digest(ctx)),
        tasks=tasks,endpoint_trace=trace,source_refs=deepcopy(document['source_refs']),scope='allowed declarations only; no execution or feasibility conclusion')
    result['result_sha256']=digest(result)
    return result

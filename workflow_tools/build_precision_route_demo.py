"""Prepare a 3/5-stage alternative-route simulation for the existing joint entry."""
from pathlib import Path
from copy import deepcopy
from itertools import permutations
import json, math
from task_flow.contracts import canonical_sha256, prepare_problem

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'task_flow/examples/precision_routes'
A='urn:precision-route-attributes:'
C='urn:precision-route-capability:'
REF=['precision-routes-simulation-v1']

def build():
    if DEST.exists() and any(DEST.iterdir()):raise ValueError('Input directory already exists; preserve the previous version.')
    old=json.loads((ROOT/'task_flow/examples/observatory_attribute/scene.json').read_text(encoding='utf-8'))
    q=lambda v,u:dict(value=v,unit=u)
    props={'detection_range':'demo-range','measurement_error':'1','max_tracks':'1','field_of_view':'degree',
           'processing_rate':'demo-info/s','review_channels':'1','response_latency':'s','command_channels':'1',
           'max_range':'demo-range','resonance':'1'}
    rules=[
        ('DirectLocator','InsightArtifact',[('detection_range','ge',60),('measurement_error','le',.01),('max_tracks','ge',4)],[C+'DirectLocate',C+'PreciseLocation']),
        ('WideSearcher','InsightArtifact',[('detection_range','ge',50),('max_tracks','ge',8)],[C+'CoarseSearch']),
        ('CuedLocator','InsightArtifact',[('detection_range','ge',30),('measurement_error','le',.02),('field_of_view','le',10)],[C+'CuedLocate',C+'PreciseLocation']),
        ('ReviewPlanner','CoordinationArtifact',[('processing_rate','ge',8),('review_channels','ge',2)],[C+'ReviewOrder']),
        ('CommandProcessor','CoordinationArtifact',[('command_channels','ge',4),('response_latency','le',2)],[C+'Dispatch']),
        ('EffectUnit','ManifestationArtifact',[('max_range','ge',40),('resonance','ge',5)],[C+'Execute'])]
    ttl=['@prefix a: <'+A+'> .','@prefix kw: <http://example.org/arcaneweb#> .',
         '@prefix owl: <http://www.w3.org/2002/07/owl#> .','@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .',
         '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .','a:Ontology a owl:Ontology ; owl:versionInfo "1.0" .']
    mappings=[]
    for field,unit in props.items():
        ttl.append(f'a:{field} a owl:DatatypeProperty .')
        # Role-inapplicable data are omitted rather than filled with fictitious zeroes.
        mappings.append(dict(id=field,kind='artifact',field=field,property=A+field,datatype='decimal',unit=unit,required=False,source_refs=REF))
    ttl.append('a:needs_precision a owl:DatatypeProperty .')
    mappings.append(dict(id='needs_precision',kind='task',field='needs_precision',property=A+'needs_precision',datatype='boolean',required=True,source_refs=REF))
    caps={cap:role for _,role,_,provided in rules for cap in provided}
    for cap,role in caps.items():ttl.append(f'<{cap}> a owl:NamedIndividual, kw:{role.replace("Artifact","Capability")} .')
    for cls,role,checks,provided in rules:
        restrictions=[f'kw:{role}']
        for field,op,v in checks:
            facet={'ge':'minInclusive','le':'maxInclusive'}[op]
            restrictions.append(f'[ a owl:Restriction ; owl:onProperty a:{field} ; owl:someValuesFrom [ a rdfs:Datatype ; owl:onDatatype xsd:decimal ; owl:withRestrictions ([ xsd:{facet} "{v}"^^xsd:decimal ]) ] ]')
        outputs=', '.join(f'[ a owl:Restriction ; owl:onProperty kw:hasCapability ; owl:hasValue <{cap}> ]'for cap in provided)
        ttl.append(f'a:{cls} a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf ('+' '.join(restrictions)+f') ] ; rdfs:subClassOf {outputs} .')
    ttl.append('a:FixedTarget a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (kw:Target [ a owl:Restriction ; owl:onProperty kw:targetType ; owl:hasValue "固定模拟目标"^^xsd:string ]) ] .')
    outputs=', '.join(f'[ a owl:Restriction ; owl:onProperty kw:requiresCapability ; owl:hasValue <{C+cap}> ]'for cap in ['PreciseLocation','Dispatch','Execute'])
    ttl.append('a:PrecisionMission a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (kw:ArcaneMission [ a owl:Restriction ; owl:onProperty kw:hasTarget ; owl:someValuesFrom a:FixedTarget ] [ a owl:Restriction ; owl:onProperty a:needs_precision ; owl:hasValue true ]) ] ; rdfs:subClassOf '+outputs+' .')

    scene=deepcopy(old)
    scene['scope']='Same task conditions and completion standard; direct precision versus coarse-search/cued-review routes. All performance and resource values are declared simulation assumptions.'
    scene['knowledge']=dict(ontology_files=['precision-routes.ttl'],fact_mappings_file='precision-routes.facts.json',source_refs=REF)
    scene['policies'].update(max_chain_combinations=10000,max_network_combinations=100000,max_network_search_nodes=100000)
    scene['task_rules']=[];scene['artifact_rules']=[];scene['resource_groups']=[]
    for i,t in enumerate(scene['tasks']):
        t['target']=['Precision-North','Precision-East','Precision-Core'][i]
        t['attributes'].update(target_type='固定模拟目标',pos_x=q([20,25,30][i],'demo-range'),pos_y=q([15,20,15][i],'demo-range'),needs_precision=True)
        for key in ['needs_analysis','needs_tune','needs_audit']:t['attributes'].pop(key,None)
        t['source_refs']=REF
    templates={a['id']:a for a in old['artifacts']}
    specs=[
        ('R-Direct','R-Survey',dict(detection_range=80,measurement_error=.005,max_tracks=4,field_of_view=45),4,.995,5,1),
        ('R-Search','R-Survey',dict(detection_range=70,measurement_error=.06,max_tracks=12,field_of_view=90),3,.99,1,2),
        ('R-Review','R-Review',dict(detection_range=40,measurement_error=.01,max_tracks=4,field_of_view=6),3,.995,1.5,2),
        ('D-Review','R-Dispatch',dict(processing_rate=12,review_channels=2,response_latency=1,command_channels=2),2,.995,.5,2),
        ('D-Command','R-Dispatch',dict(processing_rate=4,review_channels=1,response_latency=1,command_channels=4),1,.995,1,3),
        ('A-Fast','R-Seal-A',dict(max_range=60,resonance=10),2,.99,3,1),
        ('A-Balanced','R-Seal-A',dict(max_range=60,resonance=10),3,.985,2.5,1),
        ('A-Economy','R-Seal-A',dict(max_range=60,resonance=10),4,.98,2,1)]
    scene['artifacts']=[]
    for name,template,values,duration,accuracy,cost,capacity in specs:
        a=deepcopy(templates[template]);a['id']=name;a['source_refs']=REF
        attrs=a['attributes']
        for field in list(attrs):
            if field in props or field in ['analysis_error','calibration_resolution','inspection_channels','inspection_error']:attrs.pop(field)
        attrs.update({f:q(v,props[f])for f,v in values.items()})
        attrs.update(target_types=['固定模拟目标'],pos_x=q(0,'demo-range'),pos_y=q(0,'demo-range'),physical_id='physical-'+name)
        a['capacity']=capacity
        a['consumable']=a['role']=='manifestation';a['inventory']=1 if a['consumable'] else 0
        activity=next(iter(a['activity_metrics']))
        a['activity_metrics']={activity:dict(duration_s=duration,accuracy=accuracy,cost=q(cost,'demo-credit/use'))}
        scene['artifacts'].append(a)
    for cap in caps:
        cls,role,checks,_=next(rule for rule in rules if cap in rule[3])
        scene['artifact_rules'].append(dict(id='entailed-'+cap.rsplit(':',1)[-1],role={'InsightArtifact':'insight','CoordinationArtifact':'coordination','ManifestationArtifact':'manifestation'}[role],capability=cap,
            when=[dict(field='artifact.ontology_capabilities',op='contains',value=cap)],source_refs=REF,blocking_issue_ids=[]))
    scene['contexts']=[]
    for t in scene['tasks']:
        for a in scene['artifacts']:
            scene['contexts'].append(dict(task=t['id'],artifact=a['id'],attributes=dict(target_distance=q(round(math.hypot(t['attributes']['pos_x']['value'],t['attributes']['pos_y']['value']),6),'demo-range'),platform_altitude=q(50,'demo-height')),source_refs=REF,blocking_issue_ids=[]))
    scene['links']=[dict(**{'from':a['id'],'to':b['id']},communicates=True,controls=a['role']=='coordination'and b['role']=='manifestation',distance=q(0,'demo-range'),max_distance=q(60,'demo-range'),source_refs=REF,blocking_issue_ids=[])for a,b in permutations(scene['artifacts'],2)]

    fact=lambda name,obj:dict(predicate=name,args=[obj])
    test=lambda name,v:dict(test=dict(fact=fact(name,{'param':'target'}),op='eq',value=v))
    def activity(name,kind,required,pre,eff):
        return dict(id=name,version='1.0',type=kind,parameters={'target':'target'},applicable_when={'all':[]},preconditions={'all':[test(f,v)for f,v in pre]},effects=[dict(fact=fact(f,{'param':'target'}),set={'value':v})for f,v in eff],required_capabilities=[C+x for x in required],max_occurrences=1,source_refs=REF)
    activities=[
        activity('direct_locate','observe',['DirectLocate','PreciseLocation'],[('coarse',False),('precise',False)],[('precise',True)]),
        activity('coarse_search','observe',['CoarseSearch'],[('coarse',False),('precise',False)],[('coarse',True)]),
        activity('order_review','decide',['ReviewOrder'],[('coarse',True),('precise',False),('review_ordered',False)],[('review_ordered',True)]),
        activity('cued_review','observe',['CuedLocate','PreciseLocation'],[('coarse',True),('review_ordered',True),('precise',False)],[('precise',True)]),
        activity('decide','decide',['Dispatch'],[('precise',True),('decided',False)],[('decided',True)]),
        activity('execute','act',['Execute'],[('precise',True),('decided',True),('completed',False)],[('completed',True)])]
    entries=[dict(catalog_id='precision-routes-v1',activity_id=a['id'],activity_version='1.0',target_parameter='target',activity=a['type'],role={'observe':'insight','decide':'coordination','act':'manifestation'}[a['type']],min_level=.8,incoming_relation='control'if a['type']=='act'else'communication',source_refs=REF)for a in activities]
    mapping=dict(format_version='task-flow-design-1.0',mapping_id='precision-routes-v1',version='1.0',communication_model='directed',allow_nonadjacent_reuse=False,evaluation=deepcopy(json.loads((ROOT/'task_flow/examples/observatory_attribute/mapping.json').read_text())['evaluation']),entries=entries,source_refs=REF)
    DEST.mkdir(parents=True,exist_ok=True)
    save=lambda name,value:(DEST/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    jobs=[]
    for i,t in enumerate(scene['tasks'],1):
        facts=[dict(id=n,arguments=['target'],kind='mutable',type='boolean',source_refs=REF)for n in ['coarse','review_ordered','precise','decided','completed']]
        catalog=dict(format_version='task-flow-1.0',catalog_id='precision-routes-v1',version='1.0',objects={'target':[t['target']]},facts=facts,derived_rules=[],activities=activities,capabilities=[dict(uri=cap,mapping_status='unmapped',source_refs=REF)for cap in sorted(caps)],source_refs=REF)
        request=dict(format_version='task-flow-1.0',request_id='precision-'+str(i),catalog_id=catalog['catalog_id'],catalog_version='1.0',catalog_sha256=canonical_sha256(catalog),static_facts=[],initial_state=[dict(fact=fact(f['id'],t['target']),value=False)for f in facts],ontology_evidence=[],goal={'all':[dict(test=dict(fact=fact(f,t['target']),op='eq',value=True))for f in ['precise','decided','completed']]},required_activities=[],forbidden_conditions=[],activity_limits={},search=dict(mode='first_feasible',max_length=5,max_nodes=50000,timeout_ms=20000),source_refs=REF)
        prepare_problem(catalog,request)
        save(f'catalog-{i}.json',catalog);save(f'request-{i}.json',request)
        jobs.append(dict(task_id=t['id'],catalog_file=f'catalog-{i}.json',request_file=f'request-{i}.json'))
    save('scene.json',scene);save('mapping.json',mapping);save('jobs.json',dict(format_version='task-flow-design-jobs-1.0',jobs=jobs))
    save('capability-rule-reference.json',dict(origin='synthetic_assumption',member_rules=[dict(class_uri=A+cls,role=role,conditions=[dict(field=f,op=op,value=v,unit=props[f])for f,op,v in checks],capabilities=provided)for cls,role,checks,provided in rules]))
    from rdflib import Graph,RDF,RDFS,OWL,URIRef,Literal
    graph=Graph().parse(data='\n'.join(ttl),format='turtle')
    for kind in [OWL.Class,OWL.DatatypeProperty,OWL.NamedIndividual,OWL.Ontology]:
        for node in list(graph.subjects(RDF.type,kind)):
            if isinstance(node,URIRef):graph.add((node,RDFS.label,Literal(str(node).rsplit(':',1)[-1])))
    for name,content in [('precision-routes.ttl',graph.serialize(format='turtle')),('precision-routes.facts.json',json.dumps(dict(mappings=mappings),ensure_ascii=False,indent=2)+'\n')]:
        p=ROOT/'knowledge'/name
        if p.exists():raise ValueError('Knowledge file already exists')
        p.write_text(content,encoding='utf-8')
    print(DEST)

if __name__=='__main__':build()

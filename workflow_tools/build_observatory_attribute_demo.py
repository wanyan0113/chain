"""Prepare attribute-based simulation inputs; no alternative reasoning runtime."""
from copy import deepcopy
from pathlib import Path
import json, math
from task_flow.contracts import canonical_sha256, prepare_problem

ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'task_flow/examples/observatory_attribute'
R='urn:arcane-rift-demo:'
O='urn:observatory-semantic-demo:'
A='urn:observatory-attributes:'
REF=['observatory-attribute-simulation-v1']

def build(destination=DEST):
    if destination.exists():raise ValueError('choose a new data directory')
    destination.mkdir(parents=True)
    old=ROOT/'task_flow/examples/observatory_multistage'
    read=lambda name:json.loads((old/name).read_text(encoding='utf-8'))
    def save(name,x): (destination/name).write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    def q(v,u):return dict(value=v,unit=u)
    props={
        'detection_range':('decimal','demo-range'),'measurement_error':('decimal','1'),
        'max_tracks':('decimal','1'),'processing_rate':('decimal','demo-info/s'),
        'analysis_error':('decimal','1'),'response_latency':('decimal','s'),
        'command_channels':('decimal','1'),'calibration_resolution':('decimal','1'),
        'inspection_channels':('decimal','1'),'inspection_error':('decimal','1'),
        'max_range':('decimal','demo-range'),'resonance':('decimal','1')}
    capabilities=[(R+'WideSurvey','InsightCapability'),(R+'FineScan','InsightCapability'),
        (R+'ResonanceAnalysis','CoordinationCapability'),(R+'PrimaryChannel','CoordinationCapability'),
        (R+'BackupChannel','CoordinationCapability'),(R+'Dispatch','CoordinationCapability'),
        (O+'PhaseTune','CoordinationCapability'),(O+'SafetyAudit','CoordinationCapability'),(R+'Stabilize','ManifestationCapability')]
    # These are generic class rules, never classes named after member or target IDs.
    member_rules=[
        ('WideSensor','InsightArtifact',[('detection_range','ge',40),('max_tracks','ge',4)],[R+'WideSurvey']),
        ('PreciseSensor','InsightArtifact',[('detection_range','ge',20),('measurement_error','le',.02)],[R+'FineScan']),
        ('AnalysisProcessor','CoordinationArtifact',[('processing_rate','ge',10),('analysis_error','le',.05)],[R+'ResonanceAnalysis']),
        ('PrecisionProcessor','CoordinationArtifact',[('processing_rate','ge',10),('analysis_error','le',.02)],[R+'PrimaryChannel']),
        ('FastProcessor','CoordinationArtifact',[('processing_rate','ge',10),('response_latency','le',4)],[R+'BackupChannel']),
        ('CommandProcessor','CoordinationArtifact',[('command_channels','ge',2),('response_latency','le',2)],[R+'Dispatch']),
        ('CalibrationProcessor','CoordinationArtifact',[('calibration_resolution','le',.05)],[O+'PhaseTune']),
        ('InspectionProcessor','CoordinationArtifact',[('inspection_channels','ge',2),('inspection_error','le',.02)],[O+'SafetyAudit']),
        ('EffectUnit','ManifestationArtifact',[('max_range','ge',20),('resonance','ge',5)],[R+'Stabilize'])]
    ttl=['@prefix a: <'+A+'> .','@prefix kw: <http://example.org/arcaneweb#> .',
        '@prefix owl: <http://www.w3.org/2002/07/owl#> .','@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .',
        '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .','a:Ontology a owl:Ontology ; owl:versionInfo "1.0" .']
    for uri,role in capabilities:ttl.append(f'<{uri}> a owl:NamedIndividual, kw:{role} .')
    mappings=[]
    for field,(dtype,unit) in props.items():
        ttl.append(f'a:{field} a owl:DatatypeProperty .')
        mappings.append(dict(id=field,kind='artifact',field=field,property=A+field,datatype=dtype,unit=unit,required=True,source_refs=REF))
    for field in ['needs_analysis','needs_tune','needs_audit']:
        ttl.append(f'a:{field} a owl:DatatypeProperty .')
        mappings.append(dict(id=field,kind='task',field=field,property=A+field,datatype='boolean',required=True,source_refs=REF))
    for cls,role,checks,caps in member_rules:
        expressions=[f'kw:{role}']
        for field,op,v in checks:
            facet={'ge':'minInclusive','le':'maxInclusive'}[op]
            expressions.append(f'[ a owl:Restriction ; owl:onProperty a:{field} ; owl:someValuesFrom [ a rdfs:Datatype ; owl:onDatatype xsd:decimal ; owl:withRestrictions ([ xsd:{facet} "{v}"^^xsd:decimal ]) ] ]')
        req=', '.join(f'[ a owl:Restriction ; owl:onProperty kw:hasCapability ; owl:hasValue <{cap}> ]' for cap in caps)
        ttl.append(f'a:{cls} a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf ('+' '.join(expressions)+f') ] ; rdfs:subClassOf {req} .')
    ttl.append('a:RiftTarget a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (kw:Target [ a owl:Restriction ; owl:onProperty kw:targetType ; owl:hasValue "裂隙"^^xsd:string ]) ] .')
    base_caps=[R+'WideSurvey',R+'Dispatch',R+'Stabilize']
    ttl.append('a:StabilizationMission a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (kw:ArcaneMission [ a owl:Restriction ; owl:onProperty kw:hasTarget ; owl:someValuesFrom a:RiftTarget ]) ] ; rdfs:subClassOf '+', '.join(f'[ a owl:Restriction ; owl:onProperty kw:requiresCapability ; owl:hasValue <{cap}> ]' for cap in base_caps)+' .')
    for cls,field,cap in [('AnalysisMission','needs_analysis',R+'ResonanceAnalysis'),('CalibrationMission','needs_tune',O+'PhaseTune'),('InspectionMission','needs_audit',O+'SafetyAudit')]:
        ttl.append(f'a:{cls} a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (a:StabilizationMission [ a owl:Restriction ; owl:onProperty a:{field} ; owl:hasValue true ]) ] ; rdfs:subClassOf [ a owl:Restriction ; owl:onProperty kw:requiresCapability ; owl:hasValue <{cap}> ] .')
    scene=read('scene.json');scene['scope']='Attribute-based observatory simulation: task and member data enter real HermiT; old named unit classes are not loaded.'
    scene['knowledge']=dict(ontology_files=['observatory-attributes.ttl'],fact_mappings_file='observatory-attributes.facts.json',source_refs=REF)
    scene['task_rules']=[];scene['artifact_rules']=[]
    positions={a['id']:(5+i*2,5+(i%3)*2) for i,a in enumerate(scene['artifacts'])}
    positions.update({'R-Survey':(0,0),'R-Review':(10,0)})
    for i,task in enumerate(scene['tasks']):
        task['attributes'].update(target_type='裂隙',pos_x=q([20,30,42][i],'demo-range'),pos_y=q([15,20,25][i],'demo-range'),
            needs_analysis=True,needs_tune=i==2,needs_audit=i>0)
        task['source_refs']=REF
    roles={}
    for m in scene['artifacts']:
        kind=next(iter(m['activity_metrics']))
        role={'observe':'insight','decide':'coordination','act':'manifestation'}[kind];roles[m['id']]=role
        m.pop('ontology_types',None);m['role']=role;m['source_refs']=REF
        attrs=m['attributes'];attrs.pop('supported_functions',None);attrs['target_types']=['裂隙']
        defaults=dict(detection_range=0,measurement_error=1,max_tracks=1,processing_rate=0,analysis_error=1,
            response_latency=10,command_channels=0,calibration_resolution=1,inspection_channels=0,inspection_error=1,max_range=0,resonance=0)
        for f,v in defaults.items():
            if f not in attrs:attrs[f]=q(v,props[f][1])
        attrs.update(pos_x=q(positions[m['id']][0],'demo-range'),pos_y=q(positions[m['id']][1],'demo-range'),platform_height=q(50,'demo-height'))
        if kind=='observe':attrs['measurement_error']=q(.04 if m['id']=='R-Survey' else .01,'1')
        if m['id']=='R-Review':m['activity_metrics']['observe']['accuracy']=.995
        if m['id']=='R-Analysis':
            attrs.update(processing_rate=q(20,'demo-info/s'),analysis_error=q(.01,'1'),response_latency=q(8,'s'))
            m['activity_metrics']['decide']['accuracy']=.995
        if m['id']=='R-Analysis-Backup':attrs.update(processing_rate=q(12,'demo-info/s'),analysis_error=q(.04,'1'),response_latency=q(3,'s'))
        if m['id']=='R-Dispatch':attrs.update(command_channels=q(4,'1'),response_latency=q(1,'s'))
        if m['id']=='O-Phase-Tuner':attrs['calibration_resolution']=q(.01,'1')
        if m['id']=='O-Safety-Auditor':attrs.update(inspection_channels=q(2,'1'),inspection_error=q(.01,'1'))
        if kind=='act':attrs['max_range']=q({'R-Seal-A':30,'R-Seal-B':40,'R-Seal-C':65,'R-Seal-D':80}[m['id']],'demo-range')
    scene['contexts']=[]
    for task in scene['tasks']:
        for m in scene['artifacts']:
            x,y=positions[m['id']];ta=task['attributes']
            scene['contexts'].append(dict(task=task['id'],artifact=m['id'],attributes=dict(
                target_distance=q(round(math.hypot(ta['pos_x']['value']-x,ta['pos_y']['value']-y),6),'demo-range'),
                platform_altitude=q(50,'demo-height')),source_refs=REF,blocking_issue_ids=[]))
    for cap,role in capabilities:
        tests=next(checks for _,_,checks,provided in member_rules if cap in provided)
        scene['artifact_rules'].append(dict(id='entailed-'+cap.split(':')[-1],role={'InsightCapability':'insight','CoordinationCapability':'coordination','ManifestationCapability':'manifestation'}[role],
            capability=cap,when=[dict(field='artifact.'+f,op=op,value=q(v,props[f][1])) for f,op,v in tests]+[dict(field='artifact.ontology_capabilities',op='contains',value=cap)],source_refs=REF,blocking_issue_ids=[]))
    for link in scene['links']:
        x,y=positions[link['from']];xx,yy=positions[link['to']]
        link['distance']=q(round(math.hypot(x-xx,y-yy),6),'demo-range');link['max_distance']=q(60,'demo-range');link['source_refs']=REF
        link['controls']=roles[link['from']]=='coordination' and roles[link['to']]=='manifestation'
    for i in range(1,4):
        catalog=read(f'catalog-{i}.json');catalog['catalog_id']='observatory-attribute-v1';catalog['source_refs']=REF
        for a in catalog['activities']:a['source_refs']=REF
        request=read(f'request-{i}.json');request['catalog_id']=catalog['catalog_id'];request['catalog_sha256']=canonical_sha256(catalog);request['source_refs']=REF
        prepare_problem(catalog,request);save(f'catalog-{i}.json',catalog);save(f'request-{i}.json',request)
    mapping=read('mapping.json');mapping.update(mapping_id='observatory-attribute-v1',source_refs=REF)
    for e in mapping['entries']:e['catalog_id']='observatory-attribute-v1';e['source_refs']=REF
    save('scene.json',scene);save('mapping.json',mapping);save('jobs.json',read('jobs.json'))
    save('capability-rule-reference.json',dict(origin='synthetic_assumption',member_rules=[dict(class_uri=A+cls,role=role,conditions=[dict(field=f,op=op,value=v,unit=props[f][1]) for f,op,v in checks],capabilities=caps)for cls,role,checks,caps in member_rules]))
    knowledge=ROOT/'knowledge/observatory-attributes.ttl';facts=ROOT/'knowledge/observatory-attributes.facts.json'
    if knowledge.exists()or facts.exists():raise ValueError('knowledge output already exists')
    from rdflib import Graph, RDF, RDFS, OWL, URIRef, Literal
    graph=Graph().parse(data='\n\n'.join(ttl),format='turtle')
    for kind in [OWL.Class,OWL.DatatypeProperty,OWL.NamedIndividual,OWL.Ontology]:
        for node in list(graph.subjects(RDF.type,kind)):
            if isinstance(node,URIRef) and not list(graph.objects(node,RDFS.label)):
                graph.add((node,RDFS.label,Literal(str(node).rsplit(':',1)[-1])))
    knowledge.write_text(graph.serialize(format='turtle'),encoding='utf-8');facts.write_text(json.dumps(dict(mappings=mappings),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(destination)

if __name__=='__main__':build()

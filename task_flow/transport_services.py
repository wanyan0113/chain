"""Versioned entailed service-type rules; transport is not decision capability."""
from copy import deepcopy
from rdflib import RDF,OWL,URIRef
from fdna.structure import digest
from design.knowledge import knowledge_context
from design.capability_identity import load_capability_ontology
from design.vocabulary import KW,ARTIFACT_TYPES
from .physical_candidates import physical_scene
from .contracts import require

RESERVED={'physical_id','source_component_id','physical_proven_capabilities','physical_service_type','service_scope','role','ontology_types'}


def validate_rules(raw,rules):
    require(isinstance(rules,list),'transport service rules must be a list')
    ids=set()
    with knowledge_context(physical_scene(raw)):
        graph=load_capability_ontology()
        for rule in rules:
            require(isinstance(rule,dict) and {'id','entailed_type','scope','attribute_fields','source_refs'}<=set(rule)<= {'id','entailed_type','scope','attribute_fields','source_refs','enabled_field'},'invalid transport service rule')
            require(type(rule['id']) is str and rule['id'] and rule['id'] not in ids,'duplicate/invalid service rule identity');ids.add(rule['id'])
            require(type(rule['scope']) is str and rule['scope'] and rule['scope'] not in ARTIFACT_TYPES,'transport service scope must be distinct from activity roles')
            uri=rule['entailed_type']
            require(type(uri) is str and (URIRef(uri),RDF.type,OWL.Class) in graph
                and uri not in {str(KW.Artifact),str(OWL.Thing),str(OWL.NamedIndividual),*map(str,ARTIFACT_TYPES.values())},'service proof must use a declared non-generic class')
            require(isinstance(rule['attribute_fields'],dict) and not RESERVED.intersection(rule['attribute_fields'])
                and all(type(k) is str and k and type(v) is str and v for k,v in rule['attribute_fields'].items()),'invalid service attribute projection')
            require(isinstance(rule['source_refs'],list) and rule['source_refs'] and all(type(r) is str and r for r in rule['source_refs']),'service rule source missing')
            require('enabled_field' not in rule or type(rule['enabled_field']) is str and rule['enabled_field'],'invalid service enablement field')


def service_id(physical,rule):return 'service-candidate-'+digest([physical,rule['scope'],rule['id']])[:24]


def generate(raw,evidence,rules):
    require(evidence['input_snapshot']==raw,'transport evidence input mismatch')
    validate_rules(raw,rules)
    artifacts=[];bindings={};trace=[];seen=set()
    for unit in raw['equipment']:
        from design.owl_scene import scene_uri
        subject=str(scene_uri('artifact',unit['id']))
        types=set(evidence['owl_reasoning']['types'].get(subject,[]))
        for rule in rules:
            if rule['entailed_type'] not in types:continue
            pair=unit['id'],rule['scope'];require(pair not in seen,'ambiguous entailed transport service rule');seen.add(pair)
            attrs=deepcopy(unit['attributes'])
            require(all(field in attrs for field in rule['attribute_fields'].values()),'proven transport service lacks declared attributes')
            for key,field in rule['attribute_fields'].items():attrs[key]=deepcopy(unit['attributes'][field])
            enabled=True
            if 'enabled_field' in rule:
                enabled=unit['attributes'].get(rule['enabled_field']);require(type(enabled) is bool,'transport enablement is unknown')
            name=service_id(unit['id'],rule)
            attrs.update(physical_id=unit['id'],source_component_id=name,physical_proven_capabilities=[],
                physical_service_type=rule['entailed_type'],service_scope=rule['scope'])
            a=deepcopy(unit);a.update(id=name,role='coordination',ontology_types=[str(KW.CoordinationArtifact)],
                attributes=attrs,metrics=None,available=unit['available'] and enabled)
            artifacts.append(a);bindings[name]=dict(physical_id=unit['id'],scope=rule['scope'])
            trace.append(dict(member_id=name,physical_id=unit['id'],scope=rule['scope'],rule_id=rule['id'],
                entailed_type=rule['entailed_type'],source_refs=deepcopy(rule['source_refs']),evidence_sha256=evidence['result_sha256']))
    return artifacts,bindings,trace


def verify(raw,evidence,rules,artifacts,bindings,trace):
    """Independent rule/type scan; never call generate or service_id."""
    require(evidence['input_snapshot']==raw,'independent transport input mismatch')
    validate_rules(raw,rules)
    from design.owl_scene import scene_uri
    expected=[];identity={};proofs=[];seen=[]
    for equipment in raw['equipment']:
        for rule in rules:
            if rule['entailed_type'] not in evidence['owl_reasoning']['types'].get(str(scene_uri('artifact',equipment['id'])),[]):continue
            pair=(equipment['id'],rule['scope']);require(pair not in seen,'independent service rule ambiguity');seen.append(pair)
            name='service-candidate-'+digest([equipment['id'],rule['scope'],rule['id']])[:24]
            projected=deepcopy(equipment['attributes'])
            for target,source in rule['attribute_fields'].items():
                require(source in equipment['attributes'],'independent missing service attribute');projected[target]=deepcopy(equipment['attributes'][source])
            enabled=equipment['attributes'].get(rule['enabled_field']) if 'enabled_field' in rule else True
            require(type(enabled) is bool,'independent unknown service enablement')
            projected.update(physical_id=equipment['id'],source_component_id=name,physical_proven_capabilities=[],
                physical_service_type=rule['entailed_type'],service_scope=rule['scope'])
            row=deepcopy(equipment);row.update(id=name,role='coordination',ontology_types=[str(KW.CoordinationArtifact)],
                attributes=projected,metrics=None,available=equipment['available'] and enabled)
            expected.append(row);identity[name]=dict(physical_id=equipment['id'],scope=rule['scope'])
            proofs.append(dict(member_id=name,physical_id=equipment['id'],scope=rule['scope'],rule_id=rule['id'],
                entailed_type=rule['entailed_type'],source_refs=rule['source_refs'],evidence_sha256=evidence['result_sha256']))
    require(artifacts==expected and bindings==identity and trace==proofs,'transport service proof/resource projection mismatch')
    return dict(status='passed',services=len(expected),scope='entailed transport service only; no task decision capability')

"""Present frozen OWL axioms and actual entailments; never replace the reasoner."""
import json
from rdflib import Graph, RDF, RDFS, OWL, URIRef, Literal
from rdflib.collection import Collection
from rdflib.namespace import XSD
from design.owl_scene import scene_uri

KW='http://example.org/arcaneweb#'


def trace(knowledge, owl, scene):
    graph=Graph(); fields={}
    for file in knowledge.get('files',[]):
        if file['path'].endswith('.ttl'):
            graph.parse(data=file['content'],format='turtle')
        elif file['path'].endswith('.json'):
            doc=json.loads(file['content'])
            if isinstance(doc,dict):
                for row in doc.get('mappings',[]):
                    fields[row['property']]=dict(field=row['field'],kind=row['kind'],unit=row.get('unit'))
    def conditions(cls):
        rows=[]
        for equivalent in graph.objects(cls,OWL.equivalentClass):
            head=graph.value(equivalent,OWL.intersectionOf)
            if head is None:continue
            for part in Collection(graph,head):
                prop=graph.value(part,OWL.onProperty)
                if prop is None or str(prop) not in fields:continue
                mapping=fields[str(prop)]
                value=graph.value(part,OWL.hasValue)
                if isinstance(value,Literal):rows.append(dict(mapping,op='eq',expected=value.toPython()))
                datatype=graph.value(part,OWL.someValuesFrom)
                facets=graph.value(datatype,OWL.withRestrictions) if datatype is not None else None
                if facets is not None:
                    for facet in Collection(graph,facets):
                        for predicate,op in [(XSD.minInclusive,'ge'),(XSD.maxInclusive,'le'),(XSD.minExclusive,'gt'),(XSD.maxExclusive,'lt')]:
                            number=graph.value(facet,predicate)
                            if number is not None:rows.append(dict(mapping,op=op,expected=float(number)))
        return rows
    rules=[]
    for cls,restriction in graph.subject_objects(RDFS.subClassOf):
        prop=graph.value(restriction,OWL.onProperty)
        if str(prop) not in (KW+'hasCapability',KW+'requiresCapability'):continue
        cap=graph.value(restriction,OWL.hasValue)
        if not isinstance(cls,URIRef)or not isinstance(cap,URIRef):continue
        rules.append(dict(class_uri=str(cls),capability=str(cap),relation=str(prop),conditions=conditions(cls)))
    def explain(owner,kind):
        uri=str(scene_uri(kind,owner['id']));types=set(owl.get('types',{}).get(uri,[]))
        relation=KW+('hasCapability' if kind=='artifact' else 'requiresCapability')
        caps=sorted({f[2]for f in owl.get('facts',[])if f[0]==uri and f[1]==relation})
        matched=[]; evaluated=[]
        for r in rules:
            if r['relation']!=relation:continue
            checks=[dict(c,actual=owner['attributes'].get(c['field'])) for c in r['conditions']]
            row=dict(r,conditions=checks,basis='actual_HermiT_classification',
                entailed=r['class_uri'] in types,
                evidence_scope='mapped_attribute_axiom' if checks else 'class_axiom_or_target_relation')
            if row['entailed']:matched.append(row)
            # Show relevant non-entailed rules too, so removed capabilities have
            # an inspectable current input. Classification still comes from OWL.
            if row['entailed'] or checks and all(c['actual'] is not None for c in checks):evaluated.append(row)
        return dict(capabilities=caps,classes=sorted(types),rules=matched,evaluated_rules=evaluated)
    return dict(engine=owl.get('engine','HermiT'),status=owl.get('status'),
        members={a['id']:explain(a,'artifact')for a in scene['artifacts']},
        tasks={t['id']:explain(t,'task')for t in scene['tasks']})

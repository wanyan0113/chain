"""Observer transparency and truthful nesting of phase-2B instrumentation."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from rdflib import Graph,URIRef,RDF,Literal
from rdflib.namespace import OWL,RDFS
from adapters.owl_infer import infer_owl,worker
from workflow_tools.owl_profile_worker import Timings
from workflow_tools.benchmark_joint import ROOT,save


class OwlProfileTests(unittest.TestCase):
    def test_data_property_domain_and_object_facts_match_full_reasoner(self):
        import subprocess
        graph = Graph()
        member, peer, value, role, link, parent = [
            URIRef('urn:profile:' + key) for key in ('member', 'peer', 'value', 'role', 'link', 'parent')
        ]
        for triple in [
            (member, RDF.type, OWL.NamedIndividual), (peer, RDF.type, OWL.NamedIndividual),
            (value, RDF.type, OWL.DatatypeProperty), (role, RDF.type, OWL.Class),
            (value, RDFS.domain, role), (member, value, Literal(3)),
            (link, RDF.type, OWL.ObjectProperty), (parent, RDF.type, OWL.ObjectProperty),
            (link, RDFS.subPropertyOf, parent), (member, link, peer)
        ]:
            graph.add(triple)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            graph.serialize(path/'input.rdf', format='xml')
            save(path/'query.json', dict(subjects=[str(member)], predicates=[str(link), str(parent)]))
            def full_scene(world, engine):
                engine.sync_reasoner(world, infer_property_values=True, debug=0)
            with patch('adapters.owl_infer._sync_scene', full_scene):
                baseline = worker(path)
            with patch.object(subprocess, 'check_output', wraps=subprocess.check_output) as calls:
                result = worker(path)
            java = next(call.args[0] for call in calls.call_args_list if '-cp' in call.args[0])
            self.assertNotIn('-D', java)
        self.assertEqual(result, baseline)
        self.assertEqual(result['status'], 'passed')
        self.assertIn(str(role), result['types'][str(member)])
        self.assertIn(tuple(map(str, (member, link, peer))), result['facts'])

    def test_scene_only_skips_explicit_data_hierarchy_for_known_command(self):
        import subprocess
        from adapters.owl_infer import _sync_scene

        original = ['java', '-Xmx2000M', '-cp', 'hermit', 'org.semanticweb.HermiT.cli.CommandLine',
                    '-c', '-O', '-D', '-I', 'file:///scene.owl', '-Y']
        other = ['java', '-D', 'example']

        class Engine:
            @staticmethod
            def sync_reasoner(world, *, infer_property_values, debug):
                if infer_property_values:
                    subprocess.check_output(original, stderr=subprocess.STDOUT)
                subprocess.check_output(other)

        with patch.object(subprocess, 'check_output') as capture:
            _sync_scene(object(), Engine)
            self.assertIs(subprocess.check_output, capture)
            self.assertEqual(capture.call_args_list[0].args[0], [v for v in original if v != '-D'])
            self.assertEqual(capture.call_args_list[0].kwargs, {'stderr': subprocess.STDOUT})
            self.assertEqual(capture.call_args_list[1].args[0], other)
            self.assertIn('-D', original)

    def test_timer_nested_events_and_failure_keep_stack_balanced(self):
        t=Timings()
        def inner():raise ValueError('probe')
        def outer():return t.wrap('inner',inner)()
        with self.assertRaises(ValueError):t.wrap('outer',outer)()
        self.assertEqual(t.stack,[])
        self.assertGreaterEqual(t.values['outer'][0],t.values['inner'][0])

    def test_real_adapter_observer_does_not_change_entailments_or_result_schema(self):
        g=Graph();a,b,s=map(URIRef,('urn:profile:A','urn:profile:B','urn:profile:s'))
        for triple in [(a,RDF.type,OWL.Class),(b,RDF.type,OWL.Class),(a,RDFS.subClassOf,b),
                       (s,RDF.type,OWL.NamedIndividual),(s,RDF.type,a)]:g.add(triple)
        plain=infer_owl(g,[str(s)],[]);t=Timings();observed=infer_owl(g,[str(s)],[],observer=t)
        self.assertEqual(plain['status'],'passed');self.assertEqual(plain,observed)
        self.assertNotIn('timings',observed)
        self.assertIn('adapter_input_serialization',t.values)
        self.assertIn('python_worker_launch_and_wait',t.values)
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as directory:
            path=Path(directory);g.serialize(path/'input.rdf',format='xml')
            save(path/'query.json',dict(subjects=[str(s)],predicates=[]));child=Timings()
            result=worker(path,observer=child)
        self.assertEqual(result,plain)
        self.assertIn('python_ontology_load',child.values)
        self.assertIn('python_query_and_result_conversion',child.values)
        self.assertEqual(child.stack,[])


if __name__=='__main__':unittest.main()

"""Presentation data must preserve actual source inputs and selection semantics."""
from copy import deepcopy
from pathlib import Path
import unittest
import shutil
import subprocess
from unittest.mock import patch

from excel_entry import experiment_lab as lab
import tests.test_primary_standby as fixture


class ExperimentLabTests(unittest.TestCase):
    def test_every_original_multirole_member_disables_and_fails_as_one_member(self):
        from task_flow.failure_recovery import _failed
        source=lab.read(lab.PRIMARY/'network_n15_t3_seed770000.json')
        scene=lab.read(lab.PRIMARY/'declared_work_inputs/scene.json')
        self.assertEqual(sum(len(u['nodes'])>1 for u in source['units']),6)
        for unit in source['units']:
            expected=set(unit['nodes'].values())
            for identifier in expected:
                with self.subTest(uid=unit['uid'],role=identifier):
                    self.assertEqual(set(lab.validate(dict(mode='primary',disabled=[identifier]))['disabled']),expected)
                    self.assertEqual(_failed(scene,dict(failed_artifacts=[identifier])),expected)

    def test_planning_source_exposes_targets_and_inferred_member_roles(self):
        result=lab.baseline('planning')
        self.assertEqual([len(c['stages']) for c in result['selected']],[4,5,6])
        self.assertEqual(len(result['members']),11)
        self.assertTrue(all(m['role'] in ('insight','coordination','manifestation') for m in result['members']))
        self.assertEqual(result['tasks'][0]['target'],'North-Rift')
        self.assertEqual(result['tasks'][0]['attributes']['target_type'],'裂隙')
        self.assertEqual(len(result['candidates']),38)
        member=next(m for m in result['members']if m['id']=='R-Survey')
        self.assertTrue(member['reasoning']['rules'][0]['conditions'])
        self.assertTrue(any(c['replacement_conflicts'] for c in result['candidates']))

    def test_primary_summary_preserves_input_metrics_without_inventing_availability(self):
        source,names=fixture.primary_source()
        source.update(analyses=[],feasible_networks=[])
        normal=fixture.optimize(source)
        before=deepcopy(normal)
        result=lab.summarize(normal,'primary','synthetic boundary')
        self.assertEqual(normal,before)
        member=next(m for m in result['members'] if m['id']==names['x'])
        self.assertEqual(member['role'],'manifestation')
        self.assertEqual(member['execution_metrics'][0]['accuracy'],.99)
        self.assertTrue(member['available'])
        self.assertEqual(member['capacity'],1)

    def test_parameters_reject_unknown_fields_paths_and_nonfinite_values(self):
        for payload in [{'mode':[]},{'mode':'planning','path':'secret'},
                        {'mode':'planning','conditions':{'T1':{'needs_analysis':1}}},
                        {'mode':'recovery','failed':['A68'],'normal_job':'../x'},
                        {'mode':'planning','member_changes':{'R-Survey':{'hasCapability':True}}},
                        {'mode':'primary','weights':dict(time=float('nan'),accuracy=.3,cost=.4)}]:
            with self.subTest(payload=payload),self.assertRaises(ValueError):lab.validate(payload)

    def test_attribute_inputs_do_not_assert_member_capabilities_or_specialized_types(self):
        from design.knowledge import knowledge_context
        from design.capability_identity import load_capability_ontology
        from design.owl_scene import build_scene_graph
        from rdflib import URIRef
        scene=lab.read(lab.MULTI/'scene.json')
        self.assertTrue(all('ontology_types'not in a and 'supported_functions'not in a['attributes']for a in scene['artifacts']))
        with knowledge_context(scene):
            graph,subjects=build_scene_graph(scene,load_capability_ontology())
            for uri,row in subjects.items():
                if row['kind']=='artifact':
                    self.assertFalse(list(graph.objects(URIRef(uri),URIRef('http://example.org/arcaneweb#hasCapability'))))

    @unittest.skipUnless(shutil.which('java'),'Java needed for actual OWL counterfactual')
    def test_actual_owl_changes_capabilities_when_properties_change(self):
        from design.knowledge import knowledge_context
        from design.capability_identity import load_capability_ontology
        from design.owl_scene import reason_scene,scene_uri
        scene=lab.read(lab.MULTI/'scene.json')
        next(a for a in scene['artifacts']if a['id']=='R-Survey')['attributes']['detection_range']['value']=10
        next(a for a in scene['artifacts']if a['id']=='R-Analysis')['attributes']['analysis_error']['value']=.2
        scene['tasks'][0]['attributes']['needs_analysis']=False
        with knowledge_context(scene):owl=reason_scene(scene,load_capability_ontology())
        facts={tuple(f)for f in owl['facts']};kw='http://example.org/arcaneweb#';r='urn:arcane-rift-demo:'
        self.assertNotIn((str(scene_uri('artifact','R-Survey')),kw+'hasCapability',r+'WideSurvey'),facts)
        self.assertNotIn((str(scene_uri('artifact','R-Analysis')),kw+'hasCapability',r+'ResonanceAnalysis'),facts)
        self.assertNotIn((str(scene_uri('task','T1')),kw+'requiresCapability',r+'ResonanceAnalysis'),facts)
        self.assertIn((str(scene_uri('artifact','R-Analysis-Backup')),kw+'hasCapability',r+'ResonanceAnalysis'),facts)
        from excel_entry.reasoning_trace import trace
        # Use frozen archive knowledge with actual counterfactual OWL results.
        from zipfile import ZipFile
        import json
        with ZipFile(lab.ARCHIVE) as archive:
            report=json.loads(archive.read(next(n for n in archive.namelist() if n.endswith('report.json') and 'joint' in n)))
        member=trace(report['base_knowledge_snapshot'],owl,scene)['members']['R-Analysis']
        rules=[x for x in member['evaluated_rules'] if x['class_uri'].endswith(('AnalysisProcessor','PrecisionProcessor'))]
        self.assertEqual(len(rules),2)
        self.assertTrue(all(not x['entailed'] for x in rules))
        self.assertTrue(all(next(c['actual']['value'] for c in x['conditions'] if c['field']=='analysis_error')==.2 for x in rules))

    def test_page_and_guide_routes_are_fixed_and_reachable(self):
        for route in ['/experiment-lab','/experiment-lab/lab.js','/experiment-lab/graph.js','/experiment-lab/lab.css','/experiment-lab/guide']:
            status,content,_=lab.get(route)
            self.assertEqual(status,200)
            self.assertTrue(content)
        self.assertEqual(lab.get('/experiment-lab/../../anything')[0],404)
        page=lab.get('/experiment-lab')[1].decode()
        self.assertIn('任务与目标信息',page)
        self.assertIn('可用成员与资源池',page)
        self.assertIn('wt-number',page)
        self.assertIn('graph-view',page)

    @unittest.skipUnless(shutil.which('node'),'Node.js needed for graph tests')
    def test_graph_edges_represent_only_actual_relations(self):
        result=subprocess.run(['node',str(lab.ROOT/'tests/test_experiment_graph.cjs')],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)


if __name__=='__main__':unittest.main()

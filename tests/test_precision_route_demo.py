"""Regression for genuine alternative lengths and presentation/source separation."""
from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile
import json,shutil,unittest
from excel_entry import experiment_lab as lab

def report(name='full-run.zip'):
    with ZipFile(lab.PRECISION_ARCHIVE.with_name(name))as z:return json.loads(z.read('joint_report.json'))

class PrecisionRouteTests(unittest.TestCase):
    def test_same_task_has_two_lengths_and_joint_selection_differs_from_local_choices(self):
        raw=report();before=deepcopy(raw);result=lab.summarize(raw,'planning','precision regression')
        self.assertEqual(raw,before)
        self.assertEqual(result['scenario'],'precision')
        self.assertEqual(len(result['members']),8)
        self.assertEqual([t['candidate_stage_counts']for t in result['tasks']],[[3,5]]*3)
        self.assertEqual([t['flow_count']for t in result['tasks']],[2]*3)
        self.assertEqual([len(c['stages'])for c in result['selected']],[5,5,3])
        for task in result['tasks']:
            best=max((c for c in result['candidates']if c['task']==task['id']),key=lambda c:c['score'])
            self.assertEqual(len(best['stages']),3)
            self.assertEqual(best['stages'][0]['activity_id'],'direct_locate')
            chosen=next(c for c in result['selected']if c['task']==task['id'])
            if len(chosen['stages'])==5:self.assertTrue(best['replacement_conflicts'])
        self.assertEqual(result['cost_display']['scale'],1000)
        self.assertEqual(result['network']['cost_per_execution'],21.5)
        self.assertEqual(result['verification']['status'],'passed')

    def test_capacity_counterfactual_keeps_task_goals_and_activity_rules(self):
        one=report();three=report('capacity3-run.zip')
        self.assertEqual(one['input_snapshot']['jobs'],three['input_snapshot']['jobs'])
        self.assertEqual(one['input_snapshot']['scene']['tasks'],three['input_snapshot']['scene']['tasks'])
        a=deepcopy(one['input_snapshot']['scene']);b=deepcopy(three['input_snapshot']['scene'])
        next(m for m in a['artifacts']if m['id']=='R-Direct')['capacity']=3
        self.assertEqual(a,b)
        self.assertEqual([len(three['candidates'][c]['chain']['plan']['steps'])for c in three['selected_candidate_ids']],[3,3,3])
        self.assertEqual(three['design_report']['network']['makespan_s'],9)
        self.assertEqual(three['verification']['status'],'passed')

    def test_ui_parameters_cannot_silently_change_fixed_precision_goal(self):
        result=lab.validate(dict(mode='planning',scenario='precision',capacity_changes={'R-Direct':3}))
        self.assertEqual(result['capacity_changes'],{'R-Direct':3})
        for extra in [dict(scenario='unknown'),dict(capacity_changes={'R-Direct':True}),
                      dict(capacity_changes={'R-Direct':0}),dict(disabled=['not-a-member']),
                      dict(conditions={'T1':{'needs_analysis':False}}),
                      dict(member_changes={'A-Fast':{'measurement_error':.2}})]:
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                lab.validate(dict(mode='planning',scenario='precision')|extra)

    @unittest.skipUnless(shutil.which('java'),'Java required for actual property reasoning')
    def test_direct_capability_disappears_when_error_exceeds_threshold(self):
        from design.knowledge import knowledge_context
        from design.capability_identity import load_capability_ontology
        from design.owl_scene import reason_scene,scene_uri
        scene=lab.read(lab.PRECISION/'scene.json')
        self.assertTrue(all('ontology_types'not in m and 'supported_functions'not in m['attributes']for m in scene['artifacts']))
        next(m for m in scene['artifacts']if m['id']=='R-Direct')['attributes']['measurement_error']['value']=.03
        with knowledge_context(scene):owl=reason_scene(scene,load_capability_ontology())
        facts={tuple(f)for f in owl['facts']};kw='http://example.org/arcaneweb#'
        self.assertNotIn((str(scene_uri('artifact','R-Direct')),kw+'hasCapability','urn:precision-route-capability:DirectLocate'),facts)
        self.assertIn((str(scene_uri('artifact','R-Review')),kw+'hasCapability','urn:precision-route-capability:CuedLocate'),facts)

if __name__=='__main__':unittest.main()

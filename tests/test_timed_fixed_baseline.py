import unittest
from copy import deepcopy
from unittest.mock import patch

from fdna.model import ModelError
from fdna.timed_fixed_baseline import build,verify


def source(at=17):
    candidates={};raw={};artifacts=[]
    for task in ('T1','T2'):
        members=[task+'R',task+'D',task+'A']
        for n in members:artifacts.append(dict(id=n,attributes={'physical_id':n},consumable=False))
        candidates[task]=dict(candidate_id=task,task=task,plan=dict(steps=[dict(members=[n],role=role,required_capabilities=[role]) for n,role in zip(members,['insight','coordination','manifestation'])]),
            execution=dict(schedule=[dict(start_s=a,end_s=b) for a,b in [(0,8),(8,12),(18,25)]],messages=[]))
        raw[task]=dict(stages=[dict(cost=1,accuracy=1) for _ in members])
    normal=dict(search_scene=dict(artifacts=artifacts,dependencies=[]),source_report=dict(candidates=candidates),selected_candidate_ids=['T1','T2'],raw_metrics=raw)
    return dict(input_snapshot=dict(normal_report=normal,event=dict(observed_at_s=at,failed_artifacts=['T1D'])),
                expanded_failed_artifacts=['T1D'],effective_policy=dict(weights={'time':.5,'cost':.5}),ranked_plans=[])


class FixedBaselineTest(unittest.TestCase):
    def setUp(self):
        self.audit=patch('fdna.timed_fixed_baseline.verify_failure_recovery',return_value={'status':'passed'})
        self.audit.start();self.addCleanup(self.audit.stop)

    def test_completed_failed_sender_is_rolled_back(self):
        r=build(source())
        self.assertEqual(r['unable_to_complete_tasks'],['T1'])
        self.assertEqual(r['tasks']['T1']['retained_prefix'],1)
        self.assertEqual(r['tasks']['T1']['completed_before_event'],2)
        self.assertIsNone(r['weighted_effectiveness']);self.assertIsNone(r['recovery_gain'])
        self.assertEqual(verify(source(),r)['status'],'passed')

    def test_finished_task_is_not_retroactively_destroyed(self):
        r=build(source(26))
        self.assertEqual(r['unable_to_complete_tasks'],[])
        self.assertEqual(r['completed_tasks'],['T1','T2'])

    def test_dependency_blocking_and_completed_exception(self):
        s=source();s['input_snapshot']['normal_report']['search_scene']['dependencies']=[dict(before='T1',after='T2')]
        self.assertEqual(build(s)['unable_to_complete_tasks'],['T1','T2'])
        s['input_snapshot']['normal_report']['source_report']['candidates']['T2']['execution']['schedule'][-1]=dict(start_s=12,end_s=16)
        self.assertEqual(build(s)['unable_to_complete_tasks'],['T1'])

    def test_healthy_inflight_is_a_forecast(self):
        r=build(source(20))
        self.assertEqual(r['tasks']['T2']['stages'][-1]['kind'],'retained_in_progress_forecast')

    def test_failed_relay_blocks_handoff(self):
        s=source();normal=s['input_snapshot']['normal_report']
        normal['source_report']['candidates']['T2']['execution']['messages']=[dict(stage_index=2,from_member='T2D',to_member='T2A',route=dict(via=['T1D']),start_s=17,end_s=18,relay_cost=1)]
        r=build(s)
        self.assertEqual(r['unable_to_complete_tasks'],['T1','T2'])
        self.assertEqual(r['tasks']['T2']['direct_blockers'][0]['kind'],'failed_handoff')

    def test_report_tampering_is_rejected(self):
        s=source();r=build(s);r['unable_to_complete_tasks']=[]
        with self.assertRaises(ModelError):verify(s,r)
        s=deepcopy(s);s['expanded_failed_artifacts']=[]
        with self.assertRaises(ModelError):build(s)


if __name__=='__main__':unittest.main()

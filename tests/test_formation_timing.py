"""Timing grouping, nesting and recovery observations, no formal execution."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from workflow_tools.formation_timing import Timings,measured,summarize_stages
from workflow_tools.formation_runtime import Runtime
from fdna.formation_source import parse


class TimingTests(unittest.TestCase):
    def test_nested_measurements_are_inclusive_and_failure_balances(self):
        @measured('inner')
        def inner():raise ValueError('expected')
        timer=Timings()
        with timer.activate(),patch('workflow_tools.formation_timing.perf_counter',side_effect=[1,2,4,6]):
            with self.assertRaises(ValueError),timer.measure('outer'):inner()
        self.assertEqual(timer.rows,{'inner':{'calls':1,'seconds':2},'outer':{'calls':1,'seconds':5}})
        with self.assertRaises(ValueError):inner()
        self.assertEqual(timer.rows['inner']['calls'],1)

    def test_groups_do_not_double_count_reuse_or_nested_native_timers(self):
        events=[dict(stage=name,mode=mode,status=status,wall_seconds=seconds,start_offset_seconds=end-seconds,end_offset_seconds=end)
            for name,mode,status,seconds,end in [('input_preflight','executed','completed',2,2),
                ('task/Alpha/native','executed','completed',10,12),('task/Alpha/score','reused','completed',1,13),
                ('task/Beta/native','reused','completed',2,15),('joint_network','executed','completed',4,19),
                ('fit_and_publish','executed','failed',3,22)]]
        got=summarize_stages(events,elapsed_seconds=22,preflight_seconds=.5)
        self.assertEqual(got['input_to_last_native_wall_seconds'],15)
        self.assertEqual(got['input_to_joint_network_wall_seconds'],19)
        self.assertEqual(got['source_and_dependency_analysis_wall_seconds'],3)
        self.assertEqual(got['groups']['input_and_native_chains'],dict(executed_seconds=12,reuse_check_seconds=2,failed_seconds=0,executed_wall_seconds=12))
        self.assertEqual(got['groups']['scoring_and_joint_network'],dict(executed_seconds=4,reuse_check_seconds=1,failed_seconds=0,executed_wall_seconds=4))
        self.assertEqual(got['groups']['source_and_dependency_analysis']['failed_seconds'],3)

    def test_parallel_task_intervals_are_unioned_for_wall_time(self):
        events=[dict(stage='task/'+task+'/native',mode='executed',status='completed',wall_seconds=end-start,
                     start_offset_seconds=start,end_offset_seconds=end) for task,start,end in [('A',1,6),('B',2,7)]]
        result=summarize_stages(events,elapsed_seconds=8)
        group=result['groups']['input_and_native_chains']
        self.assertEqual(group['executed_seconds'],10)
        self.assertEqual(group['executed_wall_seconds'],6)

    def test_runtime_records_fresh_reuse_failure_and_final_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';runtime=Runtime(root,'timing')
            def action(path):
                (path/'x').write_text('synthetic');return ['x'],[]
            runtime.stage('task/Alpha/native',[],lambda:1,action)
            first=runtime.timing_path.read_bytes()
            resumed=Runtime(root,'timing',resume=True)
            resumed.stage('task/Alpha/native',[],lambda:1,action)
            self.assertEqual(resumed.timing_events[0]['mode'],'reused')
            self.assertEqual(runtime.timing_path.read_bytes(),first)
            def fail(_):raise ValueError('expected')
            with self.assertRaises(ValueError):resumed.stage('fit_and_publish',[],lambda:1,fail)
            self.assertEqual(parse(resumed.timing_path.read_bytes())['stages'][-1]['status'],'failed')
            resumed.stage('fit_and_publish',[],lambda:1,action)
            final=resumed.finish(['task/Alpha/native','fit_and_publish'],{})
            self.assertEqual(len(final['timing']['stages']),3)
            self.assertIn('timing',parse((root/final_path(root)).read_bytes()))

    def test_diagnostic_write_failure_does_not_mask_stage_result(self):
        import workflow_tools.formation_runtime as module
        with tempfile.TemporaryDirectory() as tmp:
            runtime=Runtime(Path(tmp)/'run','timing');write=module.atomic_json
            def save(path,value):
                if path==runtime.timing_path:raise OSError('synthetic diagnostic failure')
                return write(path,value)
            def action(path):
                (path/'x').write_text('synthetic');return ['x'],[]
            with patch.object(module,'atomic_json',side_effect=save):
                runtime.stage('task/A/native',[],lambda:1,action)
                def fail(_):raise ValueError('original stage failure')
                with self.assertRaisesRegex(ValueError,'original stage failure'):
                    runtime.stage('fit_and_publish',[],lambda:1,fail)
            self.assertIn('task/A/native',parse(runtime.authority.read_bytes())['stages'])
            self.assertEqual(len(runtime.timing_write_errors),2)


def final_path(root):return parse((root/'commit.json').read_bytes())['final']['path']


if __name__=='__main__':unittest.main()

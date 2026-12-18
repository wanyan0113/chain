"""Independent computation, deterministic single-writer publications and failure."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fdna.formation_source import parse
from workflow_tools import formation_runtime as module
from workflow_tools.formation_runtime import Runtime,ProcessStateUncertain,run_lock


class ParallelStagesTests(unittest.TestCase):
    def test_three_actions_overlap_with_single_writer_and_failure_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';runtime=Runtime(root,'three');owner=threading.get_ident()
            barrier=threading.Barrier(3);writes=[];workers=[];write=module.atomic_json
            def save(path,value):writes.append(threading.get_ident());return write(path,value)
            def action(path):
                workers.append(threading.get_ident());barrier.wait(timeout=5)
                if path.parent.name=='B':raise ValueError('ordinary three-worker failure')
                (path/'x').write_text('valid');return ['x'],[]
            specs=[(n,[],lambda:1,action) for n in ('A','B','C')]
            with patch.object(module,'atomic_json',side_effect=save),self.assertRaisesRegex(ValueError,'three-worker failure'):
                runtime.stage_batch(specs,max_workers=3)
            self.assertEqual(len(set(workers)),3);self.assertNotIn(owner,workers)
            self.assertEqual(set(writes),{owner});self.assertEqual(list(runtime.commit['stages']),['A','C'])
            resumed=Runtime(root,'three',resume=True)
            def success(path):(path/'x').write_text('valid');return ['x'],[]
            paths=resumed.stage_batch([(n,[],lambda:1,success) for n in ('A','B','C')],max_workers=3)
            self.assertEqual([p.name for p in paths],['r0001','r0002','r0001'])
            self.assertEqual(len(resumed.commit['stages']),3)

    def test_workers_overlap_but_all_state_writes_are_on_owner_thread(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime=Runtime(Path(tmp)/'run','parallel');owner=threading.get_ident();barrier=threading.Barrier(2)
            state_threads=[];worker_threads=[];write=module.atomic_json
            def save(path,value):state_threads.append(threading.get_ident());return write(path,value)
            def action(path):
                worker_threads.append(threading.get_ident());barrier.wait(timeout=5)
                (path/'x').write_text(path.parent.name);return ['x'],[]
            specs=[('task/'+n+'/native',[],lambda:1,action) for n in ('A','B')]
            with patch.object(module,'atomic_json',side_effect=save):paths=runtime.stage_batch(specs)
            self.assertEqual(list(runtime.commit['stages']),['task/A/native','task/B/native'])
            self.assertEqual(len(set(worker_threads)),2)
            self.assertNotIn(owner,worker_threads)
            self.assertEqual(set(state_threads),{owner})
            self.assertTrue(all((p/'acceptance.json').is_file() for p in paths))
            self.assertTrue(all(row['action_wall_seconds']>=0 for row in runtime.timing_events))

    def test_failed_batch_drains_workers_keeps_success_and_resumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';runtime=Runtime(root,'parallel');finished=threading.Event()
            def fail(path):raise ValueError('ordinary failure')
            def success(path):
                (path/'x').write_text('valid');finished.set();return ['x'],[]
            with self.assertRaisesRegex(ValueError,'ordinary failure'):
                runtime.stage_batch([('task/A/native',[],lambda:1,fail),('task/B/native',[],lambda:1,success)])
            self.assertTrue(finished.is_set())
            self.assertNotIn('task/A/native',runtime.commit['stages']);self.assertIn('task/B/native',runtime.commit['stages'])
            resumed=Runtime(root,'parallel',resume=True)
            paths=resumed.stage_batch([('task/A/native',[],lambda:1,success),('task/B/native',[],lambda:1,fail)])
            self.assertEqual(paths[0].name,'r0002');self.assertEqual(paths[1].name,'r0001')
            self.assertEqual([r['mode'] for r in resumed.timing_events],['reused','executed'])

    def test_uncertain_child_wins_over_ordinary_error_and_blocks_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';runtime=Runtime(root,'parallel')
            def ordinary(_):raise ValueError('ordinary')
            def uncertain(_):raise ProcessStateUncertain('uncertain child')
            with self.assertRaises(ProcessStateUncertain),run_lock(root):
                runtime.stage_batch([('task/A/native',[],lambda:1,ordinary),('task/B/native',[],lambda:1,uncertain)])
            self.assertEqual(parse((root/'lock_owner.json').read_bytes())['state'],'uncertain')

    def test_batch_rejects_dependencies_and_changed_input_cannot_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime=Runtime(Path(tmp)/'run','parallel')
            def action(path):(path/'x').write_text('x');return ['x'],[]
            with self.assertRaises(ValueError):
                runtime.stage_batch([('A',[],lambda:1,action),('B',['A'],lambda:1,action)])
            state={'value':1}
            def changed(path):state['value']=2;return action(path)
            with self.assertRaisesRegex(ValueError,'inputs changed'):
                runtime.stage_batch([('A',[],lambda:state['value'],changed)])
            self.assertNotIn('A',runtime.commit['stages'])

    def test_admission_failure_closes_prior_reservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime=Runtime(Path(tmp)/'run','parallel')
            def action(path):raise AssertionError('must not start before admission')
            def bad():raise ValueError('bad admission')
            with self.assertRaisesRegex(ValueError,'bad admission'):
                runtime.stage_batch([('A',[],lambda:1,action),('B',[],bad,action)])
            self.assertFalse(runtime.commit['stages'])
            self.assertTrue((runtime.root/'stages/A/r0001/failure.json').exists())


if __name__=='__main__':unittest.main()

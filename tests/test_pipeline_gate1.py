"""Synthetic gate-one probes; no production scheduling entry or case inputs."""
from copy import deepcopy
from pathlib import Path
from threading import Event, get_ident
from unittest.mock import patch
import json,os,sys,tempfile,unittest

from experiments.pipeline_gate1 import PipelineProbe, Spec, CommitUncertain, replay_events
from fdna.formation_source import parse
from workflow_tools import formation_runtime as runtime_module
from workflow_tools.formation_process import run_supervised, WindowsJob
from workflow_tools.formation_runtime import atomic_json, ProcessStateUncertain, BlockedError

ROOT=Path(__file__).resolve().parents[1]
ARTIFACTS=ROOT/'tmp/pipeline-gate1-20261218'

def write(path, value=1):
    (path/'value.json').write_text(json.dumps({'synthetic_value':value}),encoding='utf-8')
    return ['value.json'],[]

def spec(index,kind='native',action=None,inputs=None,supervised=False):
    name=f'probe/{index}/{kind}'
    return Spec(name,index,kind,(f'probe/{index}/native',) if kind=='score' else (),
                action or (lambda p:write(p,index)),inputs or (lambda:{'probe':name}),supervised)

class PipelineGateOneTests(unittest.TestCase):
    def setUp(self):
        ARTIFACTS.mkdir(parents=True,exist_ok=True)
        self.base=Path(tempfile.mkdtemp(prefix=self._testMethodName+'_',dir=ARTIFACTS));self.root=self.base/'run'

    def run_probe(self,specs,**kwargs):
        p=PipelineProbe(self.root,**kwargs);p.run(specs);return p

    def test_score_starts_before_other_natives_finish_and_order_is_owned(self):
        release=Event();started=Event()
        def slow(path):
            self.assertTrue(release.wait(5),'pipeline retained batch barrier');return write(path,2)
        def score_first(path):
            authority=parse((self.root/'commit.json').read_bytes())
            self.assertIn('probe/0/native',authority['stages'])
            self.assertNotIn('probe/1/native',authority['stages'])
            started.set();release.set();return write(path,10)
        stages=[spec(0),spec(0,'score',score_first),spec(1,action=slow),spec(1,'score'),spec(2,action=slow),spec(2,'score')]
        p=PipelineProbe(self.root)
        try:result=p.run(stages)
        finally:release.set()
        self.assertTrue(started.is_set());self.assertEqual(len(result),6)
        self.assertEqual(result,[p.runtime.used[s.name]['revision'] for s in stages])
        self.assertEqual({e['thread_id'] for e in p.events},{get_ident()})
        for e in p.events:
            self.assertLessEqual(e['executing'],3);self.assertLessEqual(e['buffered'],3);self.assertLessEqual(e['credits'],3)
        committed=set()
        for e in p.events:
            if e['event'] in ('committed','reused_verified'):committed.add(e['stage'])
            if e['event']=='admitted' and e['stage_type']=='score':
                self.assertTrue(set(e['parent_commit_id'])<=committed)

    def test_action_return_and_directory_are_not_a_parent_commit(self):
        observed=[]
        def before(p,entry):
            if entry['spec'].kind=='native':
                observed.append(entry['path'].is_dir())
                self.assertNotIn('probe/0/native',parse((self.root/'commit.json').read_bytes())['stages'])
                self.assertNotIn('probe/0/score',p.entries)
        self.run_probe([spec(0),spec(0,'score')],before_accept=before)
        self.assertEqual(observed,[True])

    def test_all_score_commits_precede_final_run(self):
        p=self.run_probe([spec(0),spec(0,'score'),spec(1),spec(1,'score')])
        c=parse((self.root/'commit.json').read_bytes());self.assertIsNotNone(c['final'])
        final=parse((self.root/c['final']['path']).read_bytes())
        self.assertEqual(set(final['stages']),{s['stage'] for s in p.events if s['event']=='committed'})

    def test_payload_mutation_after_handoff_cannot_publish(self):
        def tamper(p,entry):(entry['path']/'value.json').write_text('changed',encoding='utf-8')
        p=PipelineProbe(self.root,before_accept=tamper)
        with self.assertRaisesRegex(ValueError,'payload changed'):p.run([spec(0),spec(0,'score')])
        self.assertNotIn('probe/0/native',parse((self.root/'commit.json').read_bytes())['stages'])
        self.assertEqual(p.entries['probe/0/score']['state'],'blocked')

    def test_memory_pause_resume_is_not_action_time(self):
        samples=iter([10,0,10,10,10,10])
        p=self.run_probe([spec(0),spec(0,'score'),spec(1),spec(1,'score')],sample_memory=lambda:next(samples,10),memory_floor=5)
        events=[e['event'] for e in p.events]
        self.assertIn('admission_paused_memory',events);self.assertIn('admission_resumed_memory',events)
        self.assertGreaterEqual(events.count('memory_sample'),4)

    def test_idle_memory_failure_does_not_start_an_action(self):
        called=[];p=PipelineProbe(self.root,sample_memory=lambda:0,memory_floor=5)
        with self.assertRaisesRegex(BlockedError,'memory admission blocked'):p.run([spec(0,action=lambda path:called.append(path))])
        self.assertEqual(called,[]);self.assertEqual(p.entries['probe/0/native']['state'],'cancelled')

    def test_each_admission_samples_even_when_previous_rss_is_not_visible(self):
        observed=[]
        def sample():observed.append(get_ident());return 10
        p=self.run_probe([spec(i) for i in range(5)],sample_memory=sample,memory_floor=5)
        self.assertEqual(len(observed),5);self.assertEqual(set(observed),{get_ident()})
        self.assertTrue(all(e['available_physical_bytes']==10 for e in p.events if e['event']=='memory_sample'))

    def test_simultaneous_returns_and_slow_acceptance_have_bounded_credit(self):
        gate=Event()
        def action(path):
            if path.parts[-3]=='2':gate.set()
            self.assertTrue(gate.wait(5));return write(path)
        p=self.run_probe([spec(i,action=action) for i in range(3)]+[spec(i,'score') for i in range(3)])
        self.assertEqual(max(e['credits'] for e in p.events),3)
        self.assertEqual(p.counts(),dict(executing=0,buffered=0,credits=0))

    def test_priority_of_reused_parent_scores_beats_next_native(self):
        self.run_probe([spec(0),spec(1)])
        p=PipelineProbe(self.root,resume=True);p.run([spec(0),spec(0,'score'),spec(1),spec(1,'score'),spec(2),spec(2,'score')])
        admitted=[e['stage'] for e in p.events if e['event']=='admitted']
        self.assertEqual(admitted[:2],['probe/0/score','probe/1/score'])
        self.assertEqual(sorted([spec(4),spec(2,'score'),spec(1,'score')],key=lambda s:s.priority)[0].name,'probe/1/score')

    def test_partial_failure_drains_launched_score_and_preserves_valid_work(self):
        score_started=Event();release=Event()
        def fail_second(path):
            self.assertTrue(score_started.wait(5));release.set();raise RuntimeError('second native failed')
        def slow_third(path):self.assertTrue(release.wait(5));return write(path,3)
        def first_score(path):score_started.set();self.assertTrue(release.wait(5));return write(path,10)
        stages=[spec(0),spec(0,'score',first_score),spec(1,action=fail_second),spec(1,'score'),spec(2,action=slow_third),spec(2,'score'),spec(3)]
        p=PipelineProbe(self.root)
        try:
            with self.assertRaisesRegex(RuntimeError,'second native failed'):p.run(stages)
        finally:release.set();score_started.set()
        authority=parse((self.root/'commit.json').read_bytes())
        self.assertIn('probe/0/native',authority['stages']);self.assertIn('probe/0/score',authority['stages'])
        self.assertIn('probe/2/native',authority['stages']);self.assertIsNone(authority['final'])
        self.assertEqual(p.entries['probe/1/score']['state'],'blocked')
        self.assertEqual(p.entries['probe/3/native']['state'],'cancelled')
        first_failure=next(e['sequence'] for e in p.events if e['event']=='failed')
        self.assertFalse(any(e['event']=='admitted' and e['sequence']>first_failure for e in p.events))

    def test_multiple_errors_have_stable_primary_and_preserve_all(self):
        def fail_a(path):raise ValueError('A')
        def fail_b(path):raise RuntimeError('B')
        p=PipelineProbe(self.root)
        with self.assertRaisesRegex(ValueError,'A'):p.run([spec(0,action=fail_a),spec(1,action=fail_b),spec(2)])
        self.assertEqual(len(p.errors),2);self.assertEqual(p.counts()['credits'],0)

    def test_worker_cannot_run_lifecycle_or_create_authority_identity(self):
        p=PipelineProbe(self.root)
        def bad(path):p.event('worker-writing-authority');return write(path)
        with self.assertRaisesRegex(ValueError,'main thread'):p.run([spec(0,action=bad)])
        self.assertIsNone(parse((self.root/'commit.json').read_bytes())['final'])

    def test_inputs_changed_before_acceptance_do_not_publish(self):
        value={'version':1}
        p=PipelineProbe(self.root,before_accept=lambda *_:value.update(version=2))
        with self.assertRaisesRegex(ValueError,'changed'):p.run([spec(0,inputs=lambda:deepcopy(value))])
        self.assertEqual(parse((self.root/'commit.json').read_bytes())['stages'],{})

    def test_commit_failure_before_replace_is_definitely_not_committed(self):
        original=runtime_module.atomic_json
        def fault(path,value):
            if Path(path)==self.root/'commit.json' and 'probe/0/native' in value.get('stages',{}):raise OSError('before replace')
            return original(path,value)
        p=PipelineProbe(self.root)
        with patch.object(runtime_module,'atomic_json',side_effect=fault):
            with self.assertRaisesRegex(OSError,'before replace'):p.run([spec(0),spec(0,'score')])
        self.assertEqual(parse((self.root/'commit.json').read_bytes())['stages'],{})
        self.assertIn('not_committed_confirmed',[e['event'] for e in p.events])
        self.assertEqual(parse((self.root/'lock_owner.json').read_bytes())['state'],'released')

    def test_replace_succeeded_before_exception_is_confirmed_without_second_write(self):
        original=runtime_module.atomic_json;writes=[];injected=[]
        def fault(path,value):
            result=original(path,value)
            if Path(path)==self.root/'commit.json' and 'probe/0/native' in value.get('stages',{}) and not injected:
                injected.append(True);writes.append(deepcopy(value));raise OSError('after replace before memory update')
            return result
        p=PipelineProbe(self.root)
        with patch.object(runtime_module,'atomic_json',side_effect=fault):p.run([spec(0),spec(0,'score')])
        self.assertEqual(len(writes),1)
        self.assertEqual(p.entries['probe/0/native']['state'],'committed')
        self.assertIn('committed_confirmed_after_error',[e['event'] for e in p.events])

    def test_unreadable_commit_blocks_and_keeps_durable_owner(self):
        p=PipelineProbe(self.root,read_authority=lambda:(_ for _ in ()).throw(OSError('cannot read authority')))
        with self.assertRaisesRegex(CommitUncertain,'cannot read authority'):p.run([spec(0),spec(0,'score')])
        self.assertEqual(p.entries['probe/0/native']['state'],'commit_uncertain')
        self.assertEqual(p.counts()['executing'],0);self.assertEqual(p.counts()['credits'],1)
        self.assertEqual(parse((self.root/'lock_owner.json').read_bytes())['state'],'uncertain')
        with self.assertRaisesRegex(ValueError,'uncertain'):PipelineProbe(self.root,resume=True).run([spec(0)])
        self.assertGreaterEqual(len(list(self.root.glob('probe_events-*.json'))),2)

    def test_parent_authority_changed_is_commit_uncertain_not_success(self):
        p=PipelineProbe(self.root)
        def corrupt_read():
            value=parse((self.root/'commit.json').read_bytes())
            if 'probe/0/score' in value['stages']:value['stages']['probe/0/native']['revision']='stages/wrong/r0001'
            return value
        p.read_authority=corrupt_read
        with self.assertRaises(CommitUncertain):p.run([spec(0),spec(0,'score')])
        self.assertEqual(p.entries['probe/0/score']['state'],'commit_uncertain')

    def test_diagnostic_failure_does_not_erase_confirmed_commit(self):
        def fail(*_):raise OSError('progress write failed')
        p=self.run_probe([spec(0),spec(0,'score')],after_confirm=fail)
        self.assertIsNotNone(parse((self.root/'commit.json').read_bytes())['final'])
        self.assertEqual(sum(e['event']=='diagnostic_write_failed_after_commit' for e in p.events),2)

    def test_post_commit_annotation_error_keeps_confirmed_authority(self):
        import experiments.pipeline_gate1 as module
        original=module.atomic_json
        def fault(path,value):
            if Path(path).name=='probe_commit_reconciled.json':raise OSError('annotation write failed')
            return original(path,value)
        original_runtime=runtime_module.atomic_json;injected=[]
        def after_replace(path,value):
            result=original_runtime(path,value)
            if Path(path)==self.root/'commit.json' and 'probe/0/native' in value.get('stages',{}) and not injected:
                injected.append(True);raise OSError('after replace')
            return result
        with patch.object(module,'atomic_json',side_effect=fault),patch.object(runtime_module,'atomic_json',side_effect=after_replace):
            p=self.run_probe([spec(0)])
        self.assertEqual(p.entries['probe/0/native']['state'],'committed')
        self.assertIn('diagnostic_write_failed_after_commit',[e['event'] for e in p.events])

    def test_events_can_independently_replay_parent_and_capacity_decisions(self):
        p=self.run_probe([spec(0),spec(0,'score'),spec(1),spec(1,'score')])
        replay=replay_events(p.events)
        self.assertEqual(replay['counts'],p.counts());self.assertEqual(replay['admissions'],4)
        self.assertEqual(set(replay['committed']),set(p.runtime.used))
        bad=deepcopy(p.events)
        next(e for e in bad if e['event']=='admitted' and e['stage_type']=='score')['parent_commit_id']['probe/0/native']['parent_revision']='wrong'
        with self.assertRaisesRegex(ValueError,'exact parent'):replay_events(bad)
        bad=deepcopy(p.events);bad[-1]['credits']+=1
        with self.assertRaisesRegex(ValueError,'counter disagrees'):replay_events(bad)

    def test_post_commit_payload_changes_block_the_child_consumer(self):
        def mutate(p,entry):
            if entry['spec'].kind=='native':(entry['path']/'value.json').write_text('late writer')
        p=PipelineProbe(self.root,after_confirm=mutate)
        with self.assertRaises(ValueError):p.run([spec(0),spec(0,'score')])
        self.assertFalse((self.root/'stages/probe/0/score').exists())
        self.assertEqual(p.entries['probe/0/score']['state'],'failed')
        self.assertIsNone(parse((self.root/'commit.json').read_bytes())['final'])

    def test_corrupt_authority_is_not_rewritten_as_an_automatic_retry(self):
        def corrupt(p,entry):
            if entry['spec'].kind=='native':(self.root/'commit.json').write_text('{')
        p=PipelineProbe(self.root,before_accept=corrupt)
        with self.assertRaises(CommitUncertain):p.run([spec(0)])
        self.assertEqual((self.root/'commit.json').read_text(),'{')
        self.assertEqual(p.entries['probe/0/native']['state'],'commit_uncertain')

    def test_retry_uses_new_revision_and_no_old_attempt_files(self):
        def fail(path):(path/'old-attempt-only').write_text('old');raise RuntimeError('retry me')
        p=PipelineProbe(self.root)
        with self.assertRaisesRegex(RuntimeError,'retry me'):p.run([spec(0),spec(0,'score',fail)])
        def retry(path):self.assertFalse((path/'old-attempt-only').exists());return write(path,8)
        p=PipelineProbe(self.root,resume=True);p.run([spec(0),spec(0,'score',retry)])
        self.assertTrue(p.runtime.used['probe/0/score']['revision'].endswith('r0002'))
        self.assertTrue(p.runtime.used['probe/0/native']['revision'].endswith('r0001'))

    def test_changed_parent_invalidates_committed_child_on_resume(self):
        self.run_probe([spec(0),spec(0,'score')])
        p=PipelineProbe(self.root,resume=True)
        p.run([spec(0,inputs=lambda:{'new_signature':2}),spec(0,'score')])
        self.assertTrue(all(r['revision'].endswith('r0002') for r in p.runtime.used.values()))
        child=p.runtime.used['probe/0/score']['signature']['parents']['probe/0/native']
        self.assertEqual(child['revision'],p.runtime.used['probe/0/native']['revision'])

    def test_non_multiple_of_three_and_no_production_stage_names(self):
        p=self.run_probe([spec(i) for i in range(5)])
        self.assertEqual(len(p.runtime.used),5)
        for bad in ('task/T1/native','probe/../escape'):
            with self.assertRaises(ValueError):PipelineProbe(self.base/('other'+str(len(bad)))).run([Spec(bad,0,'native',(),write,lambda:1)])

    @unittest.skipUnless(os.name=='nt','Windows Job probe')
    def test_real_worker_parent_exit_drains_grandchild_before_score(self):
        def action(path):
            code="import subprocess,sys; subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(30)']); print('parent-exited',flush=True)"
            status=run_supervised([sys.executable,'-B','-c',code],path/'child.log',path/'child.process.json',cwd=path)
            self.assertEqual(status,0);return write(path)
        p=self.run_probe([spec(0,action=action,supervised=True),spec(0,'score')])
        journal=parse((self.root/p.runtime.used['probe/0/native']['revision']/'child.process.json').read_bytes())
        self.assertEqual(journal['active_processes'],0);self.assertGreater(journal['total_processes'],1)

    @unittest.skipUnless(os.name=='nt','Windows partially completed pipeline probe')
    def test_real_partial_failure_drains_score_and_other_native(self):
        marker=self.base/'score-started'
        waiting="import time,sys;from pathlib import Path\n"+f"p=Path({str(marker)!r})\n"+"for i in range(500):\n if p.exists():break\n time.sleep(.01)\nelse:sys.exit(99)\n"
        def supervised(code,fail=False):
            def action(path):
                result=run_supervised([sys.executable,'-B','-c',code],path/'child.log',path/'child.process.json',cwd=path)
                if fail and result==7:raise RuntimeError('controlled second native failure')
                self.assertEqual(result,0);return write(path)
            return action
        second=supervised(waiting+'sys.exit(7)',fail=True)
        third=supervised(waiting+'time.sleep(.3)')
        first_score=supervised("from pathlib import Path;import time;"+f"Path({str(marker)!r}).write_text('ready');time.sleep(.2)")
        p=PipelineProbe(self.root)
        with self.assertRaisesRegex(RuntimeError,'controlled second native failure'):
            p.run([spec(0),spec(0,'score',first_score,supervised=True),spec(1,action=second,supervised=True),
                   spec(1,'score'),spec(2,action=third,supervised=True),spec(2,'score'),spec(3)])
        self.assertEqual(p.counts(),dict(executing=0,buffered=0,credits=0))
        self.assertIn('probe/0/score',p.runtime.used);self.assertIn('probe/2/native',p.runtime.used)
        self.assertIsNone(parse((self.root/'commit.json').read_bytes())['final'])
        for path in self.root.rglob('*.process.json'):
            journal=parse(path.read_bytes());self.assertEqual(journal['state'],'quiescent');self.assertEqual(journal['active_processes'],0)

    @unittest.skipUnless(os.name=='nt','Windows Job uncertainty probe')
    def test_real_drain_then_injected_uncertainty_never_releases_slot(self):
        original=WindowsJob.stop_and_drain
        def unknown(job):original(job);raise ProcessStateUncertain('injected uncertain drain report')
        def action(path):
            with patch.object(WindowsJob,'stop_and_drain',unknown):
                run_supervised([sys.executable,'-B','-c','print(1)'],path/'child.log',path/'child.process.json',cwd=path)
            return write(path)
        p=PipelineProbe(self.root)
        with self.assertRaisesRegex(ProcessStateUncertain,'Cannot prove child job exited'):p.run([spec(0,action=action,supervised=True),spec(0,'score')])
        self.assertEqual(p.counts()['executing'],1);self.assertEqual(p.counts()['credits'],1)
        self.assertEqual(parse((self.root/'lock_owner.json').read_bytes())['state'],'uncertain')

    @unittest.skipUnless(os.name=='nt','Windows suspended launch probe')
    def test_failed_job_attachment_cannot_execute_child(self):
        def action(path):
            with patch.object(WindowsJob,'attach',side_effect=OSError('attach failed')):
                run_supervised([sys.executable,'-B','-c',"from pathlib import Path;Path('unsafe').write_text('x')"],path/'child.log',path/'child.process.json',cwd=path)
            return write(path)
        p=PipelineProbe(self.root)
        with self.assertRaisesRegex(OSError,'attach failed'):p.run([spec(0,action=action,supervised=True)])
        self.assertFalse(any(self.root.rglob('unsafe')));self.assertEqual(p.counts()['executing'],0)

if __name__=='__main__':unittest.main()

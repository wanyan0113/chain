"""Real-stage adapter boundaries using synthetic stage files, not case work."""
from pathlib import Path
from threading import Event,get_ident
from unittest.mock import patch
import json,tempfile,unittest
from experiments.pipeline_gate2 import run_pipeline,_Pipeline
from fdna.formation_source import parse
from workflow_tools.formation_runtime import Runtime,run_lock,ProcessStateUncertain

class GateTwoAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name)
        self.workspace=self.base/'workspace';(self.workspace/'experiments').mkdir(parents=True)
        self.marker=self.workspace/'experiments/pipeline_gate2_context.json'
        self.marker.write_text(json.dumps(dict(mode='pipeline',workspace=self.workspace.as_posix(),allowed_run_parent=self.base.as_posix())))
        self.runtime=Runtime(self.base/'run','synthetic-gate2-adapter')
        self.owner=get_ident();self.stage_names=[];self.score_names=[];self.score_constructed=[]
    def write(self,path,value):
        (path/'payload').mkdir();(path/'payload/value.json').write_text(json.dumps(value))
        (path/'child.process.json').write_text('{"state":"quiescent","active_processes":0}')
        return ['payload/value.json','child.process.json'],[]
    def native(self,target):
        name=f'task/{target}/native'
        return name,[],lambda:{'native':target},lambda p:self.write(p,{'task':target})
    def score(self,target,parent):
        self.assertEqual(get_ident(),self.owner);self.score_constructed.append(target)
        name=f'task/{target}/score';self.score_names.append(name)
        def action(path):
            self.assertNotEqual(get_ident(),self.owner)
            source=parse((parent/'payload/value.json').read_bytes())
            return self.write(path,dict(source=source))
        return name,[f'task/{target}/native'],lambda:{'score':target},action
    def spec(self,*args):self.stage_names.append(args[0]);return args
    def run_adapter(self,tasks,native=None,score=None):
        return run_pipeline(self.runtime,tasks,native or self.native,score or self.score,self.spec,
            memory_floor=1,workspace=self.workspace)
    def test_input_gate_and_controller_finalization_are_preserved(self):
        with run_lock(self.runtime.root):
            self.runtime.stage('input_preflight',[],lambda:1,lambda p:self.write(p,1))
            pairs=self.run_adapter(['Alpha','Beta','Gamma'])
            self.assertEqual(self.score_constructed,['Alpha','Beta','Gamma'])
            self.assertEqual(self.stage_names,[f'task/{t}/{k}' for t in ('Alpha','Beta','Gamma') for k in ('native','score')])
            self.assertTrue(all(n==self.runtime.root/self.runtime.used[f'task/{t}/native']['revision'] for t,(n,s) in zip(('Alpha','Beta','Gamma'),pairs)))
            self.assertIsNone(parse(self.runtime.authority.read_bytes())['final'])
            self.runtime.stage('joint_network',self.score_names,lambda:1,lambda p:self.write(p,'joint'))
            self.runtime.finish(['input_preflight',*self.stage_names,'joint_network'],{'scope':'synthetic-gate2-test'})
        summary=parse(next(self.runtime.root.glob('pipeline-summary-*.json')).read_bytes())
        self.assertEqual(summary['event_replay'],'passed');self.assertEqual(summary['counts']['credits'],0)
        self.assertEqual(len([e for e in self.runtime.timing_events if e.get('scheduler')=='isolated_ready_queue_v1']),6)
    def test_missing_marker_or_unheld_lock_cannot_start(self):
        self.marker.unlink()
        with self.assertRaisesRegex(ValueError,'marker missing'):self.run_adapter(['Alpha'])
        self.marker.write_text(json.dumps(dict(mode='batch',workspace=self.workspace.as_posix(),allowed_run_parent=self.base.as_posix())))
        with self.assertRaisesRegex(ValueError,'candidate workspace'):self.run_adapter(['Alpha'])
    def test_runtime_automatically_published_command_journal_is_bound(self):
        def native(target):
            name=f'task/{target}/native'
            def action(path):
                self.write(path,target)
                (path/'command.log').write_text('synthetic command')
                (path/'command.process.json').write_text('{"state":"quiescent","active_processes":0}')
                return ['command.log','payload/value.json'],[]
            return name,[],lambda:target,action
        with run_lock(self.runtime.root):self.run_adapter(['Alpha'],native)
        pointer=self.runtime.used['task/Alpha/native']
        self.assertEqual(pointer['required'],['command.log','payload/value.json','command.process.json'])
        self.assertIn('task/Alpha/score',self.runtime.used)
    def test_score_can_overlap_a_slower_other_native(self):
        release=Event()
        def native(target):
            def action(path):
                if target=='Beta':self.assertTrue(release.wait(5))
                return self.write(path,target)
            return f'task/{target}/native',[],lambda:target,action
        def score(target,parent):
            raw=self.score(target,parent);old_action=raw[3]
            def action(path):
                if target=='Alpha':release.set()
                return old_action(path)
            return (*raw[:3],action)
        try:
            with run_lock(self.runtime.root):self.run_adapter(['Alpha','Beta'],native,score)
        finally:release.set()
        self.assertTrue(release.is_set())
    def test_admission_event_persistence_failure_cannot_launch(self):
        original=_Pipeline._persist_last_event;started=[]
        def fail(instance):
            if instance.events[-1]['event']=='admitted':raise OSError('injected event fsync failure')
            return original(instance)
        def native(target):return f'task/{target}/native',[],lambda:1,lambda p:started.append(target)
        with patch.object(_Pipeline,'_persist_last_event',fail):
            with self.assertRaisesRegex(ProcessStateUncertain,'event persistence failed'):
                with run_lock(self.runtime.root):self.run_adapter(['Alpha'],native)
        self.assertEqual(started,[]);self.assertEqual(parse(self.runtime.authority.read_bytes())['stages'],{})
        self.assertEqual(parse((self.runtime.root/'lock_owner.json').read_bytes())['state'],'uncertain')
        summary=parse(next(self.runtime.root.glob('pipeline-summary-*.json')).read_bytes())
        self.assertEqual(summary['counts']['credits'],0);self.assertIsNotNone(summary['event_persistence_error'])
        self.assertEqual(summary['event_replay'],'not_claimed_incomplete_log')

if __name__=='__main__':unittest.main()

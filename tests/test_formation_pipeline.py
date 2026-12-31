"""Production task adapter, configuration compatibility and safe resume gates."""
from copy import deepcopy
from pathlib import Path
from threading import Barrier,Event,get_ident
from unittest.mock import patch
import os,tempfile,unittest
from fdna.formation_source import parse
from fdna.workflow_common import dumps
from workflow_tools.formation_runtime import Runtime,run_lock,ProcessStateUncertain,BlockedError
from workflow_tools.formation_pipeline import run_pipeline,TaskPipeline
from workflow_tools.run_formation_analysis import task_scheduler,bind_run_definition,effective_stage_config,select_pipeline_workers
from workflow_tools.formation_pipeline_state import replay_events
ROOT=Path(__file__).resolve().parents[1]

class ProductionAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'tmp');self.addCleanup(self.temp.cleanup)
        self.runtime=Runtime(Path(self.temp.name)/'run','synthetic-production-adapter');self.owner=get_ident()
        self.names=[];self.constructed=[]
    def write(self,path,value):
        (path/'payload').mkdir();(path/'payload/value.json').write_text(dumps(value),encoding='utf-8')
        (path/'child.process.json').write_text('{"state":"quiescent","active_processes":0}')
        return ['payload/value.json','child.process.json'],[]
    def native(self,target):return f'task/{target}/native',[],lambda:target,lambda path:self.write(path,target)
    def score(self,target,parent):
        self.assertEqual(get_ident(),self.owner);self.constructed.append(target)
        def action(path):
            self.assertNotEqual(get_ident(),self.owner)
            return self.write(path,parse((parent/'payload/value.json').read_bytes()))
        return f'task/{target}/score',[f'task/{target}/native'],lambda:target,action
    def spec(self,*values):self.names.append(values[0]);return values
    def run_tasks(self,tasks,native=None,score=None):
        return run_pipeline(self.runtime,tasks,native or self.native,score or self.score,self.spec,memory_floor=1)
    def test_preserves_preflight_configuration_order_and_controller_finalization(self):
        tasks=['Alpha','Beta','Gamma','Delta']
        with run_lock(self.runtime.root):
            self.runtime.stage('input_preflight',[],lambda:1,lambda path:self.write(path,1))
            pairs=self.run_tasks(tasks)
            self.assertEqual(self.constructed,tasks)
            self.assertEqual([n for n in self.names],[f'task/{t}/{k}' for t in tasks for k in ('native','score')])
            self.assertEqual([n for n,s in pairs],[self.runtime.root/self.runtime.used[f'task/{t}/native']['revision'] for t in tasks])
            self.assertIsNone(parse(self.runtime.authority.read_bytes())['final'])
            self.runtime.stage('joint_network',[f'task/{t}/score' for t in tasks],lambda:1,lambda path:self.write(path,'joint'))
            self.runtime.finish(['input_preflight',*self.names,'joint_network'],{'scope':'synthetic'})
        summary=parse(next(self.runtime.root.glob('pipeline-summary-*.json')).read_bytes())
        self.assertEqual(summary['event_replay'],'passed');self.assertEqual(summary['counts']['credits'],0)
        self.assertEqual(len([r for r in self.runtime.timing_events if r.get('scheduler')=='pipeline_v1']),8)
    def test_four_workers_reach_four_and_replay_only_with_the_correct_limit(self):
        gate=Barrier(4,timeout=10)
        def native(target):
            def action(path):
                gate.wait()
                return self.write(path,target)
            return f'task/{target}/native',[],lambda:target,action
        with run_lock(self.runtime.root):
            pairs=run_pipeline(self.runtime,['A','B','C','D'],native,self.score,self.spec,
                               memory_floor=1,workers=4)
        self.assertEqual(len(pairs),4)
        summary=parse(next(self.runtime.root.glob('pipeline-summary-*.json')).read_bytes())
        self.assertEqual(summary['workers'],4)
        events=[parse(line) for line in (self.runtime.root/summary['events_file']).read_bytes().splitlines()]
        self.assertEqual(max(row['executing'] for row in events),4)
        self.assertEqual(replay_events(events,workers=4)['admissions'],8)
        with self.assertRaises(ValueError):replay_events(events)

    def test_four_workers_still_obey_memory_floor(self):
        with patch('workflow_tools.formation_pipeline.available_physical_memory',return_value=0),run_lock(self.runtime.root):
            with self.assertRaises(BlockedError):
                run_pipeline(self.runtime,['A','B','C','D'],self.native,self.score,self.spec,
                             memory_floor=1,workers=4)
        self.assertFalse(self.runtime.used)

    def test_requires_writer_and_rejects_unsafe_or_duplicate_tasks(self):
        with self.assertRaises((OSError,ValueError)):self.run_tasks(['Alpha'])
        with run_lock(self.runtime.root):
            for tasks in ([],['../bad'],['Alpha','alpha']):
                with self.assertRaises(ValueError):self.run_tasks(tasks)
    def test_score_starts_without_waiting_for_other_native(self):
        release=Event()
        def native(target):
            def action(path):
                if target=='Beta':self.assertTrue(release.wait(5),'batch barrier remains')
                return self.write(path,target)
            return f'task/{target}/native',[],lambda:target,action
        def score(target,parent):
            raw=self.score(target,parent)
            def action(path):
                if target=='Alpha':release.set()
                return raw[3](path)
            return (*raw[:3],action)
        try:
            with run_lock(self.runtime.root):self.run_tasks(['Alpha','Beta'],native,score)
        finally:release.set()
    def test_runtime_added_supervision_journal_is_bound(self):
        def native(target):
            def action(path):
                self.write(path,target);(path/'command.log').write_text('fixture')
                (path/'command.process.json').write_text('{"state":"quiescent","active_processes":0}')
                return ['command.log','payload/value.json'],[]
            return f'task/{target}/native',[],lambda:target,action
        with run_lock(self.runtime.root):self.run_tasks(['Alpha'],native)
        self.assertEqual(self.runtime.used['task/Alpha/native']['required'],['command.log','payload/value.json','command.process.json'])
    def test_admission_log_failure_cannot_launch_worker(self):
        original=TaskPipeline._persist_last_event;started=[]
        def fail(instance):
            if instance.events[-1]['event']=='admitted':raise OSError('event fsync failure')
            return original(instance)
        def native(target):return f'task/{target}/native',[],lambda:1,lambda path:started.append(target)
        with patch.object(TaskPipeline,'_persist_last_event',fail):
            with self.assertRaisesRegex(ProcessStateUncertain,'event persistence failed'):
                with run_lock(self.runtime.root):self.run_tasks(['Alpha'],native)
        self.assertEqual(started,[]);self.assertEqual(parse((self.runtime.root/'lock_owner.json').read_bytes())['state'],'uncertain')
        summary=parse(next(self.runtime.root.glob('pipeline-summary-*.json')).read_bytes())
        self.assertEqual(summary['event_replay'],'not_claimed_incomplete_log')
    def test_failed_diagnostic_close_cannot_hide_uncertain_state(self):
        original=TaskPipeline._persist_last_event
        def fail(instance):
            if instance.events[-1]['event']=='admitted':raise OSError('admission log lost')
            return original(instance)
        def bad_close(instance):instance.stream.close();raise OSError('summary write lost')
        with patch.object(TaskPipeline,'_persist_last_event',fail),patch.object(TaskPipeline,'close',bad_close):
            with self.assertRaises(ProcessStateUncertain) as caught:
                with run_lock(self.runtime.root):self.run_tasks(['Alpha'])
        self.assertEqual(parse((self.runtime.root/'lock_owner.json').read_bytes())['state'],'uncertain')
        self.assertTrue(any('finalization' in note for note in caught.exception.__notes__))
    def test_success_returns_exact_durable_evidence_bindings(self):
        from fdna.formation_source import file_hash
        evidence=[]
        with run_lock(self.runtime.root):
            run_pipeline(self.runtime,['Alpha'],self.native,self.score,self.spec,memory_floor=1,evidence_files=evidence)
        self.assertEqual(len(evidence),2)
        self.assertTrue(all(file_hash(path)==digest for path,digest in evidence))
    def test_abort_discovered_uncertainty_overrides_ordinary_scheduler_error(self):
        def abort(instance,error):
            instance.errors.append((instance.pending_fixture,ProcessStateUncertain('child closure cannot be established')))
        def unexpected(instance,specs):
            instance.pending_fixture=specs[0];raise RuntimeError('unexpected scheduler failure')
        with patch.object(TaskPipeline,'_run_locked',unexpected),patch.object(TaskPipeline,'abort_open_lifecycles',abort):
            with self.assertRaisesRegex(ProcessStateUncertain,'child closure'):
                with run_lock(self.runtime.root):self.run_tasks(['Alpha'])
        self.assertEqual(parse((self.runtime.root/'lock_owner.json').read_bytes())['state'],'uncertain')

class SchedulerConfigurationTests(unittest.TestCase):
    def test_legacy_defaults_and_unsupported_values(self):
        self.assertEqual(task_scheduler({}),'pipeline_v1')
        self.assertEqual(task_scheduler({'task_parallelism':{'workers':3}}),'pipeline_v1')
        for mode,workers in (('unknown',3),('pipeline_v1',2),('pipeline_v1',3.0),(True,3)):
            with self.subTest(mode=mode,workers=workers),self.assertRaises(ValueError):
                task_scheduler({'task_parallelism':{'workers':workers,'scheduler':mode}})
    def test_worker_selection_preserves_policy_and_rejects_conflicts(self):
        config=dict(tasks=['Alpha'],inputs='input',experiment_id='fixture',allowed_warnings=[])
        for stage in ('fit_and_publish','final_report'):
            fast = effective_stage_config(dict(config,mode='production_fast'),stage)
            self.assertEqual(fast['prediction_replay'],'skipped')
            for mode in ('development','production'):
                self.assertNotIn('prediction_replay',effective_stage_config(dict(config,mode=mode),stage))
        self.assertIs(select_pipeline_workers(config,None),config)
        self.assertIs(select_pipeline_workers(config,3),config)
        four=select_pipeline_workers(config,4)
        self.assertNotIn('task_parallelism',config)
        self.assertEqual(task_scheduler(four),'pipeline_v1')
        for stage in ('task/Alpha/native','task/Alpha/score'):
            policy=effective_stage_config(four,stage)['task_parallelism']
            self.assertEqual(policy['workers'],4)
            self.assertEqual(policy['min_available_memory_bytes'],3*1024**3)
        four['task_parallelism']['min_available_memory_bytes']=5*1024**3
        self.assertIs(select_pipeline_workers(four,4),four)
        with self.assertRaises(ValueError):select_pipeline_workers(four,3)
        for width in (True,0,2,3.0,4.0,5):
            with self.subTest(width=width),self.assertRaises(ValueError):
                select_pipeline_workers(config,width)
        with self.assertRaises(ValueError):task_scheduler(dict(task_parallelism=dict(scheduler='batch_v1',workers=4)))
        with self.assertRaises(ValueError):select_pipeline_workers(dict(task_parallelism=dict(scheduler='batch_v1',workers=3)),3)

    def test_resume_cannot_switch_pipeline_width_in_either_direction(self):
        for width in (3,4):
            with self.subTest(width=width),tempfile.TemporaryDirectory(dir=ROOT/'tmp') as directory:
                runtime=Runtime(Path(directory)/'run','width')
                config=dict(inputs='input',input_scope='scope',analysis_adapter='adapter',tasks=['Alpha'])
                current=select_pipeline_workers(config,width)
                bind_run_definition(runtime,current)
                before=deepcopy(runtime.commit)
                with self.assertRaises(BlockedError):
                    bind_run_definition(runtime,select_pipeline_workers(config,7-width))
                self.assertEqual(runtime.commit,before)
                bind_run_definition(runtime,current)
                if width==3:
                    del runtime.commit['experiment_definition']['pipeline_workers']
                    bind_run_definition(runtime,config)
                    with self.assertRaises(BlockedError):
                        bind_run_definition(runtime,select_pipeline_workers(config,4))

    def test_default_is_bound_to_native_and_score_stages(self):
        config=dict(tasks=['Alpha'],inputs='input',experiment_id='fixture',allowed_warnings=[])
        for stage in ('task_output_structure','se_generation','fit_and_publish','dependency_scan','interactive_point','final_report'):
            case=dict(config,rules='rules',simulation={},interactive_query={})
            fast=effective_stage_config(dict(case,mode='production_fast'),stage)
            self.assertEqual(fast['mode'],'production_fast')
            for mode in ('production','development'):
                self.assertNotEqual(fast,effective_stage_config(dict(case,mode=mode),stage))
        for stage in ('task/Alpha/native','task/Alpha/score'):
            fast = effective_stage_config(dict(config, mode='production_fast'), stage)
            self.assertEqual(fast['mode'], 'production_fast')
            self.assertNotEqual(fast, effective_stage_config(dict(config, mode='production'), stage))
            self.assertNotEqual(fast, effective_stage_config(config, stage))
            policy=effective_stage_config(config,stage)['task_parallelism']
            self.assertEqual((policy['scheduler'],policy['workers']),('pipeline_v1',3))
            self.assertGreater(policy['min_available_memory_bytes'],0)
        self.assertEqual(task_scheduler({'task_parallelism':{'workers':1,'scheduler':'batch_v1'}}),'batch_v1')

    def test_legacy_resume_assumes_pipeline_and_cannot_switch_scheduler(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as directory:
            runtime=Runtime(Path(directory)/'run','fixture')
            config=dict(inputs='input',input_scope='scope',analysis_adapter='adapter',tasks=['Alpha'],task_parallelism={'workers':3})
            bind_run_definition(runtime,config);self.assertEqual(runtime.commit['experiment_definition']['task_scheduler'],'pipeline_v1')
            del runtime.commit['experiment_definition']['task_scheduler']
            before=deepcopy(runtime.commit);bind_run_definition(runtime,config);self.assertEqual(runtime.commit,before)
            changed=deepcopy(config);changed['task_parallelism']['scheduler']='batch_v1'
            with self.assertRaises(BlockedError):bind_run_definition(runtime,changed)
    def test_explicit_pipeline_resume_cannot_switch_back_to_batch(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as directory:
            runtime=Runtime(Path(directory)/'run','fixture')
            config=dict(inputs='input',input_scope='scope',analysis_adapter='adapter',tasks=['Alpha'],
                task_parallelism={'workers':3,'scheduler':'pipeline_v1'})
            bind_run_definition(runtime,config);bind_run_definition(runtime,config)
            changed=deepcopy(config);changed['task_parallelism']['scheduler']='batch_v1'
            with self.assertRaises(BlockedError):bind_run_definition(runtime,changed)

if __name__=='__main__':unittest.main()

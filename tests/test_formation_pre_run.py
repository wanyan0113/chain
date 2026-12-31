"""Pre-run boundaries; synthetic subprocesses and temporary files, no OWL run."""
from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fdna.formation_source import parse,file_hash
from fdna.formation_publication import publish
from fdna.workflow_common import dumps
from workflow_tools.formation_runtime import Runtime,run_lock,ProcessStateUncertain,atomic_json
from workflow_tools.formation_readiness import launch_readiness,required_free_bytes,GIB
from workflow_tools.run_formation_analysis import configuration_binding,source_verification_layers,preflight,bind_run_definition,resolve_run_directory

ROOT=Path(__file__).resolve().parents[1]


def config():return parse((ROOT/'docs/task-flow/formation-controller.example.json').read_bytes())

TASKS=config()['tasks']


def stages():
    return ['input_preflight',*(s for task in TASKS for s in ('task/'+task+'/native','task/'+task+'/score')),
        'joint_network','source_package','capability_facts','task_output_structure','se_generation','fit_inputs',
        'fit_and_publish','dependency_scan','final_report']


class ConfigurationScopeTests(unittest.TestCase):
    def test_parallel_policy_and_planning_only_scope_are_explicit(self):
        before=config();after=deepcopy(before)
        after['task_parallelism']=dict(workers=2,min_available_memory_bytes=1024,basis='synthetic test')
        expected={'input_preflight',*(s for t in TASKS for s in ('task/'+t+'/native','task/'+t+'/score'))}
        self.assertEqual(self.changed(before,after),expected)
        third=deepcopy(after);third['task_parallelism']['workers']=3
        self.assertEqual(self.changed(before,third),expected)
        fourth=deepcopy(third);fourth['task_parallelism']['workers']=4
        self.assertEqual(self.changed(third,fourth),expected)
        preflight(fourth)
        invalid_batch=deepcopy(fourth)
        invalid_batch['task_parallelism']['scheduler']='batch_v1'
        with self.assertRaises(ValueError):preflight(invalid_batch)
        for workers in (0,True,5):
            invalid=deepcopy(after);invalid['task_parallelism']['workers']=workers
            with self.assertRaises(ValueError):preflight(invalid)
        with tempfile.TemporaryDirectory() as tmp:
            rt=Runtime(Path(tmp)/'run','scope')
            bind_run_definition(rt,before,until='joint_network')
            with self.assertRaises(ValueError):bind_run_definition(rt,before)
    def test_output_location_preserves_workspace_boundary_and_allows_external_volume(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve();workspace=base/'workspace'
            self.assertEqual(resolve_run_directory('generated/fresh',root=workspace),workspace/'generated/fresh')
            self.assertEqual(resolve_run_directory(str(base/'external/fresh'),root=workspace),base/'external/fresh')
            for value in ('../escape','inputs/fresh','generated',str(workspace),str(base),str(base.anchor)):
                with self.subTest(value=value),self.assertRaises(ValueError):
                    resolve_run_directory(value,root=workspace)

    def changed(self,before,after):
        return {s for s in stages() if configuration_binding(before,s)!=configuration_binding(after,s)}

    def test_fit_controls_have_no_native_or_se_dependency(self):
        for field in ('seed','starts','max_nfev'):
            before=config();after=deepcopy(before);after['fit'][field]+=1
            self.assertEqual(self.changed(before,after),{'input_preflight','fit_inputs'})

    def test_simulation_controls_only_directly_bind_simulation(self):
        for field in ('seed','repetitions'):
            before=config();after=deepcopy(before);after['simulation'][field]+=1
            self.assertEqual(self.changed(before,after),{'input_preflight','se_generation'})

    def test_joint_budget_is_bound_not_ignored_even_though_scope_fixed(self):
        before=config();after=deepcopy(before);after['joint_budget']+=1
        self.assertEqual(self.changed(before,after),{'input_preflight','joint_network'})

    def test_warning_policy_only_changes_its_acceptance_consumers(self):
        before=config();after=deepcopy(before);after['allowed_warnings'].remove('NEGATIVE_EXTRAPOLATION')
        self.assertEqual(self.changed(before,after),{'input_preflight','dependency_scan'})

    def test_report_selection_changes_only_report_configuration(self):
        before=config();after=deepcopy(before);after['report']['example_task']='mission-Alpha'
        self.assertEqual(self.changed(before,after),{'input_preflight','final_report'})

    def test_different_case_cannot_be_mixed_into_same_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt=Runtime(Path(tmp)/'run','case-test');first=config()
            with run_lock(rt.root):
                bind_run_definition(rt,first)
                changed=deepcopy(first);changed['fit']['seed']+=1
                bind_run_definition(rt,changed)
                changed['tasks']=['Alpha']
                with self.assertRaises(ValueError):bind_run_definition(rt,changed)

    def test_invalid_task_budget_and_display_settings_are_rejected(self):
        for field,value in [('tasks',[]),('joint_budget',0),('report',{'title':'new title'})]:
            changed=config();changed[field]=value
            with self.assertRaises(ValueError):preflight(changed)

    def test_runtime_reuses_native_after_fit_change_and_invalidates_descendants(self):
        before=config();after=deepcopy(before);after['fit']['seed']+=1
        def action(path):
            (path/'payload').write_text('synthetic',encoding='utf-8');return ['payload'],[]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';first=Runtime(root,'config-test')
            plan=[('task/T1/native',[]),('task/T1/score',['task/T1/native']),('se_generation',['task/T1/score']),
                ('fit_inputs',['se_generation']),('fit_and_publish',['fit_inputs']),('dependency_scan',['fit_and_publish'])]
            first_paths={name:first.stage(name,deps,lambda name=name:configuration_binding(before,name),action) for name,deps in plan}
            second=Runtime(root,'config-test',resume=True)
            second_paths={name:second.stage(name,deps,lambda name=name:configuration_binding(after,name),action) for name,deps in plan}
            for name in ('task/T1/native','task/T1/score','se_generation'):self.assertEqual(first_paths[name],second_paths[name])
            for name in ('fit_inputs','fit_and_publish','dependency_scan'):self.assertNotEqual(first_paths[name],second_paths[name])

    def test_raw_task_mapping_and_shared_capacity_files_drive_revisions(self):
        # Only control-flow fixtures: these files are not native schema/OWL inputs.
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);inputs=root/'inputs';inputs.mkdir()
            for task in ('T1','T3'):
                atomic_json(inputs/(task+'-mapping.json'),{'synthetic_mapping':1})
                atomic_json(inputs/(task+'-scene.json'),{'synthetic_capacity':1})
            plan=[('task/T1/native',[]),('task/T1/score',['task/T1/native']),
                ('task/T3/native',[]),('task/T3/score',['task/T3/native']),
                ('joint_network',['task/T1/score','task/T3/score']),('source_package',['joint_network'])]
            def action(path):
                (path/'payload').write_text('synthetic',encoding='utf-8');return ['payload'],[]
            def binding(name):
                files=[]
                if name.endswith('/native'):
                    task=name.split('/')[1];files=[inputs/(task+'-mapping.json'),inputs/(task+'-scene.json')]
                return dict(config=configuration_binding(config(),name),files={p.name:file_hash(p) for p in files})
            def execute(resume):
                rt=Runtime(root/'run','file-test',resume=resume)
                return {name:rt.stage(name,deps,lambda name=name:binding(name),action) for name,deps in plan}
            first=execute(False)
            atomic_json(inputs/'T1-mapping.json',{'synthetic_mapping':2})
            second=execute(True)
            self.assertNotEqual(first['task/T1/native'],second['task/T1/native'])
            self.assertEqual(first['task/T3/native'],second['task/T3/native'])
            self.assertNotEqual(first['joint_network'],second['joint_network'])
            for task in ('T1','T3'):atomic_json(inputs/(task+'-scene.json'),{'synthetic_capacity':2})
            third=execute(True)
            for name in ('task/T1/native','task/T3/native','joint_network','source_package'):
                self.assertNotEqual(second[name],third[name])


class ReadinessTests(unittest.TestCase):
    def usage(self,path):return SimpleNamespace(free=16*GIB,total=32*GIB)

    def test_low_disk_blocks_and_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/'new-run'
            result=launch_readiness(config(),output,usage=lambda _:SimpleNamespace(free=3*GIB,total=32*GIB))
            self.assertIn('insufficient_disk_reservation',result['blockers']);self.assertFalse(output.exists())

    def test_fresh_existing_directory_and_uncertain_owner_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            self.assertIn('fresh_output_directory_already_exists',launch_readiness(config(),root,usage=self.usage)['blockers'])
            atomic_json(root/'lock_owner.json',{'state':'held','pid':999999})
            self.assertIn('writer_or_child_process_state_uncertain',launch_readiness(config(),root,resume=True,usage=self.usage)['blockers'])

    def test_disk_policy_is_explicit_not_inferred_from_one_case(self):
        small=config();large=deepcopy(small);large['simulation']['repetitions']=20;large['fit']['starts']=64
        self.assertEqual(required_free_bytes(large),required_free_bytes(small))
        large['resources']['startup_min_free_bytes']=1024
        self.assertEqual(required_free_bytes(large),1024)
        with tempfile.TemporaryDirectory() as tmp:
            result=launch_readiness(large,Path(tmp)/'new',usage=lambda _:SimpleNamespace(free=2048,total=4096))
            self.assertFalse(result['blockers'])
            self.assertEqual(result['disk']['adequacy'],'not_established_by_threshold_check')

    def test_released_owner_does_not_override_uncertain_child_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with run_lock(root):pass
            journal=root/'stages/test/r0001/worker.process.json';journal.parent.mkdir(parents=True)
            atomic_json(journal,dict(state='attached_before_execution',pid=123))
            self.assertIn('unresolved_child_process_journal',launch_readiness(config(),root,resume=True,usage=self.usage)['blockers'])
            with self.assertRaises(ValueError):
                with run_lock(root):self.fail('uncertain child must block even with released parent metadata')

    def test_released_flag_without_creation_identity_cannot_authorize_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);atomic_json(root/'lock_owner.json',{'state':'released'})
            original=(root/'lock_owner.json').read_bytes()
            with self.assertRaises(ValueError):
                with run_lock(root):self.fail('incomplete writer identity must block')
            self.assertEqual((root/'lock_owner.json').read_bytes(),original)


class SourceLayerTests(unittest.TestCase):
    def fixture(self,root):
        stages_={name:{'revision':name} for name in ('source_package','capability_facts','task_output_structure','se_generation','fit_and_publish')}
        source=root/'source_package/payload';source.mkdir(parents=True)
        atomic_json(source/'integrity_report.json',dict(status='pending_current_consumer_recheck',scope='synthetic fixture'))
        publish(source,['integrity_report.json']);sha=file_hash(source/'publication_manifest.json')
        def record(consumer):return dict(status='passed',consumer=consumer,source_publication_sha256=sha,scope='synthetic fixture only')
        atomic_json(root/'source_package/source_acceptance.json',record('source_package_outer_acceptance'))
        for stage in ('capability_facts','task_output_structure','se_generation','fit_and_publish'):
            path=root/stage/('payload/base/source_consumer_verification.json' if stage=='fit_and_publish' else
                'payload/projection.json' if stage=='capability_facts' else 'payload/source_consumer_verification.json')
            path.parent.mkdir(parents=True,exist_ok=True)
            atomic_json(path,dict(source_consumer_verification=record(stage)) if stage=='capability_facts' else record(stage))
        return SimpleNamespace(root=root,used=stages_)

    def test_internal_pending_is_not_upgraded_by_outer_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=source_verification_layers(self.fixture(Path(tmp)))
            self.assertEqual(result['internal_or_historical_record']['evidence']['status'],'pending_current_consumer_recheck')
            self.assertEqual(result['current_outer_acceptance']['evidence']['status'],'passed')
            self.assertEqual(len(result['fdna_consumer_rechecks']),4)

    def test_failed_consumer_is_not_hidden_by_successful_outer_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt=self.fixture(Path(tmp));path=Path(tmp)/'se_generation/payload/source_consumer_verification.json'
            record=parse(path.read_bytes());record['status']='failed';atomic_json(path,record)
            with self.assertRaises(ValueError):source_verification_layers(rt)

    def test_fast_consumers_use_published_projection_without_rebuilding_bundle(self):
        from fdna.formation_task_outputs import load_checked_projection
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            rt=self.fixture(root)
            source=root/'source_package/payload'
            projection=root/'capability_facts/payload/projection.json'
            with patch('fdna.formation_task_outputs.load_bundle',side_effect=AssertionError('reloaded source')):
                for stage in ('task_output_structure','se_generation','fit_and_publish'):
                    records=[]
                    load_checked_projection(projection,source,root,production_fast=True,
                                            consumer=stage,verification_records=records)
                    self.assertEqual(records[0]['status'],'skipped')
                    audit=root/stage/'payload'
                    if stage=='fit_and_publish':audit=audit/'base'
                    atomic_json(audit/'source_consumer_verification.json',records[0])
            layers=source_verification_layers(rt,production_fast=True)
            self.assertEqual([row['verification']['status'] for row in layers['fdna_consumer_rechecks']],
                             ['passed','skipped','skipped','skipped'])
            with self.assertRaises(ValueError):
                source_verification_layers(rt)
            (source/'publication_manifest.json').write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'source binding'):
                load_checked_projection(projection,source,root,production_fast=True)


class GenericInputPreflightTests(unittest.TestCase):
    def fixture(self,root):
        from tests.test_primary_standby import primary_source
        from tests.test_capacity_execution import configure
        from task_flow.contracts import canonical_sha256
        source,_=primary_source(prefix='workshop-')
        scene=source['input_snapshot']['scene'];settings=source['input_snapshot']['config']
        for artifact in scene['artifacts']:artifact['attributes']['physical_id']=artifact['id']
        codes={'insight':'R','coordination':'D','manifestation':'A'}
        configure(scene,{a['id']:codes[a['role']] for a in scene['artifacts']})
        scene['contexts']=[];scene['resource_groups']=[]
        original=ROOT/'task_flow/examples/observatory_multistage'
        scene['knowledge']=parse((original/'scene.json').read_bytes())['knowledge']
        settings['budgets']['chains_per_task']=19
        settings['execution']['routing']['direct_latency_s']=.02
        mapping=parse((original/'mapping.json').read_bytes())
        mapping['format_version']='task-flow-team-mapping-1.0';mapping['evaluation']['mode']='feasibility_only'
        inputs=root/'different-input-directory';task_ids=[]
        for target,identity in [('Alpha','mission-observe'),('Beta','mission-act')]:
            directory=inputs/target;directory.mkdir(parents=True)
            doc=deepcopy(scene);task=deepcopy(doc['tasks'][0]);task.update(id=identity,target=target,start_s=2.5);doc['tasks']=[task]
            def replace(value):
                if isinstance(value,dict):return {k:replace(v) for k,v in value.items()}
                if isinstance(value,list):return [replace(v) for v in value]
                return target if value=='North-Rift' else value
            catalog=replace(parse((original/'catalog-1.json').read_bytes()))
            request=replace(parse((original/'request-1.json').read_bytes()))
            request['catalog_sha256']=canonical_sha256(catalog)
            documents=dict(scene=doc,mapping=mapping,config=settings,catalog=catalog,request=request,
                jobs=dict(format_version='task-flow-design-jobs-1.0',jobs=[dict(task_id=identity,catalog_file='catalog.json',request_file='request.json')]))
            for name,value in documents.items():atomic_json(directory/(name+'.json'),value)
            task_ids.append(identity)
        rule=parse((ROOT/'docs/task-flow/formation-output-rules-v1.json').read_bytes())
        rule['scope'].update(tasks=task_ids,scenario='synthetic-workshop',input_scope='workshop_fixture_v1')
        rule['approval'].update(reviewed_by='unit-test-only',basis='Synthetic preflight fixture, no actual source approval')
        rule_path=root/'synthetic-rule.json';atomic_json(rule_path,rule)
        cfg=config();cfg.update(inputs=inputs.relative_to(ROOT).as_posix(),tasks=['Alpha','Beta'],candidate_cap=19,joint_budget=71,
            input_scope='workshop_fixture_v1',scenario='synthetic-workshop',rules=rule_path.relative_to(ROOT).as_posix(),
            report={'example_task':'mission-act'},resources=dict(startup_min_free_bytes=4096,stage_min_free_bytes=1024,basis='synthetic tiny-case budget'))
        return cfg

    def test_non_case_task_ids_paths_budgets_and_knowledge_pass_static_preflight(self):
        # Uses small tracked synthetic fixtures; does not load local 60-aircraft
        # data, run HermiT or claim these inputs completed an analysis run.
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as tmp:
            cfg=self.fixture(Path(tmp));checked=preflight(cfg)
            self.assertEqual(checked['task_ids'],{'Alpha':'mission-observe','Beta':'mission-act'})
            self.assertFalse(any(p.name=='formation-moonwell-v1.ttl' for p in checked['knowledge']))
            self.assertEqual(required_free_bytes(cfg),4096)
            cfg['input_scope']='unapproved-other-scope'
            with self.assertRaises(ValueError):preflight(cfg)


class GenericPlotScopeTests(unittest.TestCase):
    def test_more_than_fifteen_tasks_are_not_truncated_or_relabelled(self):
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        from fdna.formation_dependency_sweep import make_plots
        nodes=[];edges=[];series=[]
        for index in range(16):
            task='mission-'+chr(ord('A')+index)
            own=[]
            for role in ('insight','coordination','manifestation'):
                identity=task+'-'+role;own.append(identity)
                nodes.append(dict(id=identity,task_id=task,role=role,artifact_id=role+'-'+str(index)))
            edges.extend([dict(feeder=own[0],receiver=own[1]),dict(feeder=own[1],receiver=own[2])])
            series.append(dict(model='base',group='normal',task_id=task,source=own[0],target=own[2],
                kind='propagated_response',grid_y=[0,100],inside_affected_training_support=[True,True]))
        captured=[];original=plt.subplots
        def subplots(*args,**kwargs):
            result=original(*args,**kwargs);captured.append(result);return result
        with tempfile.TemporaryDirectory() as tmp,patch.object(plt,'subplots',side_effect=subplots):
            figures=make_plots(Path(tmp),[0,100],series,nodes,dict(nodes=[n['id'] for n in nodes],edges=edges))
            self.assertEqual(captured[0][1].shape,(6,3))
            self.assertEqual(captured[0][1][5,0].get_title(),'mission-P')
            self.assertFalse(captured[0][1][5,1].get_visible())
            self.assertIn('48 task-output states / 32 supply edges',captured[1][1].get_title())
            self.assertEqual(len(figures),2)
            self.assertTrue(all(name.endswith('.pdf') and (Path(tmp)/name).is_file() for name in figures))


class ActualProcessBoundaryTests(unittest.TestCase):
    def invoke(self,root,mode):
        return subprocess.run([sys.executable,'-B','-m','tests.formation_runtime_probe','--root',str(root),'--mode',mode],
            cwd=ROOT,capture_output=True,text=True,encoding='utf-8',timeout=30,env=dict(os.environ,PYTHONUTF8='1'))

    def test_normal_failure_releases_lock_and_new_attempt_keeps_published_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';first=self.invoke(root,'fail');self.assertEqual(first.returncode,3,first.stderr)
            prefix=root/'stages/prefix/r0001/value.json';sha=file_hash(prefix)
            self.assertEqual(parse((root/'lock_owner.json').read_bytes())['state'],'released')
            second=self.invoke(root,'resume');self.assertEqual(second.returncode,0,second.stderr+second.stdout)
            self.assertEqual(file_hash(prefix),sha);self.assertFalse((root/'stages/prefix/r0002').exists())
            self.assertTrue((root/'stages/later/r0002/value.json').exists())
            self.assertTrue((root/'stages/later/r0001/failure.json').exists())

    def test_hard_process_exit_leaves_partial_unpublished_and_resume_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';first=self.invoke(root,'crash');self.assertEqual(first.returncode,17,first.stderr)
            before=(root/'commit.json').read_bytes();self.assertNotIn('later',parse(before)['stages'])
            second=self.invoke(root,'resume');self.assertEqual(second.returncode,3,second.stderr)
            self.assertIn('crash-uncertain',second.stdout);self.assertEqual((root/'commit.json').read_bytes(),before)
            self.assertFalse((root/'stages/later/r0002').exists())

    def test_live_process_excludes_second_writer_for_same_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run'
            process=subprocess.Popen([sys.executable,'-B','-m','tests.formation_runtime_probe','--root',str(root),'--mode','hold'],
                cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',
                env=dict(os.environ,PYTHONUTF8='1'))
            try:
                self.assertEqual(process.stdout.readline().strip(),'READY')
                identity=(root/'lock_owner.json').read_bytes()
                second=self.invoke(root,'resume');self.assertEqual(second.returncode,3,second.stderr)
                self.assertIn('already locked',second.stdout);self.assertEqual((root/'lock_owner.json').read_bytes(),identity)
                self.assertFalse((root/'stages/up/r0002').exists())
                process.communicate('\n',timeout=15);self.assertEqual(process.returncode,0)
            finally:
                if process.poll() is None:process.kill();process.communicate(timeout=10)

    @unittest.skipUnless(os.name=='nt','Windows Job Object production boundary')
    def test_parent_exit_does_not_release_a_live_descendant_writer(self):
        from workflow_tools.formation_process import run_supervised
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            code="import subprocess,sys; subprocess.Popen([sys.executable,'-B','-c','import time; time.sleep(60)']); print('child-started',flush=True)"
            result=run_supervised([sys.executable,'-B','-c',code],root/'child.log',root/'child.process.json',cwd=root)
            self.assertEqual(result,0)
            record=parse((root/'child.process.json').read_bytes())
            self.assertEqual(record['state'],'quiescent');self.assertEqual(record['active_processes'],0)
            self.assertGreater(record['total_processes'],1)

    def test_uncertain_child_cleanup_does_not_release_durable_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with self.assertRaises(ProcessStateUncertain):
                with run_lock(root):raise ProcessStateUncertain('injected inability to query child job')
            self.assertEqual(parse((root/'lock_owner.json').read_bytes())['state'],'uncertain')
            with self.assertRaises(ValueError):
                with run_lock(root):self.fail('must block')

    @unittest.skipUnless(os.name=='nt','Windows suspended-launch boundary')
    def test_child_cannot_write_before_successful_job_attachment(self):
        from workflow_tools.formation_process import run_supervised,WindowsJob
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            script="from pathlib import Path; Path('should-not-exist').write_text('unsafe launch')"
            with patch.object(WindowsJob,'attach',side_effect=OSError('injected assignment failure')):
                with self.assertRaises(OSError):
                    run_supervised([sys.executable,'-B','-c',script],root/'child.log',root/'child.process.json',cwd=root)
            self.assertFalse((root/'should-not-exist').exists())
            self.assertEqual(parse((root/'child.process.json').read_bytes())['state'],'quiescent')


if __name__=='__main__':unittest.main()

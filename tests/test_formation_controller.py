"""Synthetic controller boundaries. No formal run or mocked OWL acceptance."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fdna.formation_source import parse,file_hash
from fdna.formation_publication import publish,verify
from fdna.formation_fit_inputs import prepare
from fdna.formation_acceptance import audit_samples
from fdna.formation_simulation import configuration,run
from fdna.workflow_common import dumps,write_bundle
from workflow_tools.formation_runtime import Runtime,run_lock,atomic_json
from workflow_tools.run_formation_analysis import warning
from tests.test_formation_simulation import fixture
from fdna.formation_rules import instantiate,checked_instance
from fdna.formation_task_outputs import compile_review


class PublicationTests(unittest.TestCase):
    def test_publish_rejects_archive_changed_after_inspection(self):
        from fdna import formation_publication as publication
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            archive=root/'evidence.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr('native.json','{}')
            verify=publication._verify

            def replace_then_verify(*args, **kwargs):
                with zipfile.ZipFile(archive,'w') as z:z.writestr('native.json','[]')
                return verify(*args, **kwargs)

            with patch.object(publication,'_verify',side_effect=replace_then_verify):
                with self.assertRaisesRegex(ValueError,'publication mismatch'):
                    publication.publish(root,['evidence.zip'])

    def test_missing_required_output_cannot_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'incidental.json').write_text('{}')
            with self.assertRaises(ValueError):publish(root,['required.json'])
            self.assertFalse((root/'publication_manifest.json').exists())

    def test_whitelist_and_byte_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'a').write_bytes(b'1');(root/'incidental').write_bytes(b'2')
            publish(root,['a']);manifest=verify(root,['a'])
            self.assertNotIn('incidental',manifest['files'])
            (root/'a').write_bytes(b'9')
            with self.assertRaises(ValueError):verify(root,['a'])

    def test_archive_entry_coverage_and_crc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with zipfile.ZipFile(root/'evidence.zip','w') as z:z.writestr('native.json','{}')
            publish(root,['evidence.zip'])
            m=verify(root,['evidence.zip'])
            self.assertIn('native.json',m['files']['evidence.zip']['entries'])
            with zipfile.ZipFile(root/'evidence.zip','w') as z:z.writestr('other.json','{}')
            with self.assertRaises(ValueError):verify(root,['evidence.zip'])

    def test_archive_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with zipfile.ZipFile(root/'bad.zip','w') as z:z.writestr('../escape','x')
            with self.assertRaises(ValueError):publish(root,['bad.zip'])


class RuntimeTests(unittest.TestCase):
    def action(self,path):
        (path/'answer.json').write_text('{"answer":42}',encoding='utf-8')
        return ['answer.json'],[]

    def test_failed_partial_revision_is_never_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';rt=Runtime(root,'test')
            def fail(path):
                self.action(path);raise RuntimeError('injected after payload')
            with self.assertRaises(RuntimeError):rt.stage('up',[],lambda:{'v':1},fail)
            self.assertNotIn('up',parse((root/'commit.json').read_bytes())['stages'])
            rt=Runtime(root,'test',resume=True)
            result=rt.stage('up',[],lambda:{'v':1},self.action)
            self.assertEqual(result.name,'r0002')
            self.assertTrue((root/'stages/up/r0001/answer.json').exists())

    def test_complete_revision_reused_without_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';rt=Runtime(root,'test');first=rt.stage('up',[],lambda:{'v':1},self.action)
            again=Runtime(root,'test',resume=True)
            with patch.object(self,'action',side_effect=AssertionError('must not generate')):
                self.assertEqual(again.stage('up',[],lambda:{'v':1},self.action),first)

    def test_dependency_change_invalidates_only_descendants(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';rt=Runtime(root,'test')
            rt.stage('a',[],lambda:1,self.action);rt.stage('b',['a'],lambda:1,self.action)
            unrelated=rt.stage('c',[],lambda:1,self.action)
            again=Runtime(root,'test',resume=True)
            again.stage('a',[],lambda:2,self.action)
            current=parse((root/'commit.json').read_bytes())['stages']
            self.assertNotIn('b',current);self.assertIn('c',current)
            self.assertEqual(again.stage('c',[],lambda:1,self.action),unrelated)
            self.assertEqual(again.stage('b',['a'],lambda:1,self.action).name,'r0002')

    def test_tampered_output_uses_new_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';rt=Runtime(root,'test');first=rt.stage('up',[],lambda:1,self.action)
            (first/'answer.json').write_text('bad')
            again=Runtime(root,'test',resume=True)
            self.assertEqual(again.stage('up',[],lambda:1,self.action).name,'r0002')

    def test_failed_atomic_commit_does_not_publish_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'run';rt=Runtime(root,'test')
            import workflow_tools.formation_runtime as module
            real=module.os.replace
            def replace(src,dst):
                if Path(dst)==root/'commit.json' and '"up"' in Path(src).read_text():raise PermissionError('file occupied')
                real(src,dst)
            with patch.object(module.os,'replace',side_effect=replace):
                with self.assertRaises(PermissionError):rt.stage('up',[],lambda:1,self.action)
            self.assertNotIn('up',parse((root/'commit.json').read_bytes())['stages'])

    def test_input_changed_during_stage_blocks_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt=Runtime(Path(tmp)/'run','test');state=[1]
            def action(path):state[0]=2;return self.action(path)
            with self.assertRaises(ValueError):rt.stage('up',[],lambda:state[0],action)
            self.assertNotIn('up',parse(rt.authority.read_bytes())['stages'])

    def test_partial_run_cannot_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt=Runtime(Path(tmp)/'run','test');rt.stage('a',[],lambda:1,self.action)
            with self.assertRaises(ValueError):rt.finish(['a','b'],{})
            self.assertIsNone(parse(rt.authority.read_bytes())['final'])

    def test_uncertain_crash_owner_blocks_takeover(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);atomic_json(root/'lock_owner.json',{'state':'held','pid':999999})
            with self.assertRaises(ValueError):
                with run_lock(root):self.fail('must not take over')

    def test_lock_release_allows_explicit_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with run_lock(root):pass
            with run_lock(root):pass
            self.assertEqual(parse((root/'lock_owner.json').read_bytes())['state'],'released')

    def test_unknown_or_unapproved_warning_is_blocked(self):
        config={'experiment_id':'test','allowed_warnings':['NEGATIVE_EXTRAPOLATION']}
        with self.assertRaises(ValueError):warning(config,'UNKNOWN','fit',{})
        with self.assertRaises(ValueError):warning(config,'SEARCH_BOUNDED','joint',{})
        self.assertEqual(warning(config,'NEGATIVE_EXTRAPOLATION','scan',{})['decision'],'allowed')


class FitInputTests(unittest.TestCase):
    def test_fresh_topology_and_sample_bindings(self):
        net,side=fixture();cfg=configuration(net,side,repetitions=1);generated=run(net,side,cfg)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write_bundle(root/'structure',{'network.json':dumps(net)})
            write_bundle(root/'samples',{'samples.json':dumps(generated['rows'])})
            protocol=prepare(root/'structure',root/'samples/samples.json',root/'configs',starts=2,max_nfev=100)
            self.assertEqual(protocol['samples_sha256'],file_hash(root/'samples/samples.json'))
            delta=parse((root/'configs/free_delta_config.json').read_bytes())
            self.assertEqual(set(delta['models']['free_delta']['delta_bounds']),{e['receiver'] for e in net['edges']})
            self.assertEqual(delta['models']['free_delta']['output_policy'],'no_clipping')
            self.assertEqual(audit_samples(net,side,cfg,generated)['status'],'passed')

    def test_split_leakage_rejected(self):
        net,side=fixture();generated=run(net,side,configuration(net,side,repetitions=1))
        rows=generated['rows'];other=next(r for r in rows[1:] if r['base_case_id']==rows[0]['base_case_id'])
        other['split']='holdout' if rows[0]['split']=='train' else 'train'
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write_bundle(root/'structure',{'network.json':dumps(net)})
            write_bundle(root/'samples',{'samples.json':dumps(rows)})
            with self.assertRaises(ValueError):prepare(root/'structure',root/'samples/samples.json',root/'configs')

    def test_independent_clean_reference_rejects_changed_sample(self):
        net,side=fixture();cfg=configuration(net,side,repetitions=1);generated=run(net,side,cfg)
        generated['rows'][0]['predictor_values']['D0']+=.1
        with self.assertRaises(ValueError):audit_samples(net,side,cfg,generated)


class RuleBoundaryTests(unittest.TestCase):
    def facts(self):
        from tests.test_formation_task_outputs import source
        projection=source()
        a=deepcopy(projection['facts']['stages'][-1])
        a.update(step_id='s3',activity_id='act',role='manifestation')
        a['capabilities'][0].update(capability_uri='urn:test:act',artifact_id='A3',physical_id='uid-3',node_id='synthetic-A')
        projection['facts']['stages'].append(a)
        message=deepcopy(projection['facts']['communications'][0])
        message.update(message_index=1,path=['D2','A3'],physical_path=['uid-2','uid-3'],classification='direct')
        message['execution'].update(stage_index=2,from_member='D2',to_member='A3',route={'via':[],'source_refs':['test']})
        projection['facts']['communications'].append(message)
        projection['capacity_binding']={'independent_recheck':'passed','scope':'synthetic-fixture-only'}
        policy=parse((Path(__file__).resolve().parents[1]/'docs/task-flow/formation-output-rules-v1.json').read_bytes())
        policy['scope'].update(scenario=projection['scenario'],tasks=['task-1'])
        projection['input_scope']=policy['scope']['input_scope']
        policy['approval'].update(reviewed_by='synthetic-test',basis='Artificial test policy; not an actual source approval')
        for stage in projection['facts']['stages']:
            policy['roles'][stage['role']].update(activity=stage['activity_id'],capability_uri=stage['capabilities'][0]['capability_uri'])
        return projection,policy

    def test_rule_reuse_rebinds_current_facts_and_preserves_legacy_gate(self):
        projection,rule=self.facts();envelope=instantiate(projection,rule)
        network,model,side=compile_review(projection,envelope)
        self.assertEqual(len(network['nodes']),3);self.assertEqual(len(network['edges']),2)
        self.assertIn('rule_approval',side)
        other=deepcopy(projection);other['metadata_only_change']='new invocation'
        rebound=instantiate(other,rule)
        self.assertNotEqual(envelope['fact_verification'],rebound['fact_verification'])
        with self.assertRaises(ValueError):checked_instance(other,envelope)
        self.assertEqual(compile_review(other,rebound)[0]['nodes'],network['nodes'])

    def test_task_local_role_bindings_are_exact_and_versioned(self):
        projection,rule=self.facts()
        task,=rule['scope']['tasks']
        for spec in rule['roles'].values():
            spec['capability_by_task']={task:spec.pop('capability_uri')}
        with self.assertRaises(ValueError):
            instantiate(projection,rule)
        rule['format_version']='formation-output-rules-1.1'
        review=instantiate(projection,rule)
        checked_instance(projection,review)
        for wrong in ({}, {task:'urn:unexpected'}, {task:'*'}, {task:'', 'other':'urn:new'}):
            copy=deepcopy(rule)
            next(iter(copy['roles'].values()))['capability_by_task']=wrong
            with self.subTest(binding=wrong),self.assertRaises(ValueError):
                instantiate(projection,copy)

    def test_new_capability_and_new_task_are_not_implicitly_approved(self):
        projection,rule=self.facts();projection['facts']['stages'][0]['capabilities'][0]['capability_uri']='urn:new:capability'
        with self.assertRaises(ValueError):instantiate(projection,rule)
        projection,rule=self.facts();rule['scope']['tasks'].append('task-2')
        with self.assertRaises(ValueError):instantiate(projection,rule)

    def test_unverified_capacity_or_modified_metric_blocks(self):
        projection,rule=self.facts();projection['capacity_binding']['independent_recheck']='failed'
        with self.assertRaises(ValueError):instantiate(projection,rule)
        projection,rule=self.facts();rule['roles']['insight']['metric_definition']='different meaning'
        with self.assertRaises(ValueError):instantiate(projection,rule)

    def test_input_scope_is_generic_but_not_implicitly_extended(self):
        projection,rule=self.facts()
        projection['input_scope']='other-approved-fixture'
        with self.assertRaises(ValueError):instantiate(projection,rule)
        rule['scope']['input_scope']='other-approved-fixture'
        self.assertEqual(instantiate(projection,rule)['fact_verification']['status'],'passed')


class JointCollectionTests(unittest.TestCase):
    def test_union_task_paths_and_independent_capacity_select_feasible_alternative(self):
        from tests.test_capacity_execution import fixture_scene,message_chain
        from workflow_tools.formation_native import joint
        scene=fixture_scene()
        scene.update(tasks=[],contexts=[],links=[],dependencies=[])
        scene['policies'].update(network_search_method='branch_and_bound',max_network_combinations=1000,
            max_network_search_nodes=1000,cost_unit='test')
        def candidate(task,start,score,cid):
            c=message_chain(scene,task,'D26','A173',['C17'],start,start+1)
            c.update(id=cid,candidate_id=cid,score=score,start_s=start,end_s=start+1,metrics={'cost':1})
            c['plan']['members']={'relay':['C17'],'coordination':['D26'],'manifestation':['A173']}
            return c
        groups=[[candidate('job-T1',0,1.,'c1')],
                [candidate('job-T3',0,1.,'c2'),candidate('job-T3',1,.4,'c3')]]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);native=[];scored=[]
            for target,pool in zip(['T1','T3'],groups):
                n=root/target/'native';s=root/target/'score';doc=deepcopy(scene)
                doc['tasks']=[{'id':'job-'+target,'target':target}]
                doc['contexts']=[{'task':'job-'+target,'synthetic':True}]
                doc['links']=[{'from':target,'to':'test-endpoint','synthetic':True}]
                write_bundle(n,{'team_report.json':dumps(dict(input_snapshot=dict(scene=doc,mapping={'communication_model':'directed','mapping_id':target}),
                    candidates={c['id']:c for c in pool},candidate_search_complete=True))})
                write_bundle(s,{'candidates.json':dumps(pool),'source_binding.json':dumps(dict(native_report_sha256=file_hash(n/'team_report.json')))})
                native.append(n);scored.append(s)
            joint(['T1','T3'],native,scored,root/'joint',500)
            selected=parse((root/'joint/selected_network.json').read_bytes())['network']['chains']
            self.assertEqual(selected,['c1','c3'])
            shared=parse((root/'joint/resource_scene.json').read_bytes())
            self.assertEqual(len(shared['contexts']),2);self.assertEqual(len(shared['links']),2)
            self.assertEqual(shared['policies']['max_network_search_nodes'],1000)
            self.assertEqual(parse((root/'joint/search_config.json').read_bytes())['max_network_search_nodes'],500)
            self.assertTrue(parse((root/'joint/capacity_audit.json').read_bytes())['feasible'])
            # Alternative implementation still runs the independent final audit.
            from task_flow.capacity_execution import reference_attachment
            from task_flow.capacity_reference import reference_evaluate
            with (patch('task_flow.capacity_execution.reference_attachment',wraps=reference_attachment) as attachments,
                  patch('task_flow.capacity_reference.reference_evaluate',wraps=reference_evaluate) as evaluator):
                joint(['T1','T3'],native,scored,root/'incremental',500,resource_check='incremental_v1')
                self.assertEqual(attachments.call_count,2)
                self.assertGreaterEqual(evaluator.call_count,3)
            for name in ('selected_network.json','selected_chains.json','capacity_audit.json','verification.json'):
                self.assertEqual(parse((root/'joint'/name).read_bytes()),parse((root/'incremental'/name).read_bytes()))
            diag=parse((root/'incremental/resource_check_diagnostics.json').read_bytes())
            self.assertEqual(diag['mode'],'incremental_v1');self.assertEqual(diag['final_depth'],0)
            self.assertEqual(parse((root/'incremental/search_config.json').read_bytes())['resource_check'],'incremental_v1')


if __name__=='__main__':unittest.main()

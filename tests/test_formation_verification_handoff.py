"""Synthetic publication/identity boundaries; no claim of real OWL acceptance."""
from copy import deepcopy
from pathlib import Path
import json
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

from fdna.formation_source import parse,file_hash
from fdna.workflow_common import dumps
from task_flow.team_optimization import run_team_optimization
from task_flow.team_optimization_verify import verify_team_optimization
from tests.test_primary_standby import primary_source
from workflow_tools.formation_native import PublishedNativeVerifier,score
from workflow_tools.formation_runtime import Runtime,atomic_json
from workflow_tools.run_formation_analysis import ROOT

CHECK=dict(status='passed',scope='listed_plans_chains_and_networks_with_fresh_OWL_and_flow_replay',
    search_coverage_certified=False,optimality='not_run')


def publish_fixture_files(revision,source):
    payload=revision/'payload';payload.mkdir()
    (payload/'team_report.json').write_text(dumps(source),encoding='utf-8')
    names=['summary.md']
    for i in range(1,len(source['analyses'])+1):
        names.extend('analysis-%03d-'%i+n for n in ('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl'))
    for name in names:(payload/name).write_text('synthetic publication boundary only',encoding='utf-8')
    return ['payload/team_report.json',*('payload/'+n for n in names)],[]


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/'tmp')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.input=self.root/'knowledge.ttl';self.input.write_text('synthetic ontology')
        self.key=self.input.relative_to(ROOT).as_posix()
        self.code={'task_flow/team_verify.py':'synthetic-verifier-version'}
        self.env={'reasoner':'synthetic-HermiT-identity'}
        self.patches=[patch('workflow_tools.run_formation_analysis.code',return_value=self.code),
            patch('workflow_tools.run_formation_analysis.environment',return_value=self.env)]
        for p in self.patches:p.start();self.addCleanup(p.stop)
        self.source,_=primary_source('handoff-')
        self.source.update(independent_verification=deepcopy(CHECK),
            knowledge={'files':[{'path':self.key,'sha256':file_hash(self.input)}]},
            analyses=[{'owl_reasoning':{'status':'passed','engine':'HermiT'}}])
        self.runtime=Runtime(self.root/'run','synthetic-handoff')
        def action(revision):
            return publish_fixture_files(revision,self.source)
        self.action=action
        self.signature={'code':deepcopy(self.code),'files':{self.key:file_hash(self.input)},'environment':deepcopy(self.env)}
        self.revision=self.runtime.stage('task/example/native',[],lambda:deepcopy(self.signature),action)
        self.native=self.revision/'payload'

    def test_committed_handoff_and_score_arithmetic_still_independent(self):
        verifier=PublishedNativeVerifier(self.native)
        with patch('task_flow.team_verify.verify_teams',side_effect=AssertionError('unexpected fresh OWL')):
            result=run_team_optimization(self.source,source_verifier=verifier)
            audit=verify_team_optimization(result,source_verifier=verifier)
            self.assertEqual(audit['status'],'passed')
            mutations=[lambda r:r['evaluation']['candidates'][next(iter(r['evaluation']['candidates']))].update(score=-10),
                lambda r:r['evaluation']['pools'][0]['candidate_ids'].pop(),
                lambda r:r['raw_metrics'][next(iter(r['raw_metrics']))]['metrics'].update(cost=9999),
                lambda r:r['evaluation'].update(weights={'time':1,'accuracy':0,'cost':0}),
                lambda r:r['network'].update(score=9999)]
            for mutate in mutations:
                changed=deepcopy(result);mutate(changed)
                self.assertEqual(verify_team_optimization(changed,source_verifier=verifier)['status'],'failed')
            output=self.runtime.root/'stages/task/example/score/r0001/payload'
            score(self.native,output,reuse_native_verification=True)
        self.assertTrue(all(r['mode']=='reused_committed_native_verification' for r in verifier.records))
        binding=parse((output/'source_binding.json').read_bytes())
        self.assertFalse(binding['fresh_owl_verification'])
        self.assertEqual(len(binding['native_verification_handoff']),2)

    def test_fast_scoring_requires_matching_publication_and_records_skips(self):
        self.source['independent_verification'] = dict(status='skipped',scope='production_fast_duplicate_replay')
        output = self.runtime.root/'stages/task/example/score/fast/payload'
        self.signature['effective_config'] = dict(values=dict(mode='production'))
        regular = self.runtime.stage('task/regular/native',[],lambda:deepcopy(self.signature),self.action)
        with self.assertRaisesRegex(ValueError,'fast native policy'):
            score(regular/'payload', output, reuse_native_verification=True, mode='production_fast')
        self.signature['effective_config'] = dict(values=dict(mode='production_fast'))
        revision = self.runtime.stage('task/fast/native',[],lambda:deepcopy(self.signature),self.action)
        with patch('task_flow.team_verify.verify_teams',side_effect=AssertionError('unexpected replay')), \
             patch('task_flow.team_optimization_verify.verify_team_optimization',side_effect=AssertionError('unexpected audit')):
            score(revision/'payload',output,reuse_native_verification=True,mode='production_fast')
        self.assertEqual(parse((output/'verification.json').read_bytes())['status'],'skipped')
        binding=parse((output/'source_binding.json').read_bytes())
        self.assertFalse(binding['fresh_owl_verification'])
        self.assertEqual(binding['native_verification_handoff'][0]['mode'],'bound_fast_native_input')

    def test_general_validation_and_independent_audit_in_both_modes(self):
        from task_flow import team_evaluation, team_optimization_verify
        validate = team_evaluation.Draft202012Validator
        audit = team_optimization_verify.verify_team_optimization
        for mode, expected in [('development', 2), ('production', 1)]:
            output = self.runtime.root/'stages/task/example/score'/mode/'payload'
            with self.subTest(mode=mode), patch.object(team_evaluation, 'Draft202012Validator', wraps=validate) as checks, \
                    patch.object(team_optimization_verify, 'verify_team_optimization', wraps=audit) as verify, \
                    patch('task_flow.team_verify.verify_teams', side_effect=AssertionError('unexpected OWL replay')):
                score(self.native, output, reuse_native_verification=True, mode=mode)
                self.assertEqual(checks.call_count, expected)
                verify.assert_called_once()
                self.assertEqual(parse((output/'verification.json').read_bytes())['status'], 'passed')

    def test_loaded_report_cannot_accept_changed_candidate_or_stale_digest(self):
        raw=(self.native/'team_report.json').read_bytes()
        reference=parse(raw)
        digest=file_hash(self.native/'team_report.json')
        verifier=PublishedNativeVerifier(self.native,_loaded_report=(reference,digest))
        self.assertEqual(verifier(deepcopy(reference)),CHECK)
        changed=deepcopy(reference)
        changed['candidates'].clear()
        with self.assertRaisesRegex(ValueError,'candidate report differs'):
            verifier(changed)
        stale=PublishedNativeVerifier(self.native,_loaded_report=(reference,'stale'))
        with self.assertRaisesRegex(ValueError,'published input'):
            stale(deepcopy(reference))

    def test_dependency_and_reasoner_changes_force_fresh_verification(self):
        for kind in ('knowledge','verifier','reasoner'):
            with self.subTest(kind=kind):
                if kind=='knowledge':self.input.write_text('changed ontology or input')
                elif kind=='verifier':self.code['task_flow/team_verify.py']='upgraded'
                else:self.env['reasoner']='upgraded'
                with patch('task_flow.team_verify.verify_teams',return_value=CHECK) as fresh:
                    verifier=PublishedNativeVerifier(self.native)
                    self.assertEqual(verifier(self.source),CHECK);fresh.assert_called_once()
                    self.assertEqual(verifier.records[0]['mode'],'fresh_verification')
                self.input.write_text('synthetic ontology')
                self.code['task_flow/team_verify.py']='synthetic-verifier-version'
                self.env['reasoner']='synthetic-HermiT-identity'

    def test_candidate_input_and_policy_mutation_cannot_inherit_original_proof(self):
        for kind in ('candidate','input','policy'):
            changed=deepcopy(self.source)
            if kind=='candidate':changed['candidates'].pop(next(iter(changed['candidates'])))
            elif kind=='input':changed['input_snapshot']['jobs'][0]['task_id']='different'
            else:changed['input_snapshot']['scene']['policies']['max_network_search_nodes']=1
            with self.subTest(kind=kind),patch('task_flow.team_verify.verify_teams') as fresh:
                with self.assertRaises(ValueError):PublishedNativeVerifier(self.native)(changed)
                fresh.assert_not_called()

    def test_published_report_or_acceptance_tampering_blocks(self):
        for target in (self.native/'team_report.json',self.revision/'acceptance.json',
                       self.native/'analysis-001-reasoning_result.ttl'):
            original=target.read_bytes()
            target.write_bytes(original+b' ')
            with self.subTest(path=target),self.assertRaises(ValueError):
                PublishedNativeVerifier(self.native)(self.source)
            target.write_bytes(original)

    def test_missing_or_uncommitted_evidence_falls_back_not_passed_flag(self):
        for kind in ('missing_acceptance','uncommitted'):
            if kind=='missing_acceptance':
                path=self.revision/'acceptance.json';saved=path.read_bytes();path.unlink()
            else:
                path=self.runtime.authority;saved=path.read_bytes()
                authority=parse(saved);authority['stages']={};atomic_json(path,authority)
            with patch('task_flow.team_verify.verify_teams',return_value={'status':'failed'}) as fresh:
                self.assertEqual(PublishedNativeVerifier(self.native)(self.source)['status'],'failed')
                fresh.assert_called_once()
            path.write_bytes(saved)

    def test_incomplete_evidence_or_incompatible_contract_requires_fresh_checks(self):
        for kind in ('incomplete','contract','unbound_ontology'):
            runtime=Runtime(self.root/('other-'+kind),'synthetic-handoff')
            signature=deepcopy(self.signature)
            if kind=='unbound_ontology':signature['files']={}
            def action(path):
                required,_=publish_fixture_files(path,self.source)
                return (['payload/team_report.json'] if kind=='incomplete' else required),[]
            revision=runtime.stage('task/example/native',[],lambda:signature,action)
            verifier=PublishedNativeVerifier(revision/'payload')
            context=patch('workflow_tools.formation_runtime.VERSION','future-incompatible-contract') if kind=='contract' else patch.dict({}, {})
            with context,patch('task_flow.team_verify.verify_teams',return_value=CHECK) as fresh:
                self.assertEqual(verifier(self.source),CHECK);fresh.assert_called_once()
                self.assertEqual(verifier.records[0]['mode'],'fresh_verification')

    def test_score_failure_resume_keeps_native_and_rechecks_handoff(self):
        with self.assertRaises(RuntimeError):
            self.runtime.stage('task/example/score',['task/example/native'],lambda:{},
                lambda _:(_ for _ in ()).throw(RuntimeError('synthetic failure')))
        resumed=Runtime(self.runtime.root,'synthetic-handoff',resume=True)
        native=resumed.stage('task/example/native',[],lambda:deepcopy(self.signature),self.action)
        self.assertEqual(native,self.revision)
        def scoring(revision):
            score(native/'payload',revision/'payload',reuse_native_verification=True)
            return ['payload/verification.json','payload/source_binding.json'],[]
        with patch('task_flow.team_verify.verify_teams',side_effect=AssertionError('unexpected fresh OWL')):
            output=resumed.stage('task/example/score',['task/example/native'],lambda:{},scoring)
        self.assertEqual(output.name,'r0002')
        self.assertEqual(parse((output/'payload/verification.json').read_bytes())['status'],'passed')

    def test_standalone_defaults_still_run_both_fresh_checks(self):
        with (patch('task_flow.team_optimization.verify_teams',return_value=CHECK) as first,
              patch('task_flow.team_optimization_verify.verify_teams',return_value=CHECK) as second):
            result=run_team_optimization(self.source)
            self.assertEqual(verify_team_optimization(result)['status'],'passed')
            first.assert_called_once();second.assert_called_once()

    def test_output_in_another_run_cannot_inherit_native_verification(self):
        with patch('task_flow.team_verify.verify_teams',return_value=CHECK) as fresh:
            score(self.native,self.root/'different-run/stages/score/payload',reuse_native_verification=True)
            self.assertEqual(fresh.call_count,2)


class RealVerificationComparisonTests(unittest.TestCase):
    def test_archived_candidates_fresh_hermit_and_committed_handoff_agree(self):
        # Fresh real verification of archived synthetic candidates, NOT a new
        # native generation or the formal 15-task end-to-end acceptance.
        from workflow_tools.run_formation_analysis import code,environment
        from workflow_tools.team_optimization_demo import synthetic_registry
        with zipfile.ZipFile(ROOT/'docs/task-flow/complementary-team-phase1-evidence/full-run.zip') as archive:
            source=json.loads(archive.read('team_report.json'))
        registry=synthetic_registry(source)
        source['independent_verification']=deepcopy(CHECK)
        start=time.perf_counter()
        baseline=run_team_optimization(source,registry)
        baseline_audit=verify_team_optimization(baseline)
        fresh_seconds=time.perf_counter()-start
        self.assertEqual(baseline_audit['status'],'passed')
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as tmp:
            root=Path(tmp);runtime=Runtime(root/'run','real-verifier-comparison')
            dependencies={row['path']:file_hash(ROOT/row['path']) for row in source['knowledge']['files']}
            signature=dict(code=code('task_flow','design','adapters'),files=dependencies,environment=environment())
            def accepted(path):
                return publish_fixture_files(path,source)
            revision=runtime.stage('task/comparison/native',[],lambda:signature,accepted)
            verifier=PublishedNativeVerifier(revision/'payload')
            start=time.perf_counter()
            with patch('task_flow.team_verify.verify_teams',side_effect=AssertionError('redundant OWL')):
                reused=run_team_optimization(source,registry,source_verifier=verifier)
                reused_audit=verify_team_optimization(reused,source_verifier=verifier)
            handoff_seconds=time.perf_counter()-start
            for key in ('registry','raw_metrics','evaluation','network','selected_candidate_ids','source_verification'):
                self.assertEqual(reused[key],baseline[key],key)
            self.assertEqual(reused_audit,baseline_audit)
            print(f'Archived synthetic comparison: fresh={fresh_seconds:.3f}s, handoff={handoff_seconds:.3f}s',flush=True)


if __name__=='__main__':unittest.main()

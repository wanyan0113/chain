"""Private Run integration, synthetic scoring inputs, real stage/finish authority."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fdna.formation_source import parse, file_hash
from workflow_tools import score_audit_controller as ctrl
from workflow_tools.formation_runtime import atomic_json, ProcessStateUncertain
from task_flow.joint_identity import sha
from task_flow.team_optimization_verify import verify_team_optimization
from tests.test_primary_standby import primary_source, optimize


@unittest.skipUnless(os.name=='nt','requires Windows Job Object')
class Binding(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'run'
        self.source,_=primary_source(fixed=True)
        snapshot=self.source['input_snapshot']
        snapshot['scene']['tasks']=snapshot['scene']['tasks'][:1]
        snapshot['jobs']=snapshot['jobs'][:1]
        self.source['candidates']={k:v for k,v in self.source['candidates'].items()
                                  if v['task']==snapshot['jobs'][0]['task_id']}
        self.source['input_hash']=sha(snapshot)
        self.source['independent_verification']=dict(status='passed')
        self.task=snapshot['scene']['tasks'][0]['target']
        self.native=f'task/{self.task}/native'
        self.score=f'task/{self.task}/score'
        self.config=dict(experiment_id='audit-example',tasks=[self.task])
        if self._testMethodName=='test_missing_task':
            self.config['tasks'].append('omitted')
        self.limits=dict(attempts=3,seconds=40,memory_bytes=384*1024**2)
        self.runtime=ctrl.AuditRuntime(self.root,self.config,self.limits,until="joint_network")
        self.required=['input_preflight',self.native,self.score,'score_audit','joint_network']

    def stages(self,version=1):
        def write(folder,items):
            (folder/'payload').mkdir()
            for k,v in items.items():
                atomic_json(folder/'payload'/(k+'.json'),v)
            return ['payload/'+k+'.json' for k in items],[]
        self.runtime.stage('input_preflight',[],lambda:{},lambda r:write(r,dict(checked=True)))
        parent=self.runtime.stage(self.native,[],lambda:{},lambda r:write(r,dict(team_report=self.source)))
        def score(folder):
            def check(result):
                return verify_team_optimization(result,max_reference_combinations=1,
                    source_verifier=lambda r:result['source_verification'])
            result,review,events=ctrl.audit.measure_scoring(lambda:optimize(self.source),check)
            self.assertEqual(review['status'],'passed')
            digest=file_hash(parent/'payload/team_report.json')
            if self._testMethodName=='test_wrong_source':
                digest='0'*64
            items=dict(evaluation=result['evaluation'],raw_metrics=result['raw_metrics'],
                       verification=review,candidates=list(self.source['candidates']),
                       audit_events=dict(task=self.task,revision=folder.relative_to(self.root).as_posix(),
                            native_sha256=file_hash(parent/'payload/team_report.json'),
                            run_id=self.runtime.commit['run_id'],code=self.runtime.contract_id['code'],spans=events),source_binding=dict(native_report_sha256=digest))
            items['member-metrics']=result['registry']
            return write(folder,items)
        bound=self.runtime.scoring_inputs(self.task,lambda:dict(version=version))
        self.runtime.stage(self.score,[self.native],bound,score)

    def joint(self):
        def action(r):
            atomic_json(r/'result.json',dict(scope='fixture only'))
            return ['result.json'],[]
        self.runtime.stage('joint_network',[self.score,'score_audit'],lambda:{},action)

    def rejected(self):
        with self.assertRaises((ValueError,OSError,ProcessStateUncertain)):
            self.runtime.finish(self.required,{})
        self.assertIsNone(parse((self.root/'commit.json').read_bytes())['final'])
        self.assertFalse(list(self.root.glob('run_manifest-*.json')))

    def test_missing_task(self):
        self.stages()
        self.required=['input_preflight',self.native,self.score]
        self.assertEqual(set(self.required),set(self.runtime.used))
        self.rejected()

    def test_wrong_source(self):
        self.stages()
        with self.assertRaisesRegex(ValueError,'score source differs'):
            self.runtime.audit_scores()
        self.rejected()

    def test_revision_or_code(self):
        self.stages()
        self.runtime.audit_scores()
        with patch.object(ctrl,'identity',return_value='different'):
            self.rejected()
        self.stages(version=2)
        self.assertTrue(self.runtime.used[self.score]['revision'].endswith('r0002'))
        self.rejected()
        with self.assertRaisesRegex(ValueError,'audit source revision changed'):
            self.runtime.audit_scores()

    def test_pending(self):
        self.stages()
        with patch.object(ctrl.audit,'supervise',side_effect=ProcessStateUncertain('interrupted')):
            with self.assertRaises(ProcessStateUncertain):
                self.runtime.audit_scores()
        before=file_hash(self.runtime.ledger)
        with self.assertRaises(ProcessStateUncertain):
            ctrl.AuditRuntime(self.root,self.config,self.limits,until="joint_network",resume=True)
        self.assertEqual(before,file_hash(self.runtime.ledger))
        self.rejected()

    def test_missing_evidence(self):
        self.stages()
        stage=self.runtime.audit_scores()
        self.assertEqual(parse((stage/'evidence.json').read_bytes())['attempts'][0]['status'],'passed')
        (stage/'evidence.json').unlink()
        self.rejected()
        with self.assertRaises((ValueError,OSError)):
            ctrl.AuditRuntime(self.root,self.config,self.limits,until="joint_network",resume=True)

    def test_control(self):
        self.stages()
        self.runtime.audit_scores()
        self.runtime=ctrl.AuditRuntime(self.root,self.config,self.limits,until="joint_network",resume=True)
        self.stages()
        self.runtime.audit_scores()
        self.joint()
        self.runtime.finish(self.required,{})
        final=parse((self.root/'commit.json').read_bytes())['final']
        self.assertEqual(file_hash(self.root/final['path']),final['sha256'])
        self.assertEqual(len(parse(self.runtime.ledger.read_bytes())['attempts']),1)

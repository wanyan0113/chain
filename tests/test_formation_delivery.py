"""Read-only delivery semantics using local, disposable controller stages."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workflow_tools import formation_delivery as delivery
from workflow_tools.formation_runtime import Runtime, run_lock, atomic_json


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/'run'
        self.runtime = Runtime(self.root,'delivery-check')
        self.runtime.commit['experiment_definition'] = dict(
            tasks=['A'],until='joint_network',task_scheduler='pipeline_v1')

    def stage(self, name, parents, filename, value):
        def write(folder):
            (folder/'payload').mkdir()
            key='payload/'+filename+'.json'
            atomic_json(folder/key,value)
            return [key],[]
        return self.runtime.stage(name,parents,lambda:{},write)

    def build(self, score_status='passed', final=True):
        with run_lock(self.root):
            self.stage('input_preflight',[],'effective_config',dict(
                experiment_id='delivery-check',tasks=['A'],resources=dict(
                    startup_min_free_bytes=1,stage_min_free_bytes=1,basis='local test')))
            self.stage('task/A/native',[],'team_report',{})
            self.stage('task/A/score',['task/A/native'],'verification',dict(status=score_status))
            if final:
                self.stage('joint_network',['task/A/score'],'verification',dict(
                    status='passed',selected_task_coverage=True,capacity_reference_match=True,
                    network_search=dict(optimality='not_proven')))
                self.runtime.finish(list(self.runtime.used),dict(requested_scope='through_joint_network'))

    def test_snapshot_is_not_recovery(self):
        self.build()
        before={p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        result=delivery.summary(self.root)
        self.assertTrue(result['published'],result)
        self.assertEqual(result['audit'],'not_requested')
        self.assertEqual(result['search_optimality'],'not_proven')
        self.assertEqual(before,{p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        path=self.root/self.runtime.commit['final']['path']
        path.write_bytes(b'{}')
        invalid=delivery.summary(self.root)
        self.assertFalse(invalid['published'])
        self.assertTrue(invalid['final_present'])
        self.assertEqual(invalid['business'],'passed')
        self.assertEqual(invalid['recovery'],'manual_review')

    def test_business_rejected_before_joint(self):
        self.build('failed',False)
        row=delivery.summary(self.root)
        self.assertEqual(row['business'],'failed',row)
        self.assertFalse(row['published'])

    def test_authority_change_during_read(self):
        self.build()
        original = delivery.launch_readiness
        def change(*args,**kwargs):
            atomic_json(self.root/'commit.json',dict(self.runtime.commit,final=None))
            return original(*args,**kwargs)
        with patch.object(delivery,'launch_readiness',change):
            row=delivery.summary(self.root)
        self.assertFalse(row['published'])
        self.assertEqual(row['blockers'],['authority_changed'])

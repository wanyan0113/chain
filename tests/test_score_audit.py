"""Isolated synthetic checks; no controller or production Run writes."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fdna.formation_source import file_hash, parse
from fdna.workflow_common import dumps
from workflow_tools import score_audit as audit
from workflow_tools.formation_runtime import ProcessStateUncertain, atomic_json
from workflow_tools.score_audit_job import supervise
from tests.test_primary_standby import primary_source, optimize


@unittest.skipUnless(os.name=='nt','requires Windows Jobs')
class ScoreAudit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)/'audit'
        self.source = Path(temp.name)/'native.json'
        report,_ = primary_source(fixed=True)
        self.source.write_bytes(dumps(report).encode())
        from task_flow.team_optimization_verify import verify_team_optimization
        def verify(result):
            return verify_team_optimization(result,source_verifier=lambda r:result['source_verification'],
                                            max_reference_combinations=1)
        result,audit_result,self.events = audit.measure_scoring(lambda:optimize(report),verify)
        self.assertEqual(audit_result['status'],'passed')
        self.formal = {k:result[k] for k in ('registry','raw_metrics','evaluation')}
        seconds = 2 if self._testMethodName=='test_timeout' else 30
        self.limits = dict(attempts=2, seconds=seconds, memory_bytes=192*1024**2)
        self.inputs = {'example':dict(revision='r1',sha256=file_hash(self.source))}
        self.contract = audit.plan(dict(tasks=['example']),self.inputs,self.limits)
        audit.initialize(self.root,self.contract)

    def run_one(self):
        return audit.replay(self.root,self.contract,'example',self.source,self.formal,self.events)

    def gate(self):
        return audit.delivery(self.root,self.contract,'passed')

    def test_normal(self):
        self.assertFalse(self.gate()['eligible'])
        row=self.run_one()
        self.assertEqual(row['status'],'passed',row)
        self.assertTrue(self.gate()['eligible'])
        self.assertEqual(file_hash(self.source),self.inputs['example']['sha256'])
        self.assertGreater(row['peak_bytes'],0)
        self.assertEqual(row['active_processes'],0)
        self.assertLessEqual(row['peak_bytes'],self.limits['memory_bytes'])
        self.assertFalse(audit.delivery(self.root,self.contract,'blocked')['eligible'])
        ledger = self.root/'ledger.json'
        data=parse(ledger.read_bytes())
        del data['attempts'][0]['events']['verification']
        atomic_json(ledger,data)
        self.assertEqual(self.gate(),dict(business='passed',audit='incomplete',eligible=False))

    def test_difference(self):
        cid=next(iter(self.formal['evaluation']['candidates']))
        self.formal['evaluation']['candidates'][cid]['score']+=1
        row=self.run_one()
        self.assertEqual(row['S-12'],'failed',row)
        self.assertTrue(row['difference'].endswith('/score'))
        self.assertEqual(self.gate(),dict(business='review_required',audit='failed',eligible=False))

    def stress(self,script,reason):
        worker=self.root/'probe.py'
        worker.write_text(script,encoding='utf8')
        def launch(folder,seconds,limit):
            return supervise(folder,seconds,limit,worker=worker)
        with patch.object(audit,'supervise',launch):
            row=self.run_one()
        self.assertEqual(row['reason'],reason,row)
        self.assertEqual(row['active_processes'],0)
        self.assertGreaterEqual(row['total_processes'],2)
        self.assertEqual(self.gate(),dict(business='passed',audit='incomplete',eligible=False))

    def test_timeout(self):
        self.stress("import subprocess,sys,time\nsubprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])\ntime.sleep(30)",'timeout')
        self.assertEqual(self.run_one()['reason'],'budget_exhausted')

    def test_memory(self):
        # A rejected allocation can inflate PeakJobMemoryUsed. Check the
        # actual Windows allocation outcome, not just the sampled peak.
        with tempfile.TemporaryDirectory() as folder:
            work=Path(folder)
            (work/'input.json').write_bytes(b'')
            probe=work/'commit_probe.py'
            probe.write_text(
                "import ctypes as c\n"
                "kernel=c.WinDLL('kernel32',use_last_error=True)\n"
                "kernel.VirtualAlloc.restype=c.c_void_p\n"
                "p=kernel.VirtualAlloc(None,256*1024**2,0x3000,4)\n"
                "print(p,c.get_last_error(),flush=True)\n",encoding='utf8')
            result=supervise(work,5,self.limits['memory_bytes'],worker=probe)
            self.assertEqual(result['reason'],'memory_limit')
            self.assertEqual((work/'result.json').read_bytes().split(),[b'None',b'1455'])
        self.stress("import subprocess,sys,time\nsubprocess.Popen([sys.executable,'-c','x=bytearray(256*1024**2)'])\ntime.sleep(4)",'memory_limit')

    def test_interrupted_resume(self):
        path=self.root/'ledger.json'
        data=parse(path.read_bytes())
        data['reservation']=dict(task='example',attempt=1,reserved_seconds=self.limits['seconds'])
        atomic_json(path,data)
        with patch.object(audit,'supervise') as launch:
            with self.assertRaises(ProcessStateUncertain):
                self.run_one()
            launch.assert_not_called()
        self.assertEqual(self.gate()['audit'],'incomplete')

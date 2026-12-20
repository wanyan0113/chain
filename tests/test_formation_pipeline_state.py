"""Run the established failure/recovery conformance suite on production state."""
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import unittest
from tests import test_pipeline_gate1 as fixtures
from workflow_tools import formation_pipeline_state as state
from workflow_tools import formation_runtime as runtime_module
from workflow_tools.formation_runtime import Runtime,run_lock,atomic_json
from fdna.formation_source import require

ROOT=Path(__file__).resolve().parents[1]

class ProductionHarness(state.PipelineLifecycle):
    """Synthetic fixtures only; production lifecycle and reconciliation methods."""
    def __init__(self,root,*,resume=False,sample_memory=None,memory_floor=1,**hooks):
        super().__init__(Runtime(root,'synthetic-production-pipeline',resume=resume),
            sample_memory=sample_memory or (lambda:2**63),memory_floor=memory_floor,**hooks)
        self.lock_acquired=False
    def run(self,specs):
        self._main();require(specs and len({s.name for s in specs})==len(specs),'unique probe stages required')
        require(all(s.name.startswith('probe/') and s.kind in ('native','score') for s in specs),'only synthetic probe stages allowed')
        require(all(all(part not in ('','..','.') for part in s.name.split('/')) for s in specs),'unsafe probe stage path')
        require(all(p in {s.name for s in specs} for s in specs for p in s.parents),'unknown probe dependency')
        try:
            with run_lock(self.runtime.root):
                self.lock_acquired=True;return self._run_locked(specs)
        finally:
            record=dict(events=self.events,states={n:e['state'] for n,e in self.entries.items()},counts=self.counts())
            atomic_json(self.runtime.root/('probe_events-'+self.invocation_id+'.json'),record)
            atomic_json(self.runtime.root/'probe_events.json',record)

class ProductionStateConformance(fixtures.PipelineGateOneTests):
    def setUp(self):
        replacements=dict(PipelineProbe=ProductionHarness,Spec=state.StageSpec,CommitUncertain=state.CommitUncertain,
            replay_events=state.replay_events,ARTIFACTS=ROOT/'tmp/pipeline-production-conformance-20261220')
        for name,value in replacements.items():
            guard=patch.object(fixtures,name,value);guard.start();self.addCleanup(guard.stop)
        super().setUp()
    def test_malformed_supervision_keeps_uncertain_process_ownership(self):
        from workflow_tools.formation_runtime import ProcessStateUncertain
        def action(path):
            (path/'child.process.json').write_text('{')
            return fixtures.write(path)
        pipeline=ProductionHarness(self.root)
        with self.assertRaises(ProcessStateUncertain):
            pipeline.run([fixtures.spec(0,action=action,supervised=True),fixtures.spec(0,'score')])
        self.assertEqual(pipeline.counts()['executing'],1)
        self.assertEqual(fixtures.parse((self.root/'lock_owner.json').read_bytes())['state'],'uncertain')
    def test_post_commit_annotation_error_keeps_confirmed_authority(self):
        original=state.atomic_json
        def fault(path,value):
            if Path(path).name=='commit_reconciled.json':raise OSError('annotation write failed')
            return original(path,value)
        original_runtime=runtime_module.atomic_json;injected=[]
        def after_replace(path,value):
            result=original_runtime(path,value)
            if Path(path)==self.root/'commit.json' and 'probe/0/native' in value.get('stages',{}) and not injected:
                injected.append(True);raise OSError('after replace')
            return result
        with patch.object(state,'atomic_json',side_effect=fault),patch.object(runtime_module,'atomic_json',side_effect=after_replace):
            pipeline=self.run_probe([fixtures.spec(0)])
        self.assertEqual(pipeline.entries['probe/0/native']['state'],'committed')
        self.assertIn('diagnostic_write_failed_after_commit',[e['event'] for e in pipeline.events])

if __name__=='__main__':unittest.main()

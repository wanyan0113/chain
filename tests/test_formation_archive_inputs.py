"""Same-Run listing, immutable byte bindings and original API compatibility."""
from dataclasses import FrozenInstanceError
import os,unittest
from fdna.workflow_common import dumps
from fdna.formation_publication import publish
from workflow_tools.formation_runtime import VERSION
from workflow_tools.formation_archive_inputs import archive_inputs,original_members,verify_archived_inputs
from tests import test_source_package_listing as _fixtures

class ArchiveInputTests(unittest.TestCase):
    save_commit=_fixtures.ListingTests.save_commit
    def setUp(self):
        _fixtures.ListingTests.setUp(self)
        self.acceptance['format_version']=VERSION
        (self.revision/'acceptance.json').write_text(dumps(self.acceptance),encoding='utf-8')
        (self.revision/'publication_manifest.json').unlink()
        self.pointer['publication_sha256']=publish(self.revision,['acceptance.json',*self.acceptance['required']])
        self.save_commit()
        self.output=self.run/'stages/source_package/r0001/payload'
        (self.run/'lock_owner.json').write_text(dumps(dict(state='held',pid=os.getpid())),encoding='utf-8')
    def selection(self):return archive_inputs(self.native,task='example',run=self.run,consumer_output=self.output)
    def test_current_run_uses_committed_names_and_immutable_bindings(self):
        selected=self.selection();self.assertEqual(selected.mode,'committed_manifest')
        self.assertEqual(list(selected.names),original_members(self.native));self.assertEqual(len(selected.bindings),len(selected.names))
        with self.assertRaises(FrozenInstanceError):selected.mode='changed'
        entries={'feasibility/'+name:dict(sha256=digest,bytes=size) for name,digest,size in selected.bindings}
        verify_archived_inputs(selected,entries)
        entries['feasibility/team_report.json']['sha256']='changed'
        with self.assertRaisesRegex(ValueError,'committed publication'):verify_archived_inputs(selected,entries)
    def test_standalone_api_and_ineligible_context_keep_original_listing(self):
        self.assertEqual(archive_inputs(self.native,task='example').mode,'original_report')
        (self.run/'lock_owner.json').unlink()
        selected=self.selection();self.assertEqual(selected.mode,'original_report')
        self.assertTrue(selected.fallback_reason);self.assertEqual(list(selected.names),original_members(self.native))
    def test_external_output_cannot_use_committed_shortcut(self):
        selected=archive_inputs(self.native,task='example',run=self.run,consumer_output=self.run.parent/'outside')
        self.assertEqual(selected.mode,'original_report');self.assertIn('outside',selected.fallback_reason)
    def test_tampered_report_still_raises_original_strict_error(self):
        self.report.write_text('{"analyses":[],"analyses":[]}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'duplicate JSON key: analyses'):self.selection()
    def test_missing_evidence_cannot_be_silently_dropped(self):
        (self.native/'analysis-002-reasoning_result.ttl').unlink()
        selected=self.selection();self.assertEqual(selected.mode,'original_report')
        self.assertIn('analysis-002-reasoning_result.ttl',selected.names)
    def test_all_literal_stage_code_scopes_are_in_initial_snapshot(self):
        import ast,inspect
        from workflow_tools.run_formation_analysis import execute,code
        tree=ast.parse(inspect.getsource(execute))
        assignment=next(n for n in ast.walk(tree) if isinstance(n,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=='frozen_code' for t in n.targets))
        frozen=code(*(ast.literal_eval(arg) for arg in assignment.value.args))
        count=0
        for node in ast.walk(tree):
            if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='inputs' and node.args:
                try:areas=ast.literal_eval(node.args[0])
                except (ValueError,TypeError):continue
                current=code(*areas);count+=1
                self.assertTrue(all(frozen.get(k)==v for k,v in current.items()),'stage implementation missing from initial frozen code')
        self.assertGreater(count,5)
    def test_listing_mode_is_explicit_and_bound_only_to_its_consumer(self):
        from copy import deepcopy
        from workflow_tools.run_formation_analysis import source_listing_mode,effective_stage_config
        original=dict(tasks=['example'],input_scope='test',inputs='example',candidate_cap=10,experiment_id='fixture',allowed_warnings=[])
        selected=deepcopy(original);selected['source_package_listing']='committed_manifest'
        self.assertEqual(source_listing_mode(original),'original_report')
        self.assertEqual(source_listing_mode(selected),'committed_manifest')
        self.assertNotEqual(effective_stage_config(original,'source_package'),effective_stage_config(selected,'source_package'))
        self.assertEqual(effective_stage_config(original,'task/example/native'),effective_stage_config(selected,'task/example/native'))
        for value in (True,None,0,[],{},'unknown'):
            with self.subTest(value=value),self.assertRaisesRegex(ValueError,'unsupported source package listing mode'):
                source_listing_mode({'source_package_listing':value})

if __name__=='__main__':unittest.main()

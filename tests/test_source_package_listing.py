"""Publication-bound metadata and legacy fallback; no claim of real OWL."""
from pathlib import Path
import tempfile,unittest
from fdna.workflow_common import dumps
from fdna.formation_publication import publish
from fdna.formation_source import file_hash
from experiments.source_package_listing import original_members,committed_members,candidate_package,SUFFIXES,OLD_BLOCK

FROZEN_LISTING_FIXTURE='def package(native,task):\n    if True:\n'+OLD_BLOCK+'\n        return names\n'

ROOT=Path(__file__).resolve().parents[1]
class ListingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'tmp');self.addCleanup(self.temp.cleanup)
        self.run=Path(self.temp.name);self.revision=self.run/'stages/task/example/native/r0001'
        self.native=self.revision/'payload';self.native.mkdir(parents=True)
        self.report=self.native/'team_report.json';self.report.write_text(dumps(dict(analyses=[{},{}])),encoding='utf-8')
        required=['payload/team_report.json','payload/summary.md'];(self.native/'summary.md').write_text('fixture')
        for i in (1,2):
            for suffix in SUFFIXES:
                name=f'analysis-{i:03d}-'+suffix;(self.native/name).write_text('fixture');required.append('payload/'+name)
        self.acceptance=dict(stage='task/example/native',run_id='synthetic',revision=self.revision.relative_to(self.run).as_posix(),
            signature={'fixture':True},required=required,status='completed',warnings=[])
        (self.revision/'acceptance.json').write_text(dumps(self.acceptance),encoding='utf-8')
        digest=publish(self.revision,['acceptance.json',*required])
        self.pointer={key:self.acceptance[key] for key in ('revision','signature','required','status','warnings')}
        self.pointer['publication_sha256']=digest
        self.commit=dict(run_id='synthetic',stages={'task/example/native':self.pointer})
        self.save_commit()
    def save_commit(self):(self.run/'commit.json').write_text(dumps(self.commit),encoding='utf-8')
    def test_names_and_order_equal_original(self):
        self.assertEqual(committed_members(self.run,self.native,'example'),original_members(self.native))
    def test_byte_tampering_and_missing_outputs_rejected(self):
        self.report.write_text(dumps(dict(analyses=[{}])),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'publication mismatch'):committed_members(self.run,self.native,'example')
    def test_other_revision_and_other_run_rejected(self):
        self.commit['run_id']='other';self.save_commit()
        with self.assertRaisesRegex(ValueError,'identity'):committed_members(self.run,self.native,'example')
        self.commit['run_id']='synthetic';self.pointer['revision']='stages/wrong';self.save_commit()
        with self.assertRaisesRegex(ValueError,'identity'):committed_members(self.run,self.native,'example')
    def test_acceptance_and_authority_disagreement_rejected(self):
        self.pointer['warnings']=[{'unexpected':True}];self.save_commit()
        with self.assertRaisesRegex(ValueError,'warnings'):committed_members(self.run,self.native,'example')
    def test_unpublished_and_noncontiguous_evidence_rejected(self):
        self.pointer['required']=self.pointer['required'][:-1];self.save_commit()
        with self.assertRaises(ValueError):committed_members(self.run,self.native,'example')
    def test_clone_leaves_production_unchanged_and_falls_back(self):
        from workflow_tools.formation_native import package
        import inspect
        before=inspect.getsource(package);records=[]
        function,source,modified=candidate_package(self.run,records,frozen_source=FROZEN_LISTING_FIXTURE)
        self.assertEqual(before,inspect.getsource(package));self.assertNotEqual(source,modified)
        listing=function.__globals__['_experiment_listing']
        self.assertEqual(listing(self.native,'example'),original_members(self.native))
        self.assertEqual(records[-1]['mode'],'committed_manifest')
        (self.run/'commit.json').unlink()
        self.assertEqual(listing(self.native,'example'),original_members(self.native))
        self.assertEqual(records[-1]['mode'],'original_fallback')
    def test_fallback_keeps_strict_json_errors(self):
        records=[];function,_,_=candidate_package(self.run,records,frozen_source=FROZEN_LISTING_FIXTURE)
        self.report.write_text('{"analyses":[],"analyses":[]}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'duplicate JSON key: analyses'):
            function.__globals__['_experiment_listing'](self.native,'example')

if __name__=='__main__':unittest.main()

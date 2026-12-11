import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from excel_entry import recovered_fdna_lab as web


class WebTest(unittest.TestCase):
    def test_comparison_uses_completed_immutable_recovery_review(self):
        source=dict(ranked_plans=[{}],input_snapshot=dict(normal_report=dict(search_scene=dict(tasks=[{}],artifacts=[]))))
        result=dict(format_version='recovered-plan-fdna-report-1.0',status='complete',recovery_sha256='a'*64,
                    ledger={'scenario':'same'},review={'binding':'locked'},pending=[],targets=[],weighted_effectiveness=.7,independent_verification={})
        comparison=dict(format_version='timed-fdna-comparison-report-1.0',status='blocked_pending_review',recovery_sha256='a'*64,
                        review={'comparison':'new'},pending=['review'],fixed_baseline={},fixed_ledger={},rows=None,
                        fixed_weighted_output=None,recovered_weighted_output=None,recovery_gain=None,independent_verification=None)
        with TemporaryDirectory() as folder,patch.object(web,'STORE',Path(folder)),patch.object(web,'run',return_value=result),patch('fdna.timed_fdna_comparison.run',return_value=comparison) as compare:
            first=web.process('/recovery-fdna/api/import',source)
            second=web.process('/recovery-fdna/api/compare',dict(source_id=first['source_id'],review=None))
            compare.assert_called_once_with(source,{'binding':'locked'},None,scenario='same')
            self.assertIsNone(second['recovery_gain'])
            self.assertEqual(json.loads(web.get(second['download_url'])[1])['format_version'],'timed-fdna-comparison-report-1.0')
            with self.assertRaises(ValueError):web.process('/recovery-fdna/api/compare',dict(source_id=second['source_id'],review=None))
            snapshot=Path(folder)/first['source_id']/'report.json'
            original=json.loads(snapshot.read_text(encoding='utf8'));original['status']='blocked_pending_review'
            snapshot.write_text(json.dumps(original),encoding='utf8')
            with self.assertRaises(ValueError):web.process('/recovery-fdna/api/compare',dict(source_id=first['source_id'],review=None))

    def test_source_paths_are_restricted(self):
        self.assertEqual(web.get('/recovery-fdna/artifacts/../../secret/recovery.json')[0],404)
        with self.assertRaises(ValueError):
            web.process('/recovery-fdna/api/evaluate',{'source_id':'../secret','review':{}})

    def test_snapshot_binding_and_immutable_exports(self):
        source=dict(ranked_plans=[{}],input_snapshot=dict(normal_report=dict(search_scene=dict(tasks=[{}],artifacts=[]))))
        result=dict(status='blocked_pending_review',recovery_sha256='a'*64,ledger={},review={'binding':'test'},pending=['review'],
                    targets=None,weighted_effectiveness=None,independent_verification=None)
        with TemporaryDirectory() as folder, patch.object(web,'STORE',Path(folder)),patch.object(web,'run',return_value=result) as run:
            first=web.process('/recovery-fdna/api/import',source)
            self.assertIsNone(first['weighted_effectiveness'])
            second=web.process('/recovery-fdna/api/evaluate',dict(source_id=first['source_id'],review={'new':'review'}))
            self.assertNotEqual(first['source_id'],second['source_id'])
            run.assert_called_with(source,{'new':'review'})
            old=json.loads((Path(folder)/first['source_id']/'review.json').read_text(encoding='utf8'))
            self.assertEqual(old,{'binding':'test'})
            self.assertEqual(web.get(first['review_url'])[0],200)
            self.assertEqual(json.loads(web.get(first['source_url'])[1]),source)
            self.assertEqual(len(list((Path(folder)/'sources').glob('*.gz'))),1)
            with patch('fdna.recovery_bundle.pack',return_value=b'PKtest') as pack:
                self.assertEqual(web.get('/recovery-fdna/artifacts/'+first['source_id']+'/bundle.zip'),(200,b'PKtest','application/zip'))
                self.assertEqual(pack.call_args.args[1],result)

    def test_origin_size_and_duplicate_key_rejected_before_computation(self):
        class Handler:
            server=type('Server',(),{'server_port':8878})()
            def send(self,*args):self.response=args
        for headers,body,expected in [
            ({'Host':'evil'},b'',403),
            ({'Host':'127.0.0.1:8878','Origin':'http://evil'},b'',403),
            ({'Host':'127.0.0.1:8878','Content-Length':'999999999'},b'',400),
            ({'Host':'127.0.0.1:8878','Content-Length':'13'},b'{"x":1,"x":2}',400),
        ]:
            with self.subTest(headers=headers),patch.object(web,'process') as process:
                h=Handler();h.headers=headers;h.rfile=io.BytesIO(body)
                web.post(h,'/recovery-fdna/api/import')
                self.assertEqual(h.response[0],expected);process.assert_not_called()

    def test_storage_error_is_reported_without_download_links(self):
        class Handler:
            server=type('Server',(),{'server_port':8878})()
            headers={'Host':'127.0.0.1:8878','Content-Length':'2'}
            rfile=io.BytesIO(b'{}')
            def send(self,*args):self.response=args
        with patch.object(web,'process',side_effect=OSError('disk full')):
            h=Handler();web.post(h,'/recovery-fdna/api/import')
            self.assertEqual(h.response[0],507)
            self.assertNotIn('download_url',json.loads(h.response[1]))


if __name__=='__main__':unittest.main()

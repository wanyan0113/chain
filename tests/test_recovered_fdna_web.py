import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from excel_entry import recovered_fdna_lab as web


class WebTest(unittest.TestCase):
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

"""Read-only presentation boundaries and publication integrity, synthetic files."""
import hashlib,json,tempfile,unittest
from pathlib import Path
from threading import Thread
from http.server import HTTPServer
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from excel_entry.formation_presentation import Presentation
from excel_entry.weekly_app import WeeklyHandler
from workflow_tools.build_formation_presentation import Evidence


class PresentationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.data=dict(format_version='formation-presentation-1.0',integrity=dict(complete=True,verified=True,blockers=[]))
        self.write_bundle()

    def write_bundle(self):
        files={'data.json':json.dumps(self.data).encode(),'sources.json':b'{}','candidates-T1.json':b'[]'}
        for name,value in files.items():(self.root/name).write_bytes(value)
        (self.root/'manifest.json').write_text(json.dumps({n:hashlib.sha256(v).hexdigest() for n,v in files.items()}),encoding='utf8')

    def test_modified_snapshot_is_rejected(self):
        (self.root/'data.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'snapshot changed'):Presentation(self.root)

    def test_snapshot_is_owned_and_unknown_paths_are_not_served(self):
        page=Presentation(self.root);old=page.get('/presentation/data.json')[1]
        (self.root/'data.json').write_bytes(b'changed')
        self.assertEqual(page.get('/presentation/data.json')[1],old)
        for path in ('/presentation/../manifest.json','/presentation/%2e%2e/manifest.json','/presentation/candidates-T2.json','/physical-input'):
            self.assertEqual(page.get(path)[0],404)

    def test_incomplete_run_and_unexpected_bundle_file_are_rejected(self):
        self.data['integrity']['complete']=False;self.write_bundle()
        with self.assertRaisesRegex(ValueError,'unaccepted'):Presentation(self.root)
        manifest=json.loads((self.root/'manifest.json').read_text());manifest['../outside.json']='x'
        (self.root/'manifest.json').write_text(json.dumps(manifest),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'unsupported'):Presentation(self.root)

    def test_single_page_http_and_compute_requests_are_blocked(self):
        server=HTTPServer(('127.0.0.1',0),WeeklyHandler);server.presentation=Presentation(self.root)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base='http://127.0.0.1:'+str(server.server_port)
            with urlopen(base+'/') as response:html=response.read().decode()
            self.assertEqual(html.count('data-section='),6);self.assertNotIn('<iframe',html)
            with urlopen(base+'/presentation/data.json') as response:self.assertEqual(json.load(response),self.data)
            with self.assertRaises(HTTPError) as caught:urlopen(Request(base+'/physical-input/api/entry',data=b'{}'))
            self.assertEqual(caught.exception.code,405)
            caught.exception.close()
        finally:server.shutdown();server.server_close();thread.join(timeout=5)


class EvidenceTests(unittest.TestCase):
    def test_final_commit_and_selected_payload_bytes_are_checked(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);stage=root/'stages/input/r0001';stage.mkdir(parents=True)
            content=b'{"value":7}';(stage/'data.json').write_bytes(content)
            publication=dict(required=['data.json'],files={'data.json':dict(sha256=hashlib.sha256(content).hexdigest(),bytes=len(content))})
            raw=json.dumps(publication).encode();(stage/'publication_manifest.json').write_bytes(raw)
            rows={'input':dict(revision='stages/input/r0001',publication_sha256=hashlib.sha256(raw).hexdigest())}
            final=dict(stages=rows,execution_integrity=dict(required_stages_complete=True,evidence_verified=True,blockers=[]))
            value=json.dumps(final).encode();(root/'final.json').write_bytes(value)
            commit=dict(stages=rows,final=dict(path='final.json',sha256=hashlib.sha256(value).hexdigest()))
            (root/'commit.json').write_text(json.dumps(commit))
            evidence=Evidence(root);self.assertEqual(evidence.stage('input','data.json'),dict(value=7))
            (stage/'data.json').write_bytes(b'{"value":8}')
            with self.assertRaisesRegex(ValueError,'source changed'):evidence.stage('input','data.json')
            (root/'final.json').write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'final run manifest changed'):Evidence(root)


if __name__=='__main__':unittest.main()

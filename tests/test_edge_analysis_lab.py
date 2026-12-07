"""Web source binding, real workers, routes and HTTP request boundaries."""
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import HTTPServer
from zipfile import ZipFile

from excel_entry import edge_analysis_lab as web
from excel_entry import experiment_lab as lab
from excel_entry.app import Handler
from fdna.edge_analysis_verify import verify
from fdna.structure import digest


class EdgeAnalysisWebTests(unittest.TestCase):
    def request(self):return web.example('diamond')['request']

    def test_examples_preview_and_validation_do_not_run_analysis(self):
        with patch.object(web,'analyze',side_effect=AssertionError('no implicit calculation')):
            for name in ('diamond','ordered','selected','confluence','capabilities'):
                example=web.example(name);p=web.validate_request(example['request'])
                self.assertEqual(p['source_sha256'],example['preview']['source_sha256'])
                self.assertLessEqual(p['config']['max_paths'],250)
                self.assertTrue(example['preview']['models'][0]['nodes'])

    def test_selected_example_uses_current_member_capability_identity(self):
        example=web.example('selected')['request']['input']
        self.assertEqual(example['mapping']['policies']['node_identity'],'scenario_member_capability')
        self.assertEqual((len(example['model']['nodes']),len(example['model']['edges'])),(9,6))

    def test_uploaded_source_never_gets_implicit_target_weights(self):
        request=self.request();request.pop('config')
        value=web.preview(request)
        self.assertEqual(value['config']['targets'],{})
        with self.assertRaises(ValueError):web.validate_request(request)

    def test_source_binding_and_unsupported_paths_are_rejected(self):
        request=web.validate_request(self.request())
        request['input']['scenarios'][0]['node_values']['A']=1.
        with self.assertRaisesRegex(ValueError,'输入已变化'):web.validate_request(request)
        for change in ({'path':'secret'},{'source_kind':'else'},{'mode':'primary'}):
            request=self.request();request.update(change)
            with self.assertRaises(ValueError):web.validate_request(request)

    def test_browser_integer_float_json_roundtrip_preserves_binding(self):
        original=web.validate_request(self.request())
        browser=web.wire_numbers(original)
        self.assertEqual(web.validate_request(browser)['source_sha256'],original['source_sha256'])

    def test_web_limits_and_nonfinite_config(self):
        for key,value in [('max_paths',251),('max_evaluations',12001),('max_path_states',10001),
                          ('combination_budget',6),('random_repetitions',11),('tolerance',float('nan'))]:
            request=self.request();request['config'][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):web.validate_request(request)
        request=self.request()
        request['input']['scenarios']=[dict(id=f's{i}',basis='synthetic',node_values={'A':30.,'X':40.}) for i in range(13)]
        with self.assertRaisesRegex(ValueError,'12个基准'):web.validate_request(request)
        request['config'].update(baseline_policy='evenly_spaced_holdout',baseline_count=2)
        web.validate_request(request)

    def test_fitted_report_json_import_and_hash_check(self):
        from tests.test_fdna_edge_analysis import FittedEdgeAnalysisTests
        FittedEdgeAnalysisTests.setUpClass()
        request=dict(mode='edge_analysis',source_kind='fitted',report=FittedEdgeAnalysisTests.fit,
                     samples=FittedEdgeAnalysisTests.rows)
        view=web.preview(request)
        self.assertEqual(len(view['models']),3)
        self.assertEqual(view['config']['targets'],{})
        request['config']=view['config'];request['config']['targets']={'T':1}
        self.assertTrue(web.validate_request(request))
        raw=deepcopy(request);raw['report']=json.dumps(raw['report']);raw['samples']=json.dumps(raw['samples'])
        self.assertTrue(web.validate_request(web.wire_numbers(raw)))
        request=deepcopy(request);request['samples'][0]['node_values']['A']=99
        with self.assertRaisesRegex(ValueError,'摘要'):web.validate_request(request)

    def test_real_worker_results_detail_routes_and_downloads(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(lab,'STORE',Path(directory)):
            job=Path(directory)/('a'*32);job.mkdir()
            request=web.validate_request(self.request())
            lab.save(job/'request.json',request);lab.save(job/'status.json',dict(id=job.name,status='running'))
            lab.worker(job.name)
            state=lab.job_state(job.name)
            self.assertEqual(state['status'],'completed')
            result=state['result'];self.assertEqual(result['mode'],'edge_analysis')
            self.assertEqual(result['verification']['status'],'passed')
            self.assertEqual(result['source_sha256'],request['source_sha256'])
            report=lab.read(job/'report.json');self.assertEqual(verify(report)['status'],'passed')
            for resource in ('report.json','request.json','bundle.zip','charts/1/ranking','charts/1/response','charts/1/curves','charts/1/path','charts/1/nodes'):
                code,body,mime=lab.get(web.PREFIX+'/jobs/'+job.name+'/'+resource)
                self.assertEqual(code,200);self.assertTrue(body)
                if resource=='bundle.zip':
                    with ZipFile(io.BytesIO(body)) as archive:
                        self.assertIn('独立核验.json',archive.namelist());self.assertIn('web_request.json',archive.namelist())
            edge=result['models'][0]['rankings'][0]['id'].split('@')[0]
            detail=json.loads(web.get(web.PREFIX+'/jobs/'+job.name+'/edge/0/'+edge+'/0')[1])
            self.assertTrue(detail['responses']);self.assertTrue(detail['branches'])
            path=result['models'][0]['paths'][0]['id']
            detail=json.loads(web.get(web.PREFIX+'/jobs/'+job.name+'/path/0/'+path)[1])
            self.assertTrue(detail['joint']);self.assertTrue(detail['local'])
            self.assertTrue(result['models'][0]['nodes_analysis']['rankings'])
            detail=json.loads(web.get(web.PREFIX+'/jobs/'+job.name+'/node/0/0/0')[1])
            self.assertTrue(detail['responses'])
            self.assertEqual(detail['fraction'],request['config']['retained_fractions'][0])
            with self.assertRaisesRegex(ValueError,'未知能力节点'):web.get(web.PREFIX+'/jobs/'+job.name+'/node/0/999/0')
            lab.save(job/'status.json',dict(status='running'))
            with self.assertRaisesRegex(ValueError,'尚未完成'):web.get(web.PREFIX+'/jobs/'+job.name+'/bundle.zip')

    def test_not_rankable_is_completed_and_visible_without_fake_ranks(self):
        request=self.request()
        request['input']['scenarios'][0]['node_values']['A']=None
        request['input']['scenarios'][1]['node_values']['A']=None
        with tempfile.TemporaryDirectory() as directory:
            result=web.run_job(web.validate_request(request),Path(directory),lambda _:None)
            self.assertEqual(result['status'],'not_rankable')
            self.assertEqual(result['models'][0]['rankings'],[])
            self.assertTrue(result['models'][0]['exclusions'])

    def test_worker_failure_is_recorded_and_never_exposed_as_complete(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(lab,'STORE',Path(directory)):
            job=Path(directory)/('b'*32);job.mkdir()
            request=self.request()
            lab.save(job/'request.json',web.validate_request(request));lab.save(job/'status.json',dict(status='running'))
            with patch.object(web,'verify',side_effect=ValueError('independent audit failed')):lab.worker(job.name)
            self.assertEqual(lab.read(job/'status.json')['status'],'failed')
            self.assertFalse((job/'summary.json').exists())

    def test_fixed_routes_and_no_traversal(self):
        for suffix in ('','/app.js','/style.css','/examples/diamond','/examples/ordered','/examples/selected','/examples/confluence','/examples/capabilities'):
            code,body,_=lab.get(web.PREFIX+suffix);self.assertEqual(code,200);self.assertTrue(body)
        for suffix in ('/../../README.md','/jobs/../bundle.zip','/jobs/'+'a'*32+'/charts/1/../report.json','/jobs/'+'a'*32+'/charts/0/ranking'):
            self.assertEqual(web.get(web.PREFIX+suffix)[0],404)
        self.assertIn('edge-analysis',lab.get('/experiment-lab')[1].decode())
        for suffix in ('','/app.js','/style.css'):
            self.assertEqual(lab.get('/experiment-lab/weekly-analysis'+suffix)[0],200)


class EdgeAnalysisHTTPTests(unittest.TestCase):
    def setUp(self):
        self.server=HTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)
        self.addCleanup(self.close)

    def close(self):self.server.shutdown();self.server.server_close();self.thread.join(timeout=3)

    def post(self,path,value,origin=None):
        req=Request(self.base+path,data=json.dumps(value).encode(),headers={'Content-Type':'application/json','Origin':origin or self.base})
        return urlopen(req,timeout=15)

    def test_http_preview_start_and_same_origin_boundary(self):
        request=web.example('diamond')['request']
        with self.post(web.PREFIX+'/api/preview',request) as response:
            self.assertEqual(response.status,200);self.assertIn('source_sha256',json.load(response))
        with patch.object(lab,'start',return_value=dict(id='c'*32,status='running')) as start:
            with self.post(web.PREFIX+'/api/run',request) as response:self.assertEqual(response.status,202)
            start.assert_called_once()
        with self.assertRaises(HTTPError) as error:self.post(web.PREFIX+'/api/run',request,'https://example.invalid')
        self.assertEqual(error.exception.code,403)
        error.exception.close()
        with self.assertRaises(HTTPError) as error:self.post(web.PREFIX+'/api/preview',dict(mode='primary'))
        self.assertEqual(error.exception.code,400)
        error.exception.close()

    def test_oversized_body_and_broken_json(self):
        request=Request(self.base+web.PREFIX+'/api/preview',data=b'{}',headers={'Content-Length':str(web.MAX_UPLOAD+1)})
        with self.assertRaises(HTTPError) as error:urlopen(request,timeout=10)
        self.assertEqual(error.exception.code,400)
        error.exception.close()
        request=Request(self.base+web.PREFIX+'/api/preview',data=b'{broken')
        with self.assertRaises(HTTPError) as error:urlopen(request,timeout=10)
        self.assertEqual(error.exception.code,400)
        error.exception.close()

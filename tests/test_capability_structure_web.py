from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from excel_entry import capability_structure_lab as web
from excel_entry import edge_analysis_lab as combined
from excel_entry import experiment_lab as lab
from tests.test_fdna_graph_analysis import graph


class CapabilityStructureWebTests(unittest.TestCase):
    def request(self):return dict(mode='capability_structure',source_kind='topology',input=graph())

    def test_preview_no_numerical_execution_and_source_binding(self):
        request=self.request()
        with patch.object(web,'analyze',side_effect=AssertionError('preview must not calculate')):
            preview=combined.preview(request)
        self.assertFalse(preview['fdna_ready'])
        request['source_sha256']=preview['source_sha256'];self.assertTrue(lab.validate(request))
        request['input']['edges'].pop()
        with self.assertRaisesRegex(ValueError,'输入已变化'):lab.validate(request)

    def test_model_without_parameters_samples_or_targets_is_independent(self):
        request=combined.example('diamond')['request'];request['mode']='capability_structure'
        request.pop('config');request['input'].pop('scenarios')
        for e in request['input']['model']['edges']:e['alpha']=None;e['beta']=None
        view=combined.preview(request)
        self.assertFalse(view['fdna_ready']);self.assertTrue(view['models'][0]['nodes'])
        self.assertTrue(lab.validate(request))

    def test_frozen_topology_needs_neither_samples_nor_fits(self):
        request=dict(mode='capability_structure',source_kind='fitted',report=dict(network_snapshot=dict(id='frozen',nodes=['A','B'],edges=[dict(feeder='A',receiver='B')])))
        self.assertEqual(len(web.prepare(request)[0][0]['nodes']),2)
        self.assertFalse(combined.preview(request)['fdna_ready'])

    def test_bounds_fields_and_weighted_requests(self):
        for change in ({'path':'private'},{'weighted':True},{'source_kind':'else'}):
            request=self.request();request.update(change)
            with self.assertRaises(ValueError):lab.validate(request)
        request=self.request();request['input']['nodes']=[f'n{i}' for i in range(81)];request['input']['edges']=[]
        with self.assertRaisesRegex(ValueError,'80'):lab.validate(request)
        request=self.request();request['input']['weighted']=True
        with self.assertRaisesRegex(ValueError,'无权'):lab.validate(request)

    def test_standalone_worker_downloads_and_explicit_fdna_absence(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(lab,'STORE',Path(directory)),patch.object(combined,'analyze',side_effect=AssertionError('FDNA must not run')):
            job=Path(directory)/('e'*32);job.mkdir()
            request=web.validate_request(self.request());lab.save(job/'request.json',request);lab.save(job/'status.json',dict(status='running'))
            lab.worker(job.name)
            result=lab.job_state(job.name)
            self.assertEqual(result['status'],'completed')
            self.assertFalse(result['result']['fdna_executed'])
            self.assertIsNone(result['result']['models'][0]['structure_comparison'])
            for resource in ('report.json','request.json','bundle.zip','charts/1/structure'):
                status,body,mime=combined.get(combined.PREFIX+'/jobs/'+job.name+'/'+resource)
                self.assertEqual(status,200);self.assertTrue(body)
                if resource=='bundle.zip':
                    with ZipFile(io.BytesIO(body)) as archive:self.assertIn('job-1/结构分析/结构指标.csv',archive.namelist())
            self.assertEqual(combined.get(combined.PREFIX+'/jobs/'+job.name+'/charts/1/nodes')[0],404)

    def test_failed_structural_audit_never_publishes_completed_result(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(lab,'STORE',Path(directory)):
            job=Path(directory)/('f'*32);job.mkdir()
            lab.save(job/'request.json',web.validate_request(self.request()));lab.save(job/'status.json',dict(status='running'))
            with patch.object(web,'verify',side_effect=ValueError('audit rejected')):lab.worker(job.name)
            self.assertEqual(lab.job_state(job.name)['status'],'failed')
            self.assertFalse((job/'summary.json').exists())

    def test_joint_worker_contains_frozen_structure_comparison(self):
        request=combined.example('diamond')['request'];jobs,_=combined.prepare(request)
        report=combined.analyze(jobs,request['config'],dict(web_source_sha256='fixture'));audit=combined.verify(report)
        result=combined.summarize(report,audit,'d'*32)
        own=result['models'][0]
        self.assertEqual(own['structure']['topology_sha256'],own['structure_comparison']['topology_sha256'])
        self.assertEqual(audit['structure'][0]['status'],'passed')
        changed=deepcopy(report);changed['jobs'][0]['structure_comparison']['comparisons'][0]['rows'][0]['mean_loss']=123
        from fdna.structure import digest
        changed['result_sha256']=digest({k:v for k,v in changed.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError,'对照'):combined.verify(changed)

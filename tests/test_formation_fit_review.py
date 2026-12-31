"""Independent formula, non-identifiability witnesses and lossless storage oracles."""
from copy import deepcopy
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fdna.workflow_common import write_bundle
from fdna.formation_source import parse
from workflow_tools.run_formation_fdna_fits import stats,scalar,equivalent_parameters,audit_and_summarize,archive_native


def local_fit():
    records=[dict(id=str(i),split='train' if i<2 else 'holdout',node_values={'R':x,'D':.8*x}) for i,x in enumerate([20.,50.,80.])]
    row=dict(status='fitted',feeders=['R'],parameters=[dict(feeder='R',alpha=.8,beta=50.)],delta=-20.,delta_bounds=[-25.,25.],
        sensitivity=dict(local_jacobian_rank=2,parameter_count=3,inactive_parameters=['beta:R'],
                         sod_active_rows=2,cod_active_rows={'R':0},excluded_tie_rows=0),metrics={})
    return dict(node='D',status='fitted',flags=[],fit=dict(receivers=[row],samples_snapshot=dict(records=records)),diagnostic=None)


def report_fixture():
    fit=local_fit();records=fit['fit']['samples_snapshot']['records']
    rows=[dict(sample_id=r['id'],base_case_id='b'+r['id'],fit_group='normal',split=r['split'],
               node_values=r['node_values'],predictor_values=r['node_values']) for r in records]
    report=dict(network_snapshot=dict(nodes=['R','D'],edges=[dict(feeder='R',receiver='D')]),
        topology=dict(order=['R','D'],receivers=['D']),jobs=[dict(fit_group='normal',model='free_delta',local_fits=[fit],
            points=[dict(sample_id=r['id'],node='D',target=r['node_values']['D'],local_prediction=r['node_values']['D'],recursive_prediction=r['node_values']['D']) for r in records])])
    return report,rows


class FormationFitReviewTests(unittest.TestCase):
    def test_fast_metrics_use_native_points_without_prediction_replay(self):
        report,rows=report_fixture()
        expected=audit_and_summarize(report,rows)
        for point,row in zip(report['jobs'][0]['points'],rows):
            point['split']=row['split']
            point['base_local_deficit']=None
        with patch('workflow_tools.run_formation_fdna_fits.scalar',side_effect=AssertionError('prediction replay')), \
             patch('workflow_tools.run_formation_fdna_fits.equivalent_parameters',return_value={}):
            fast=audit_and_summarize(report,rows,production_fast=True)
        self.assertEqual(fast['metrics'],expected['metrics'])
        self.assertEqual(fast['status'],'skipped')
        self.assertIsNone(fast['max_prediction_difference'])
        report['jobs'][0]['points'][0]['recursive_prediction']+=1
        self.assertNotEqual(audit_and_summarize(report,rows,production_fast=True)['metrics'],expected['metrics'])
        with self.assertRaises(ValueError):
            audit_and_summarize(report,rows)

    def test_fast_summary_rejects_missing_points_and_changed_targets(self):
        report,rows=report_fixture()
        report['jobs'][0]['points'][0]['target']+=1
        with self.assertRaisesRegex(ValueError,'target'):
            audit_and_summarize(report,rows,production_fast=True)
        report['jobs'][0]['points'].pop()
        with self.assertRaisesRegex(ValueError,'coverage'):
            audit_and_summarize(report,rows,production_fast=True)

    def test_pooled_error_uses_squared_residuals(self):
        result=stats([0,4],[3,0])
        self.assertEqual(result['count'],2);self.assertAlmostEqual(result['rmse'],math.sqrt(12.5))
        self.assertEqual(result['mae'],3.5)

    def test_scalar_known_formula(self):
        self.assertAlmostEqual(scalar([dict(alpha=.8,beta=50)],[50],-20),40)

    def test_perfect_prediction_can_be_nonidentifiable(self):
        result=equivalent_parameters(local_fit())
        self.assertEqual(result['status'],'not_identified_on_sampled_inputs')
        self.assertTrue(any(w['parameters'][1]==100 and w['max_holdout_prediction_change']<1e-6 for w in result['equivalent_witnesses']))
        self.assertFalse(result['global_uniqueness_established'])

    def test_failed_fit_not_claimed_identifiable(self):
        fit=local_fit();fit['status']='iteration_limit'
        self.assertEqual(equivalent_parameters(fit)['status'],'not_assessed')

    def test_native_predictions_independently_verified(self):
        report,rows=report_fixture();audit=audit_and_summarize(report,rows)
        self.assertLess(audit['max_prediction_difference'],1e-10)
        constant=next(m for m in audit['metrics'] if m['prediction']=='constant' and m['split']=='holdout')
        self.assertEqual(constant['mae'],36.)  # train mean28 vs holdout64

    def test_prediction_tampering_rejected(self):
        report,rows=report_fixture();report['jobs'][0]['points'][0]['recursive_prediction']+=1
        with self.assertRaises(ValueError):audit_and_summarize(report,rows)

    def test_target_tampering_rejected(self):
        report,rows=report_fixture();report['jobs'][0]['points'][0]['target']+=1
        with self.assertRaises(ValueError):audit_and_summarize(report,rows)

    def test_archive_preserves_logical_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'new'
            write_bundle(directory,{'workflow_report.json':'{"evidence":1}\n','逐条预测.csv':'a,b\n1,2\n','review.json':'{}'})
            with patch('zipfile.ZipFile.testzip',side_effect=AssertionError('duplicate decompression')):
                archive_native(directory)
            self.assertFalse((directory/'workflow_report.json').exists())
            self.assertTrue((directory/'review.json').exists())
            with zipfile.ZipFile(directory/'evidence.zip') as z:
                self.assertEqual(z.read('workflow_report.json'),b'{"evidence":1}\n')
                self.assertIsNone(z.testzip())
            self.assertIn('workflow_report.json',parse((directory/'storage_manifest.json').read_bytes())['entries'])

    def test_archive_failure_keeps_original_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'new'
            write_bundle(directory,{'workflow_report.json':'{"evidence":1}\n','review.json':'{}'})
            (directory/'workflow_report.json').write_text('{"tampered":true}',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'archive content mismatch'):
                archive_native(directory)
            self.assertTrue((directory/'workflow_report.json').exists())
            self.assertFalse((directory/'storage_manifest.json').exists())


if __name__=='__main__':unittest.main()

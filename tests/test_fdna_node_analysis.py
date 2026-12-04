from copy import deepcopy
import unittest
from unittest.mock import patch

from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs
from fdna.edge_analysis_verify import verify
from fdna.structure import digest
from fdna.model import ModelError
from fdna.team_selected_bridge import selected_team_report
from tests.test_fdna_edge_analysis import case


class NodeAnalysisTests(unittest.TestCase):
    def run_case(self, **kwargs):
        bundle,config=case(**kwargs)
        report=analyze(direct_jobs(bundle),config)
        self.assertEqual(verify(report)['status'],'passed')
        return report,config

    def test_scalar_clamp_middle_root_terminal_and_non_descendants(self):
        report,_=self.run_case()
        data=report['jobs'][0]['nodes_analysis']
        row=next(r for r in data['records'] if r['sample']=='s1' and r['id']=='B' and r['fraction']==0)
        self.assertEqual(row['values']['B'],0)
        self.assertEqual(row['values']['A'],30)
        self.assertEqual(row['values']['C'],58)
        self.assertAlmostEqual(row['values']['T'],57.4)
        self.assertAlmostEqual(row['loss'],.174)
        terminal=next(r for r in data['records'] if r['sample']=='s1' and r['id']=='T' and r['fraction']==0)
        self.assertAlmostEqual(terminal['loss'],.748)
        self.assertEqual(data['common_baselines'],['s1','s2'])
        self.assertEqual(len(data['node_edge_common_edge_rankings']),12)

    def test_delta_clamp_replaces_output_without_adding_delta_twice(self):
        report,_=self.run_case(edges=(('A','B'),('B','T')),delta=-3.)
        row=next(r for r in report['jobs'][0]['nodes_analysis']['records'] if r['sample']=='s1' and r['id']=='B' and r['fraction']==.5)
        self.assertAlmostEqual(row['forced_value'],27.5)
        self.assertAlmostEqual(row['values']['T'],53.5)

    def test_intact_ties_disconnected_and_weighted_targets(self):
        bundle,config=case(extra=('X',),roots={'A':30.,'X':80.})
        config['targets']={'T':3,'C':1}
        report=analyze(direct_jobs(bundle),config);verify(report)
        data=report['jobs'][0]['nodes_analysis']
        self.assertTrue(all(r['rank']==1 and abs(r['mean_loss'])<1e-12 for r in data['rankings'] if r['fraction']==1))
        self.assertTrue(all(r['mean_loss']==0 for r in data['rankings'] if r['id']=='X'))
        row=next(r for r in data['records'] if r['id']=='C' and r['fraction']==0 and r['sample']=='s1')
        self.assertAlmostEqual(row['loss'],.75*row['per_node_loss']['T']/100+.25*.58)

    def test_unknown_outside_and_zero_baseline_not_false_zero_loss(self):
        report,_=self.run_case(roots={'A':None})
        self.assertEqual(report['jobs'][0]['nodes_analysis']['status'],'not_rankable')
        self.assertEqual(report['jobs'][0]['nodes_analysis']['rankings'],[])
        report,_=self.run_case(edges=(('A','B'),('B','T')),delta=-90.)
        self.assertEqual(report['jobs'][0]['nodes_analysis']['rankings'],[])
        report,_=self.run_case(roots={'A':0})
        row=next(r for r in report['jobs'][0]['nodes_analysis']['records'] if r['id']=='A')
        self.assertEqual(row['loss'],0)

    def test_coverage_extrapolation_and_common_populations(self):
        bundle,config=case();bundle['training_ranges']['T']['B']=[50,100]
        report=analyze(direct_jobs(bundle),config);verify(report)
        data=report['jobs'][0]['nodes_analysis']
        self.assertEqual(data['covered_baselines'],[])
        self.assertTrue(data['rankings']);self.assertFalse(data['covered_rankings'])

    def test_budget_is_shared_and_never_returns_partial_rankings(self):
        bundle,config=case();full=analyze(direct_jobs(bundle),config)
        config['max_evaluations']=full['computation']['evaluations']-1
        with self.assertRaisesRegex(ModelError,'预算'):analyze(direct_jobs(bundle),config)

    def test_independent_audit_detects_rehashed_tampering(self):
        report,_=self.run_case()
        for change in ('value','loss','rank','missing','coverage'):
            bad=deepcopy(report);data=bad['jobs'][0]['nodes_analysis']
            if change=='value':data['records'][0]['values']['T']+=1
            if change=='loss':data['records'][0]['loss']+=.1
            if change=='rank':data['rankings'][0]['rank']+=1
            if change=='missing':data['records'].pop()
            if change=='coverage':data['records'][0]['coverage_checked']=False
            bad['result_sha256']=digest({k:v for k,v in bad.items() if k!='result_sha256'})
            with self.subTest(change=change),self.assertRaises(ModelError):verify(bad)


class SelectedTeamAdapterTests(unittest.TestCase):
    def fixture(self):
        chain=dict(task='t',plan=dict(steps=[dict(step_instance_id='a',activity='observe',role='insight',members=['A']),dict(step_instance_id='b',activity='act',role='manifestation',members=['B'])],connections=[dict(from_member='A',to_member='B',relation='communication',status='pass')]))
        return dict(selected_candidate_ids=['c'],network=dict(chains=['c']),source_report=dict(candidates={'c':chain}))

    @patch('task_flow.team_optimization_verify.verify_team_optimization',return_value=dict(status='passed'))
    def test_selected_only_and_single_member_rejection(self,_):
        source=self.fixture();result=selected_team_report(source)
        self.assertEqual(result['tasks'][0]['chains'][0]['plan']['steps'][0]['artifact'],'A')
        source['source_report']['candidates']['c']['plan']['steps'][0]['members'].append('X')
        with self.assertRaisesRegex(ModelError,'多成员'):selected_team_report(source)

    @patch('task_flow.team_optimization_verify.verify_team_optimization',return_value=dict(status='failed'))
    def test_failed_upstream_rejected(self,_):
        with self.assertRaisesRegex(ModelError,'核验失败'):selected_team_report(self.fixture())

"""Independent response and failure cases for edge/path supply degradation."""
from copy import deepcopy
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fdna.additive import ADDITIVE_MODEL, evaluate_additive
from fdna.edge_analysis import analyze, default_config, edge_id, structural_metrics
from fdna.edge_analysis_io import direct_jobs, fitted_jobs, main
from fdna.edge_analysis_verify import verify, reference
from fdna.engine import evaluate
from fdna.model import ModelError
from fdna.structure import digest
from fdna.workflow_common import make_model, settings


def case(edges=(('A','B'),('A','C'),('B','T'),('C','T')), extra=(), roots=None, delta=None):
    nodes=sorted(set(n for e in edges for n in e)|set(extra))
    model=make_model(dict(id='test',nodes=nodes,edges=[dict(feeder=a,receiver=b) for a,b in edges]))
    for e in model['edges']:e.update(alpha=.6,beta=80.)
    rootnodes=set(nodes)-{b for a,b in edges}
    scenarios=[dict(id='s1',basis='synthetic',node_values=roots or {n:30. for n in rootnodes}),
               dict(id='s2',basis='synthetic',node_values=roots or {n:70. for n in rootnodes})]
    bundle=dict(id='test',model=model,scenarios=scenarios,basis='explicit synthetic parameters',data_kind='simulated',
                training_ranges={})
    bundle['training_ranges']={b:{a:[0,100] for a,y in edges if y==b} for b in {b for a,b in edges}}
    if delta is not None:
        bundle['extension']=dict(model=ADDITIVE_MODEL,basis='synthetic frozen delta',output_policy='no_clipping',delta_values={b:delta for a,b in edges})
    config=default_config({'T':1.},sorted(rootnodes))
    config.update(retained_fractions=[1.,.5,0.],random_repetitions=2)
    return bundle,config


class EdgeInterventionTests(unittest.TestCase):
    def test_receiver_only_changes_both_terms_and_keeps_source(self):
        bundle,_=case()
        model=bundle['model'];scene=bundle['scenarios'][0]
        base=evaluate(model,scene)
        edge=dict(basis='synthetic',edges=[dict(feeder='A',receiver='B',retained_fraction=.5)])
        result=evaluate(model,scene,edge_intervention=edge)
        before={n['id']:n for n in base['nodes']};after={n['id']:n for n in result['nodes']}
        self.assertEqual(after['A']['value'],30.)
        self.assertEqual(after['C']['value'],before['C']['value'])
        self.assertAlmostEqual(after['B']['value'],49.)
        self.assertEqual(after['B']['terms'][0]['cod'],95.)
        self.assertEqual(len(after['T']['terms']),2)
        self.assertNotEqual(base['input_sha256'],result['input_sha256'])
        node=evaluate(model,scene,intervention=dict(basis='synthetic',node_values={'A':15.}))
        self.assertNotEqual(next(n for n in node['nodes'] if n['id']=='C')['value'],after['C']['value'])

    def test_delta_uses_current_damaged_upstream_once(self):
        bundle,_=case(edges=(('A','B'),('B','T')),delta=-3.)
        inter=dict(basis='test',edges=[dict(feeder='A',receiver='B',retained_fraction=.5),dict(feeder='B',receiver='T',retained_fraction=.5)])
        result=evaluate_additive(bundle['model'],bundle['scenarios'][0],bundle['extension'],edge_intervention=inter)
        self.assertAlmostEqual(result['nodes'][-1]['value'],50.8)
        expected=reference(direct_jobs(bundle)[0],bundle['scenarios'][0],[('A','B',.5),('B','T',.5)])
        for n in result['nodes']:self.assertAlmostEqual(n['value'],expected[n['id']])

    def test_zero_does_not_convert_unknown_or_outside_to_known(self):
        bundle,_=case(edges=(('A','B'),('B','T')),delta=-90.)
        inter=dict(basis='test',edges=[dict(feeder='B',receiver='T',retained_fraction=0.)])
        result=evaluate_additive(bundle['model'],bundle['scenarios'][0],bundle['extension'],edge_intervention=inter)
        self.assertIsNone(result['nodes'][-1]['value'])
        self.assertTrue(any(b['code']=='EDGE_INPUT_OUTSIDE_SE_RANGE' for b in result['nodes'][-1]['blockers']))
        scene=deepcopy(bundle['scenarios'][0]);scene['node_values']['A']=None
        result=evaluate(bundle['model'],scene,edge_intervention=inter)
        self.assertIsNone(result['nodes'][-1]['value'])

    def test_invalid_and_duplicate_edges_and_fractions(self):
        bundle,_=case()
        good=dict(feeder='A',receiver='B',retained_fraction=.5)
        for rows in ([good,good],[dict(good,receiver='A')],[dict(good,feeder='unknown')],
                     [dict(good,retained_fraction=True)],[dict(good,retained_fraction=-.1)],
                     [dict(good,retained_fraction=float('nan'))],[]):
            with self.subTest(rows=rows),self.assertRaises(ModelError):
                evaluate(bundle['model'],bundle['scenarios'][0],edge_intervention=dict(basis='test',edges=rows))

    def test_intact_compatibility_base_and_delta(self):
        for delta in (None,-3.,2.):
            bundle,_=case(delta=delta)
            job=direct_jobs(bundle)[0]
            for scene in bundle['scenarios']:
                fn=lambda kw: evaluate(bundle['model'],scene,**kw) if delta is None else evaluate_additive(bundle['model'],scene,bundle['extension'],**kw)
                intact=fn({})
                changed=fn(dict(edge_intervention=dict(basis='intact',edges=[dict(feeder=e['feeder'],receiver=e['receiver'],retained_fraction=1.) for e in bundle['model']['edges']])))
                self.assertEqual([n['value'] for n in intact['nodes']],[n['value'] for n in changed['nodes']])


class EdgeAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle,cls.config=case()
        cls.result=analyze(direct_jobs(cls.bundle),cls.config)

    def test_diamond_independent_audit_and_path_derivative_sum(self):
        audit=verify(self.result)
        self.assertGreater(audit['scalar_state_checks'],10)
        self.assertGreater(audit['local_difference_checks'],0)
        self.assertGreater(audit['path_sum_difference_checks'],0)
        self.assertLess(audit['max_scalar_error'],1e-10)
        paths=self.result['jobs'][0]['paths']
        gains=[r['gain'] for r in paths['local_records'] if r['sample']=='s1' and next(p for p in paths['paths'] if p['id']==r['id'])['nodes'][0]=='A']
        self.assertEqual(len(gains),2)
        self.assertAlmostEqual(sum(gains),.36)

    def test_common_baselines_fixed_weights_ties_and_stability(self):
        job=self.result['jobs'][0]
        self.assertEqual(job['edges']['common_baselines'],['s1','s2'])
        self.assertEqual(job['edges']['covered_baselines'],['s1','s2'])
        rankings=[r for r in job['edges']['rankings'] if r['fraction']==0]
        self.assertEqual(len(rankings),4)
        for pair in [('A','B','A','C'),('B','T','C','T')]:
            first=next(r for r in rankings if (r['feeder'],r['receiver'])==pair[:2])
            second=next(r for r in rankings if (r['feeder'],r['receiver'])==pair[2:])
            self.assertEqual(first['rank'],second['rank'])
        self.assertTrue(job['edges']['stability'])

    def test_joint_losses_are_not_sum_and_pairs_are_exhaustive(self):
        joint=self.result['jobs'][0]['combinations']
        self.assertEqual(joint['pair_count'],6)
        self.assertTrue(any(abs(r['interaction'])>1e-4 for r in joint['interactions']))
        self.assertIn('adaptive_greedy',joint['curves']['orders'])
        for method,order in joint['curves']['orders'].items():
            self.assertEqual(len(order),2)
        self.assertEqual(self.result,analyze(direct_jobs(self.bundle),self.config))

    def test_pair_optimum_matches_independent_enumeration(self):
        from itertools import combinations
        job=direct_jobs(self.bundle)[0]
        independent=[]
        for selected in combinations([(e['feeder'],e['receiver']) for e in job['model']['edges']],2):
            losses=[]
            for scene in job['scenarios']:
                before=reference(job,scene);after=reference(job,scene,[(a,b,0.) for a,b in selected])
                losses.append((before['T']-after['T'])/100)
            independent.append(sum(losses)/len(losses))
        best=self.result['jobs'][0]['combinations']['pair_rankings'][0]
        self.assertAlmostEqual(best['mean_loss'],max(independent))

    def test_close_fractions_remain_distinct_and_path_evidence_exported(self):
        config=deepcopy(self.config);config['retained_fractions']=[1.,.50000001,.50000002,0.]
        result=analyze(direct_jobs(self.bundle),config)
        rows=result['jobs'][0]['edges']['rankings']
        self.assertEqual(len({r['id'] for r in rows}),16)
        for group in result['jobs'][0]['paths']['joint_by_budget']:
            for record in group['records']:self.assertIn('target_responded',record['path_evidence'])
        verify(result)

    def test_multiple_roots_targets_unreachable_edges_and_thresholds(self):
        bundle,config=case(edges=(('A','B'),('B','T'),('X','Y')),extra=('Z',))
        config['targets']={'T':2.,'B':1.};config['thresholds']={'T':80.,'B':60.}
        result=analyze(direct_jobs(bundle),config)
        rows=[r for r in result['jobs'][0]['edges']['rankings'] if r['feeder']=='X']
        self.assertTrue(all(r['mean_loss']==0 for r in rows))
        self.assertEqual(result['jobs'][0]['weights'],{'B':1/3,'T':2/3})
        self.assertEqual(verify(result)['status'],'passed')

    def test_zero_baseline_relative_loss_is_not_applicable(self):
        bundle,config=case(edges=(('A','T'),),roots={'A':0.})
        bundle['model']['edges'][0].update(alpha=1.,beta=0.)
        result=analyze(direct_jobs(bundle),config)
        self.assertTrue(all(r['relative_loss'] is None for r in result['jobs'][0]['edges']['records']))
        verify(result)

    def test_invalid_common_baseline_never_per_edge_zero_fill(self):
        bundle,config=case(delta=35.)
        result=analyze(direct_jobs(bundle),config)
        edges=result['jobs'][0]['edges']
        self.assertEqual(edges['status'],'not_rankable')
        self.assertFalse(edges['rankings'])
        self.assertTrue(edges['exclusions'])
        verify(result)
        bundle,config=case();bundle['scenarios'][1]['node_values']['A']=None
        result=analyze(direct_jobs(bundle),config)
        self.assertEqual(result['jobs'][0]['edges']['common_baselines'],['s1'])
        self.assertTrue(all(r['count']==1 for r in result['jobs'][0]['edges']['rankings']))

    def test_extrapolation_not_clipped_or_treated_as_covered(self):
        bundle,config=case()
        for ranges in bundle['training_ranges'].values():
            for n in ranges:ranges[n]=[25.,80.]
        result=analyze(direct_jobs(bundle),config)
        self.assertEqual(result['status'],'complete')
        self.assertFalse(result['jobs'][0]['edges']['covered_baselines'])
        self.assertTrue(any(r['extrapolated'] for r in result['jobs'][0]['edges']['records']))

    def test_cod_sod_near_tie_and_finite_branch_switch(self):
        bundle,config=case(edges=(('A','T'),('B','T')),roots={'A':50.,'B':70.})
        for e in bundle['model']['edges']:e.update(alpha=.5,beta=80.)
        a=next(e for e in bundle['model']['edges'] if e['feeder']=='A');a['beta']=30.
        result=analyze(direct_jobs(bundle),config)
        intact=next(s for s in result['jobs'][0]['states'] if not s['changes'])
        self.assertEqual(intact['branches']['T']['branch_type'],'near_tie')
        self.assertTrue(all(r['gain'] is None for r in result['jobs'][0]['paths']['local_records']))
        verify(result)
        a['beta']=40.
        result=analyze(direct_jobs(bundle),config)
        self.assertTrue(any(r['switched'] for r in result['jobs'][0]['edges']['branch_records']))
        verify(result)

    def test_search_limit_and_evaluation_budget_report_honestly(self):
        config=deepcopy(self.config);config['max_paths']=1
        result=analyze(direct_jobs(self.bundle),config)
        self.assertEqual(result['path_status'],'truncated')
        self.assertFalse(result['jobs'][0]['paths']['search_complete'])
        verify(result)
        config['max_evaluations']=1
        with self.assertRaises(ModelError):analyze(direct_jobs(self.bundle),config)

    def test_invalid_config_and_cycle(self):
        for k,v in [('targets',{}),('targets',{'unknown':1}),('targets',{'T':0}),('targets',{'T':True}),
                    ('thresholds',{}),('primary_fraction',.2),('retained_fractions',[1,1]),
                    ('difference_step',0),('random_seed',True),('path_sources',['unknown'])]:
            config=deepcopy(self.config);config[k]=v
            with self.subTest(k=k,v=v),self.assertRaises(ModelError):analyze(direct_jobs(self.bundle),config)
        bundle=deepcopy(self.bundle)
        edge=deepcopy(bundle['model']['edges'][0]);edge.update(feeder='T',receiver='A')
        bundle['model']['edges'].append(edge);bundle['model']['case_extension']['delta']['A']=None
        with self.assertRaises(ModelError):direct_jobs(bundle)

    def test_source_hash_result_tampering_and_mapping_mismatch(self):
        bad=deepcopy(self.result);bad['jobs'][0]['states'][0]['J']=0
        with self.assertRaises(ModelError):verify(bad)
        bundle=deepcopy(self.bundle);bundle['mapping']={'capability_instances':{}}
        with self.assertRaises(ModelError):direct_jobs(bundle)

    def test_no_scenarios_in_frozen_job_is_not_rankable(self):
        jobs=direct_jobs(self.bundle);jobs[0]['scenarios']=[]
        result=analyze(jobs,self.config)
        self.assertEqual(result['status'],'not_rankable')
        self.assertEqual(verify(result)['scalar_state_checks'],0)

    def test_direct_cli_artifacts_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'input.json';config=root/'config.json'
            source.write_text(json.dumps(self.bundle),encoding='utf8');config.write_text(json.dumps(self.config),encoding='utf8')
            args=['--input',str(source),'--config',str(config),'--output-dir',str(root/'out')]
            with patch('builtins.print'):
                self.assertEqual(main(args),0)
                self.assertEqual(main(args),2)
            self.assertTrue((root/'out/独立核验.json').exists())
            self.assertEqual(len(list((root/'out').glob('*.png'))),4)
            manifest=json.loads((root/'out/manifest.json').read_text(encoding='utf8'))
            self.assertIn('分析报告.json',manifest)

    def test_directed_betweenness_independent_simple_chain(self):
        bundle,_=case(edges=(('A','B'),('B','T')))
        self.assertEqual([r['betweenness'] for r in structural_metrics(bundle['model'],{'T':1})],[2.,2.])


class FittedEdgeAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fdna.network_workflow import fit_network
        cls.network=dict(id='fitted_edge',nodes=['A','B','T'],edges=[dict(feeder='A',receiver='B'),dict(feeder='B',receiver='T')])
        cls.rows=[]
        for i in range(24):
            a=5+90*i/23;b=40+.6*a;t=40+.6*b
            cls.rows.append(dict(sample_id=f's{i:02}',base_case_id=f'b{i}',scenario_id='synthetic',fit_group='g',
                                 split='train' if i<18 else 'holdout',node_values=dict(A=a,B=b,T=t)))
        cfg=dict(input_role='observed',pool_scenarios=False,data_kind='simulated',
                 models={mode:settings(mode,['B','T'],starts=2,max_nfev=200,delta=0) for mode in ('base','fixed_delta','free_delta')})
        cls.fit=fit_network(cls.network,cls.rows,cfg)

    def test_all_frozen_models_and_no_refit(self):
        jobs=fitted_jobs(self.fit,self.rows)
        config=default_config({'T':1},['A']);config['baseline_policy']='evenly_spaced_holdout';config['baseline_count']=2
        with patch('fdna.network_workflow.fit_network',side_effect=AssertionError('no refit')):
            result=analyze(jobs,config)
            audit=verify(result)
        self.assertEqual(len(result['jobs']),3)
        self.assertEqual(audit['status'],'passed')
        self.assertTrue(all(j['edges']['available_baselines']==2 for j in result['jobs']))
        changed=deepcopy(self.rows);changed[0]['node_values']['A']=1
        with self.assertRaises(ModelError):fitted_jobs(self.fit,changed)

    def test_missing_fit_stays_explicit_and_no_holdout_not_rankable(self):
        report=deepcopy(self.fit)
        report['jobs'][0]['local_fits'][0]['fit']=None
        result=analyze(fitted_jobs(report,self.rows),default_config({'T':1},['A']))
        self.assertEqual(result['jobs'][0]['edges']['status'],'not_rankable')
        verify(result)

    def test_incomplete_or_repeated_frozen_parameters_rejected(self):
        for kind in ('missing','duplicate','wrong_receiver'):
            report=deepcopy(self.fit)
            row=report['jobs'][0]['local_fits'][0]['fit']['receivers'][0]
            if kind=='missing':row['parameters'].pop()
            elif kind=='duplicate':row['parameters'].append(deepcopy(row['parameters'][0]))
            else:row['receiver']='not_the_receiver'
            with self.subTest(kind=kind),self.assertRaises(ModelError):fitted_jobs(report,self.rows)

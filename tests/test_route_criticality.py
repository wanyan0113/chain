from copy import deepcopy
import unittest
from fdna.route_criticality import analyze
from fdna.route_criticality_verify import verify
from fdna.edge_analysis import default_config
from fdna.graph_analysis import analyze as graph,from_model
from fdna.model import ModelError


def fixture(edges,targets=None,sources=None,probability=None):
    nodes=sorted({n for pair in edges for n in pair})
    model=dict(id='route-test',nodes=[dict(id=n,label=n) for n in nodes],edges=[dict(feeder=a,receiver=b,alpha=.6,beta=80) for a,b in edges])
    config=default_config(targets or {'T':1},sources or ['S'])
    if probability is not None:
        config['route_analysis']=dict(edge_probabilities=[dict(feeder=a,receiver=b,probability=probability) for a,b in edges],probability_basis='explicit synthetic independent edge probabilities')
    return model,config


class RouteTests(unittest.TestCase):
    def calculate(self,model,config):
        result=analyze(model,config,graph(from_model(model)),{})
        self.assertEqual(verify(model,config,result)['status'],'passed')
        return result

    def test_chain_positions_tie_no_artificial_decision_superiority(self):
        m,c=fixture([('S','D'),('D','T')]);r=self.calculate(m,c)
        self.assertEqual({v['score'] for v in r['node_rankings']},{1})
        self.assertEqual({v['deletion_loss'] for v in r['node_rankings']},{1})
        self.assertTrue(next(v for v in r['node_rankings'] if v['id']=='T')['is_evaluation_target'])

    def test_shared_confluence_weighted_R_and_deletion(self):
        edges=[(s,'C') for s in ['S1','S2','S3']]+[('C',t) for t in ['T1','T2','T3']]
        m,c=fixture(edges,{t:1 for t in ['T1','T2','T3']},['S1','S2','S3']);r=self.calculate(m,c)
        self.assertEqual(len(r['routes']),9)
        self.assertEqual(r['node_rankings'][0]['id'],'C')
        self.assertAlmostEqual(r['node_rankings'][0]['score'],3)
        root=next(v for v in r['node_rankings'] if v['id']=='S1')
        self.assertEqual(root['deletion_loss'],0)
        self.assertAlmostEqual(r['node_rankings'][0]['deletion_loss'],1)
        self.assertEqual(r['route_scope'],'topology_only')

    def test_task_binding_keeps_sources_targets_and_each_edge_in_one_task(self):
        edges=[(s,'C') for s in ['S1','S2','S3']]+[('C',t) for t in ['T1','T2','T3']]
        m,c=fixture(edges,{t:1 for t in ['T1','T2','T3']},['S1','S2','S3'])
        refs={f'job{i}':[dict(node=n,chain_id=f'chain{i}') for n in (f'S{i}','C',f'T{i}')] for i in range(1,4)}
        mapping=dict(task_references=refs,candidates=[dict(feeder=a,receiver=b,exported=True,references=[dict(task=f'job{i}',chain_id=f'chain{i}')]) for i in range(1,4) for a,b in [(f'S{i}','C'),('C',f'T{i}')]])
        result=analyze(m,c,graph(from_model(m)),{},mapping)
        self.assertEqual(verify(m,c,result,mapping)['status'],'passed')
        self.assertEqual(len(result['routes']),3)
        self.assertEqual({tuple(p['nodes']) for p in result['routes']},{(f'S{i}','C',f'T{i}') for i in range(1,4)})
        shared=next(n for n in result['node_rankings'] if n['id']=='C')
        self.assertAlmostEqual(shared['score'],1);self.assertAlmostEqual(shared['deletion_loss'],1)
        for n in result['node_rankings']:
            if n['id']!='C':self.assertAlmostEqual(n['score'],1/3);self.assertAlmostEqual(n['deletion_loss'],1/3)
        for edge in result['edge_rankings']:self.assertAlmostEqual(edge['deletion_loss'],1/3)
        self.assertTrue(all(len(cut['minimal_cut_targets'])==1 for cut in result['cut_sets'] if cut['budget']==1))
        corrupted=deepcopy(result);corrupted['routes'][0]['nodes'][-1]='T3' if corrupted['routes'][0]['nodes'][-1]!='T3' else 'T1'
        with self.assertRaises(ModelError):verify(m,c,corrupted,mapping)
        # Broader node membership cannot authorize edges from another task.
        for task in mapping['task_references'].values():
            task.extend(dict(node=n,chain_id=task[0]['chain_id']) for n in ['S1','S2','S3','T1','T2','T3'] if n not in {v['node'] for v in task})
        broader=analyze(m,c,graph(from_model(m)),{},mapping)
        self.assertEqual(len(broader['routes']),3)

    def test_task_conditioned_fdna_asymmetric_inputs_do_not_leak(self):
        from excel_entry.edge_analysis_lab import example
        from fdna.edge_analysis import analyze as fdna
        from fdna.edge_analysis_io import direct_jobs
        from fdna.edge_analysis_verify import verify as audit
        request=example('capabilities')['request']
        model=request['input']['model'];labels={n['label'].split(' · ')[0]:n['id'] for n in model['nodes']}
        request['input']['scenarios']=[dict(id='asymmetric',basis='task isolation counterexample',node_values={labels['O1']:10.,labels['O2']:50.,labels['O3']:90.})]
        report=fdna(direct_jobs(request['input']),request['config']);self.assertEqual(audit(report)['status'],'passed')
        job=report['jobs'][0];data=job['nodes_analysis'];shared=labels['C_shared']
        baseline=next(s for s in job['states'] if not s['changes'])
        for target,value in [('F1',67.6),('F2',82.),('F3',96.4)]:self.assertAlmostEqual(baseline['values'][labels[target]],value)
        root=next(r for r in data['records'] if r['id']==labels['O1'] and r['fraction']==0)
        self.assertAlmostEqual(root['values'][labels['F1']],64.)
        self.assertEqual(root['per_node_loss'][labels['F2']],0);self.assertEqual(root['per_node_loss'][labels['F3']],0)
        for r in data['records']:
            if r['id']==shared and r['fraction']==.5:
                self.assertEqual(sorted(r['task_forced_values'].values()),[23.,35.,47.])
        edge=next(s for s in job['states'] if s['changes']==[[labels['O1'],shared,0.]])
        self.assertEqual(edge['values'][labels['F2']],82.);self.assertEqual(edge['values'][labels['F3']],96.4)
        self.assertEqual(len(job['route_criticality']['routes']),3)
        for p in job['paths']['paths']:
            own=next(c for c in job['model_snapshot']['task_contexts'] if c['id']==p['context_id'])
            self.assertTrue(all(e in own['edges'] for e in p['edges']))
        self.assertTrue(all(abs(r['gain']-.36)<1e-12 for r in job['paths']['local_records'] if r['budget']==2))

    def test_diamond_exact_probability_shared_events_and_pair_cut(self):
        m,c=fixture([('S','B'),('S','C'),('B','T'),('C','T')],probability=.5);r=self.calculate(m,c)
        self.assertEqual(r['probability_states'],16)
        self.assertAlmostEqual(r['baseline_effectiveness'],7/16)
        b=next(v for v in r['node_rankings'] if v['id']=='B')
        self.assertAlmostEqual(b['score'],.25);self.assertAlmostEqual(b['deletion_loss'],3/16)
        cut=next(v for v in r['cut_sets'] if v['edges']==[['S','B'],['S','C']])
        self.assertEqual(cut['minimal_cut_targets'],['T']);self.assertAlmostEqual(cut['loss'],7/16)
        self.assertAlmostEqual(cut['sum_single_losses'],6/16)

    def test_weighted_multiple_targets(self):
        m,c=fixture([('S','A'),('A','T1'),('S','B'),('B','T2')],{'T1':3,'T2':1});r=self.calculate(m,c)
        a=next(v for v in r['node_rankings'] if v['id']=='A')
        self.assertAlmostEqual(a['score'],.75);self.assertAlmostEqual(a['deletion_loss'],.75)

    def test_probability_zero_and_one_no_pseudo_samples(self):
        m,c=fixture([('S','T')],probability=0);r=self.calculate(m,c)
        self.assertEqual(r['probability_states'],1);self.assertEqual(r['baseline_effectiveness'],0)

    def test_no_probability_inferred_from_fdna_parameters(self):
        m,c=fixture([('S','T')]);r=self.calculate(m,c);m['edges'][0]['alpha']=.9;m['edges'][0]['beta']=20
        changed=self.calculate(m,c)
        self.assertEqual(r['node_rankings'],changed['node_rankings'])
        self.assertEqual(r['mode'],'deterministic_topology_no_probability_estimate')

    def test_caps_publish_no_partial_ranking(self):
        m,c=fixture([('S','B'),('S','C'),('B','T'),('C','T')]);c['route_analysis']={'max_routes':1}
        r=analyze(m,c,graph(from_model(m)),{});self.assertEqual(r['status'],'route_search_truncated');self.assertEqual(r['node_rankings'],[])
        c['route_analysis']={'max_operations':1};r=analyze(m,c,graph(from_model(m)),{})
        self.assertEqual(r['status'],'budget_exceeded');self.assertEqual(r['edge_rankings'],[])

    def test_missing_probabilities_and_tampered_outputs_rejected(self):
        m,c=fixture([('S','B'),('B','T')],probability=.8);broken=deepcopy(c);broken['route_analysis']['edge_probabilities'].pop()
        with self.assertRaises(ModelError):analyze(m,broken,graph(from_model(m)),{})
        r=self.calculate(m,c);r['node_rankings'][0]['score']+=.1
        with self.assertRaises(ModelError):verify(m,c,r)

    def test_redundant_web_fixture_and_indirect_loss_decomposition(self):
        from excel_entry.edge_analysis_lab import example
        from fdna.edge_analysis import analyze as fdna
        from fdna.edge_analysis_io import direct_jobs
        from fdna.edge_analysis_verify import verify as verify_all
        request=example('route_validation')['request'];result=fdna(direct_jobs(request['input']),request['config'])
        self.assertEqual(verify_all(result)['route_criticality'][0]['status'],'passed')
        r=result['jobs'][0]['route_criticality']
        self.assertEqual(r['node_rankings'][0]['id'],'C');self.assertAlmostEqual(r['baseline_effectiveness'],.801792)
        self.assertEqual(r['probability_states'],128)
        for row in result['jobs'][0]['nodes_analysis']['rankings']:
            self.assertAlmostEqual(row['direct_target_mean_loss']+row['downstream_target_mean_loss'],row['mean_loss'])
            if row['id'] in ('T1','T2'):self.assertEqual(row['downstream_target_mean_loss'],0)

    def test_deterministic_generated_small_dags_with_mixed_probabilities(self):
        import random
        rng=random.Random(20261208);nodes=['S','A','B','C','T']
        for _ in range(12):
            edges={('S','T')}|{(a,b) for i,a in enumerate(nodes) for b in nodes[i+1:] if rng.random()<.35}
            m,c=fixture(sorted(edges),probability=.5)
            for row in c['route_analysis']['edge_probabilities']:row['probability']=rng.choice([0.,.3,.8,1.])
            self.calculate(m,c)


if __name__=='__main__':unittest.main()

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from fdna.graph_analysis import analyze, compare, from_model, topology, topology_sha, VERSION, METRICS
from fdna.graph_analysis_verify import verify
from fdna.graph_analysis_io import main
from fdna.edge_analysis import analyze as analyze_fdna
from fdna.edge_analysis_io import direct_jobs
from fdna.edge_analysis_verify import verify as verify_fdna
from fdna.model import ModelError
from fdna.structure import digest
from tests.test_fdna_edge_analysis import case


def graph(nodes=('A','B','C','D'), edges=(('A','B'),('B','C'),('C','D'))):
    return dict(format_version=VERSION,id='fixture',nodes=list(nodes),edges=[dict(feeder=a,receiver=b) for a,b in edges])


class GraphAnalysisTests(unittest.TestCase):
    def calculate(self,g):
        r=analyze(g);self.assertEqual(verify(r)['status'],'passed')
        return r,{n['id']:n for n in r['nodes']}

    def test_chain_hand_values_and_direction(self):
        r,n=self.calculate(graph())
        self.assertEqual(n['A']['out_degree'],1);self.assertEqual(n['A']['in_degree'],0)
        self.assertEqual(n['B']['betweenness'],2);self.assertAlmostEqual(n['C']['betweenness_normalized'],1/3)
        self.assertEqual(n['A']['closeness_out'],.5);self.assertEqual(n['D']['closeness_in'],.5)
        self.assertEqual(n['D']['closeness_out'],0);self.assertAlmostEqual(n['A']['harmonic_out'],11/18)
        self.assertEqual([r['rank'] for r in r['rankings']['betweenness']], [1,1,3,3])

    def test_diamond_splits_shortest_paths(self):
        _,n=self.calculate(graph(edges=(('A','B'),('A','C'),('B','D'),('C','D'))))
        self.assertEqual(n['B']['betweenness'],.5);self.assertEqual(n['C']['betweenness'],.5)
        self.assertEqual(n['A']['betweenness'],0)

    def test_disconnected_and_isolates_use_global_normalization(self):
        r,n=self.calculate(graph(nodes=('A','B','X','Y','Z'),edges=(('A','B'),('X','Y'))))
        self.assertEqual(n['A']['closeness_out'],.25);self.assertEqual(n['A']['closeness_reachable_out'],1)
        self.assertEqual(n['Z']['harmonic_in'],0);self.assertEqual(r['graph_summary']['isolates'],['Z'])
        self.assertEqual(r['graph_summary']['weak_components'],[['A','B'],['X','Y'],['Z']])

    def test_one_two_nodes_and_no_edges(self):
        for g in (graph(nodes=('A',),edges=()),graph(nodes=('A','B'),edges=(('A','B'),)),graph(edges=())):
            r,n=self.calculate(g)
            self.assertTrue(all(v['betweenness_normalized']==0 for v in n.values()))
            self.assertTrue(all(isinstance(v['closeness_in'],(float,int)) for v in n.values()))

    def test_invalid_and_weighted_graphs_rejected(self):
        base=graph()
        variants=[dict(base,nodes=[]),dict(base,nodes=['A','A']),dict(base,weighted=True),dict(base,directed=False),
                  dict(base,edge_length=.5),dict(base,weights={}),graph(edges=(('A','A'),)),
                  graph(edges=(('A','B'),('A','B'))),graph(edges=(('A','X'),)),graph(edges=(('A','B'),('B','A')))]
        weighted=deepcopy(base);weighted['edges'][0]['weight']=1;variants.append(weighted)
        for g in variants:
            with self.subTest(g=g),self.assertRaises(ModelError):analyze(g)

    def test_projection_does_not_use_fdna_parameters_or_scores(self):
        bundle,_=case();model=bundle['model'];g=from_model(model);r=analyze(g)
        other=deepcopy(model)
        for e in other['edges']:e.update(alpha=None,beta=None)
        other['score']=.99
        s=analyze(from_model(other))
        self.assertEqual(r['nodes'],s['nodes']);self.assertEqual(r['topology_sha256'],s['topology_sha256'])
        self.assertIn('alpha',g['source']['excluded_edge_fields'])
        other['edges'][0]['weight']=.5
        with self.assertRaises(ModelError):from_model(other)

    def test_random_small_dags_crosscheck_networkx(self):
        import networkx as nx
        rng=random.Random(20261205)
        for size in range(1,10):
            for repetition in range(6):
                ids=[f'n{i}' for i in range(size)];edges=[(a,b) for i,a in enumerate(ids) for b in ids[i+1:] if rng.random()<.35]
                r,n=self.calculate(graph(ids,edges));G=nx.DiGraph();G.add_nodes_from(ids);G.add_edges_from(edges)
                bet=nx.betweenness_centrality(G,normalized=True,weight=None,endpoints=False)
                cin=nx.closeness_centrality(G,distance=None,wf_improved=True)
                cout=nx.closeness_centrality(G.reverse(copy=True),distance=None,wf_improved=True)
                hin=nx.harmonic_centrality(G,distance=None);hout=nx.harmonic_centrality(G.reverse(copy=True),distance=None)
                for v in ids:
                    self.assertAlmostEqual(n[v]['betweenness_normalized'],bet[v])
                    self.assertAlmostEqual(n[v]['closeness_in'],cin[v]);self.assertAlmostEqual(n[v]['closeness_out'],cout[v])
                    self.assertAlmostEqual(n[v]['harmonic_in'],hin[v]/(size-1) if size>1 else 0)
                    self.assertAlmostEqual(n[v]['harmonic_out'],hout[v]/(size-1) if size>1 else 0)

    def test_rehashed_tampering_detected(self):
        report,_=self.calculate(graph())
        for field in ('value','rank','direction','policy','component'):
            r=deepcopy(report)
            if field=='value':r['nodes'][0]['betweenness']+=1
            if field=='rank':r['rankings']['in_degree'][0]['rank']+=1
            if field=='direction':r['nodes'][0]['closeness_in']=r['nodes'][0]['closeness_out']
            if field=='policy':r['policy']['weighted']=True
            if field=='component':r['graph_summary']['weak_components']=[]
            r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
            with self.subTest(field=field),self.assertRaises(ModelError):verify(r)

    def test_same_topology_cached_but_labels_and_source_bindings_separate(self):
        cache={};g=graph();a=analyze(g,cache=cache)
        other=deepcopy(g);other['nodes']=[dict(id=n,label='new '+n,mapping={'subject':n}) for n in g['nodes']]
        other['source']={'basis':'different provenance, same edges'}
        b=analyze(other,cache=cache);verify(b)
        self.assertEqual(len(cache),1);self.assertNotEqual(a['input_sha256'],b['input_sha256'])
        self.assertEqual(a['rankings'],b['rankings']);self.assertEqual(b['nodes'][0]['label'],'new A')
        self.assertIsNone(a['nodes'][0]['mapping']);self.assertEqual(b['nodes'][0]['mapping'],{'subject':'A'})

    def test_comparison_binding_and_unavailable_functional_values(self):
        bundle,config=case();report=analyze_fdna(direct_jobs(bundle),config);verify_fdna(report)
        job=report['jobs'][0];c=job['structure_comparison']
        self.assertEqual(len(c['comparisons']),3*len(config['retained_fractions']))
        self.assertTrue(all(r['fdna_rank'] is not None for r in c['comparisons'][0]['rows']))
        wrong=analyze(graph())
        with self.assertRaisesRegex(ModelError,'拓扑不一致'):compare(wrong,job,config)
        bundle['scenarios'][0]['node_values']['A']=None;bundle['scenarios'][1]['node_values']['A']=None
        report=analyze_fdna(direct_jobs(bundle),config);verify_fdna(report)
        self.assertTrue(all(r['mean_loss'] is None for g in report['jobs'][0]['structure_comparison']['comparisons'] for r in g['rows']))
        self.assertEqual(report['jobs'][0]['structure']['status'],'complete')

    def test_cli_standalone_and_comparison_export(self):
        with tempfile.TemporaryDirectory() as directory,redirect_stdout(io.StringIO()):
            root=Path(directory);inp=root/'topology.json';inp.write_text(json.dumps(graph()),encoding='utf8')
            self.assertEqual(main(['--input',str(inp),'--output-dir',str(root/'out')]),0)
            self.assertTrue((root/'out/job-1/结构排名.png').is_file())
            self.assertEqual(main(['--input',str(inp),'--output-dir',str(root/'out')]),2)
            bundle,config=case();report=analyze_fdna(direct_jobs(bundle),config)
            source=root/'fdna.json';source.write_text(json.dumps(report),encoding='utf8')
            self.assertEqual(main(['--fdna-report',str(source),'--output-dir',str(root/'joint')]),0)
            self.assertTrue((root/'joint/job-1/结构功能对照.csv').is_file())
            self.assertEqual(main(['--input',str(inp),'--compare-report',str(source),'--output-dir',str(root/'wrong')]),2)

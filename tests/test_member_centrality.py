from copy import deepcopy
import unittest
from task_flow.member_centrality import calculate,verify,METHODS
from task_flow.member_criticality import analyze
from task_flow.member_analysis_verify import verify_member_analysis
from task_flow.joint_identity import sha
from tests.test_member_criticality import small_graph,config


def topology(pairs):
    ids=sorted({v for pair in pairs for v in pair})
    graph=dict(nodes=[dict(id=v,physical_id=v) for v in ids],
        members=[dict(id=v,role_ids=[v]) for v in ids],edges=[])
    for i,(a,b) in enumerate(pairs):
        graph['edges'].append(dict(id=str(i),**{'from':a,'to':b},draw_group=str(i),required_members=[a,b]))
    return graph,[dict(edge_id=str(i),value=.5) for i in range(len(pairs))]


class CentralityTests(unittest.TestCase):
    def test_reference_11_figure3_and_table1(self):
        # Manually transcribed from supplied paper Fig.3, 10 vertices/16 edges.
        pairs=[(1,2),(2,3),(3,1),(2,4),(4,5),(5,6),(6,7),(7,8),(8,9),(9,10),
               (10,1),(5,9),(5,8),(10,7),(10,4),(7,9)]
        c=calculate(*topology([(str(a),str(b)) for a,b in pairs]));a=c['activity_loop']
        self.assertEqual(a['loop_count'],11);self.assertEqual(a['longest_loop_edges'],9)
        for key,expected in [('loop_betweenness',[.45,.45,.09,.73,.73,.36,.55,.45,.91,.91]),
                             ('relative_importance',[2.28,2.80,.77,3.01,3.69,2.43,3.13,2.76,3.32,4.03]),
                             ('normalized_importance',[.21,.39,0,.48,.73,.15,.59,.41,.72,1])]:
            for i,value in enumerate(expected,1):self.assertAlmostEqual(a[key][str(i)],value,delta=.0051)
        # Paper table impact factors imply divisor 10, although text says 9
        # edges. Preserve formula results rather than forcing table values.
        self.assertAlmostEqual(a['impact_factor']['1'],.7333333333333333)
        self.assertAlmostEqual(a['importance']['1'],3.1136363636363638)
        self.assertEqual(verify(c)['status'],'passed')

    def test_no_cycle_and_equal_range_conventions(self):
        c=calculate(*topology([('a','b'),('b','c')]))
        self.assertTrue(all(v is None for v in c['activity_loop']['impact_factor'].values()))
        self.assertFalse(any(c['values']['activity_loop_importance'].values()))
        self.assertFalse(any(c['activity_loop']['normalized_importance'].values()));verify(c)

    def test_dependency_distance_is_within_a_shared_cycle(self):
        c=calculate(*topology([('a','b'),('b','c'),('c','a'),('c','d')]))
        self.assertNotIn('d',c['activity_loop']['cycle_distance']['a'])
        self.assertEqual(c['activity_loop']['cycle_distance']['a']['c'],2)
        self.assertEqual(c['activity_loop']['status'],'complete');verify(c)

    def test_directed_triangle(self):
        c=calculate(*topology([('a','b'),('b','c'),('c','a')]))
        self.assertEqual(c['values']['member_degree'],dict.fromkeys('abc',2))
        self.assertEqual(c['values']['member_strength'],dict.fromkeys('abc',1))
        self.assertEqual(c['values']['directed_betweenness'],dict.fromkeys('abc',1))
        self.assertEqual(c['values']['simple_cycle_share'],dict.fromkeys('abc',1))
        self.assertEqual(c['cycles'],[['a','b','c']]);self.assertEqual(verify(c)['status'],'passed')

    def test_tied_shortest_paths_and_no_cycles(self):
        c=calculate(*topology([('a','b'),('a','c'),('b','d'),('c','d')]))
        self.assertEqual(c['values']['directed_betweenness'],dict(a=0,b=.5,c=.5,d=0))
        self.assertFalse(any(c['values']['simple_cycle_share'].values()))
        verify(c)

    def test_shared_group_dedup_self_handoff_and_relays(self):
        g,p=topology([('a','b'),('a','b'),('b','b')]);g['edges'][1]['draw_group']='0'
        c=calculate(g,p)
        self.assertEqual(c['values']['member_strength'],dict(a=.5,b=.5))
        g['members'].append(dict(id='r',role_ids=['relay']))
        g['edges'][0].update(relay_roles=['relay'],required_members=['a','b','r'])
        c=calculate(g,p)
        self.assertEqual(c['values']['member_degree']['r'],2)
        verify(c)

    def test_cycle_bound_is_explicit(self):
        c=calculate(*topology([('a','b'),('b','a'),('a','c'),('c','a')]),max_cycles=1)
        self.assertFalse(c['cycle_search']['complete'])
        self.assertEqual(len(c['cycles']),1)
        self.assertEqual(c['activity_loop']['status'],'provisional_partial_cycles')
        verify(c)

    def test_integrated_removal_curves_and_tamper(self):
        g=small_graph();r=analyze(g,config(g))
        self.assertEqual(verify_member_analysis(g,r)['status'],'passed')
        for method in METHODS:
            self.assertEqual(len(r['deletion_curves'][method]),len(r['used_members'])+1)
            self.assertAlmostEqual(r['deletion_curves'][method][-1]['frozen_execution'],0)
        bad=deepcopy(r);bad['structural_comparison']['values']['member_strength']['executor']+=1
        bad['result_hash']=sha({k:v for k,v in bad.items() if k!='result_hash'})
        self.assertEqual(verify_member_analysis(g,bad)['status'],'failed')
        for field in ('relative_importance','importance','normalized_importance'):
            bad=deepcopy(r);bad['structural_comparison']['activity_loop'][field]['executor']+=1
            bad['result_hash']=sha({k:v for k,v in bad.items() if k!='result_hash'})
            self.assertEqual(verify_member_analysis(g,bad)['status'],'failed')


if __name__=='__main__':unittest.main()

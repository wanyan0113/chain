"""Hand-solvable task-chain sweeps, coverage masks and native-core comparisons."""
from copy import deepcopy
import unittest

from fdna.workflow_common import make_model
from fdna.formation_dependency_sweep import Recurrence,support_check,sweep,qualitative
from fdna.additive import ADDITIVE_MODEL


def fixture():
    network=dict(id='two_tasks',nodes=['R0','D0','A0','R1','D1','A1'],edges=[
        dict(feeder='R0',receiver='D0'),dict(feeder='D0',receiver='A0'),
        dict(feeder='R1',receiver='D1'),dict(feeder='D1',receiver='A1')])
    model=make_model(network)
    for edge in model['edges']:edge.update(alpha=.8 if edge['receiver'].startswith('D') else .9,beta=50.)
    extension=dict(model=ADDITIVE_MODEL,basis='synthetic exact linear output oracle',
                   delta_values={'D0':-20.,'D1':-20.,'A0':-10.,'A1':-10.},output_policy='no_clipping')
    ranges={n:{'R'+n[-1]:[20.,80.]} if n.startswith('D') else {'D'+n[-1]:[16.,64.]}
            for n in ['D0','A0','D1','A1']}
    return network,model,extension,ranges


class DependencySweepTests(unittest.TestCase):
    def setUp(self):
        self.network,self.model,self.extension,self.ranges=fixture()
        self.engine=Recurrence(self.model,self.extension)

    def test_hand_solved_indirect_response(self):
        s=sweep(self.engine,'R0','A0',self.ranges,[0,20,50,80,100])
        for actual,expected in zip(s['grid_y'],[0,14.4,36,57.6,72]):self.assertAlmostEqual(actual,expected)
        self.assertAlmostEqual(s['summary']['supported_gain'],.72)

    def test_direct_decision_clamp_suspends_its_incoming_equation(self):
        s=sweep(self.engine,'D0','A0',self.ranges,[0,20,50,80,100])
        self.assertAlmostEqual(s['grid_y'][2],45.)
        self.assertAlmostEqual(s['summary']['supported_gain'],.9)

    def test_other_task_not_changed(self):
        base=self.engine.compute({'R0':100.,'R1':100.})
        changed=self.engine.compute({'R0':100.,'R1':100.},{'R0':0.})
        self.assertEqual(base['A1'],changed['A1']);self.assertEqual(base['D1'],changed['D1'])

    def test_input_support_propagates_to_intermediate_equations(self):
        s=sweep(self.engine,'R0','A0',self.ranges,list(range(101)))
        self.assertEqual(s['summary']['supported_x_range'],[20,80])
        self.assertEqual(s['summary']['supported_points'],61)

    def test_suspended_equation_not_counted_as_extrapolation(self):
        # R0=100 lies outside D0's input support, but D0 is forced and not evaluated.
        s=sweep(self.engine,'D0','A0',self.ranges,list(range(101)))
        self.assertEqual(s['summary']['supported_x_range'],[16,64])
        self.assertTrue(s['inside_affected_training_support'][50])

    def test_support_boundary_inclusive(self):
        values=self.engine.compute({'R0':100.,'R1':100.},{'R0':20.})
        self.assertFalse(support_check(self.engine,values,{'D0','A0'},self.ranges))

    def test_terminal_self_control_not_dependency_ranking(self):
        s=sweep(self.engine,'A0','A0',self.ranges,[0,50,100])
        self.assertEqual(s['grid_y'],[0.,50.,100.]);self.assertFalse(s['summary']['rank_eligible'])
        self.assertEqual(s['kind'],'direct_target_control')

    def test_normal_roots_do_not_force_endogenous_nodes_to_100(self):
        baseline=self.engine.compute({'R0':100.,'R1':100.})
        self.assertAlmostEqual(baseline['D0'],80.);self.assertAlmostEqual(baseline['A0'],72.)

    def test_negative_extrapolations_are_preserved(self):
        model=deepcopy(self.model)
        next(e for e in model['edges'] if e['receiver']=='D0')['beta']=5.
        s=sweep(Recurrence(model,self.extension),'R0','A0',self.ranges,[0,50,100])
        self.assertAlmostEqual(s['grid_y'][0],-13.5)
        self.assertTrue(s['outside_se_range'][0]);self.assertFalse(s['inside_affected_training_support'][0])

    def test_full_native_crosschecks(self):
        s=sweep(self.engine,'R0','A0',self.ranges,[0,50,100])
        self.assertEqual(s['checks']['core_crosschecks'],3)
        self.assertLess(s['checks']['core_max_difference'],1e-10)

    def test_qualitative_direct_and_indirect_paths(self):
        nodes=[dict(id=n,artifact_id=n,task_id='T'+n[-1]) for n in self.network['nodes']]
        q=qualitative(self.network,nodes)
        self.assertEqual((len(q['direct']),len(q['indirect']),q['cross_task_supply_edges']),(4,2,0))

    def test_unknown_or_unreachable_nodes_rejected(self):
        with self.assertRaises(ValueError):sweep(self.engine,'R0','A1',self.ranges,[0,100])
        with self.assertRaises(ValueError):self.engine.compute({'R0':100.,'R1':100.},{'unknown':0.})

    def test_nonmonotone_or_invalid_grid_rejected(self):
        with self.assertRaises(ValueError):sweep(self.engine,'R0','A0',self.ranges,[100,0])
        with self.assertRaises(ValueError):sweep(self.engine,'R0','A0',self.ranges,[-1,50,100])

    def test_base_core_also_matches(self):
        s=sweep(Recurrence(self.model),'R0','A0',self.ranges,[0,50,100])
        self.assertLess(s['checks']['core_max_difference'],1e-10)
        self.assertAlmostEqual(s['grid_y'][-1],100.)


if __name__=='__main__':unittest.main()

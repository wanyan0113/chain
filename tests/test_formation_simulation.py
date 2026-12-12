"""Designed SE cases and invariants, not measured/OWL or fitted FDNA evidence."""
from copy import deepcopy
import unittest

from fdna.formation_source import POLICY
from fdna.formation_simulation import configuration,run
from fdna.structure import digest


def fixture():
    nodes=[];edges=[]
    for i in range(3):
        for code,role,owner in [('R','insight','R'+str(i)),('D','coordination','shared-D'),('A','manifestation','A'+str(i))]:
            nodes.append(dict(id=code+str(i),role=role,physical_id=owner,task_id='T'+str(i)))
        edges.extend([dict(feeder='R'+str(i),receiver='D'+str(i)),dict(feeder='D'+str(i),receiver='A'+str(i))])
    return dict(id='test_task_outputs',nodes=[n['id'] for n in nodes],edges=edges),dict(
        node_semantics='task_conditioned_outputs',relay_policy=deepcopy(POLICY),outputs=nodes)


class FormationSimulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.network,cls.side=fixture()
        cls.config=configuration(cls.network,cls.side,repetitions=1)
        cls.generated=run(cls.network,cls.side,cls.config)

    def test_reproducible(self):
        other=run(self.network,self.side,deepcopy(self.config))
        self.assertEqual(digest(self.generated),digest(other))

    def test_node_and_edge_order_does_not_change_samples(self):
        network,side=deepcopy(self.network),deepcopy(self.side)
        network['nodes'].reverse();network['edges'].reverse();side['outputs'].reverse()
        other=run(network,side,configuration(network,side,repetitions=1))
        self.assertEqual(self.generated['rows'],other['rows'])
        self.assertEqual(self.generated['baseline'],other['baseline'])

    def test_known_nominal_formula(self):
        # Shared D has intrinsic .96; T0 task condition is .96.
        expected=92*(.75+.25*.96)*(.90+.10*.96)
        self.assertAlmostEqual(self.generated['baseline']['D0'],expected,places=10)

    def test_shared_partner_fixed_profile_task_outputs_distinct(self):
        profiles={n['node_id']:n for n in self.config['node_profiles']}
        self.assertEqual(profiles['D0']['profile'],profiles['D1']['profile'])
        self.assertNotEqual(self.generated['baseline']['D0'],self.generated['baseline']['D1'])

    def test_grouped_split_no_replicate_or_environment_leak(self):
        seen={}
        for row in self.generated['rows']:
            seen.setdefault(row['base_case_id'],set()).add(row['split'])
        self.assertTrue(all(len(v)==1 for v in seen.values()))
        self.assertEqual({r['split'] for r in self.generated['rows']},{'train','holdout'})

    def test_small_noise_and_full_coverage(self):
        for row in self.generated['rows']:
            self.assertEqual(set(row['node_values']),set(self.network['nodes']))
            self.assertEqual(set(row['predictor_values']),set(self.network['nodes']))
            self.assertTrue(all(abs(row['node_values'][n]-row['predictor_values'][n])<=.200000001 for n in self.network['nodes']))

    def test_clean_environment_order(self):
        self.assertTrue(self.generated['report']['checks']['clean_environment_monotone'])

    def test_no_cross_task_intervention(self):
        self.assertTrue(self.generated['report']['checks']['task_local_interventions'])

    def test_designed_root_range_has_contrast(self):
        root=[r['predictor_values']['R0'] for r in self.generated['rows']]
        self.assertGreater(max(root)-min(root),60)

    def test_base_fdna_mismatch_reported_not_hidden(self):
        rows=[r for r in self.generated['report']['node_summaries'] if r['role']=='coordination']
        self.assertTrue(all(r['below_parent_fraction']==1 for r in rows))
        self.assertTrue(all(r['base_fdna_rmse_lower_bound']>0 for r in rows))

    def test_seed_changes_only_declared_random_parts(self):
        cfg=configuration(self.network,self.side,seed=123,repetitions=1)
        other=run(self.network,self.side,cfg)
        self.assertEqual(self.generated['baseline'],other['baseline'])
        self.assertNotEqual(self.generated['rows'],other['rows'])
        self.assertEqual(self.config['node_profiles'],cfg['node_profiles'])

    def test_profile_source_is_not_original_precision_or_score(self):
        self.assertNotIn('precision',self.config)
        self.assertEqual({p['profile']['tier'] for p in self.config['node_profiles'] if p['role']=='insight'}, {'higher','middle','lower'})

    def test_cross_task_dependency_rejected(self):
        net=deepcopy(self.network);net['edges'][0]['receiver']='D1'
        with self.assertRaises(ValueError):configuration(net,self.side)

    def test_config_tampering_rejected(self):
        cfg=deepcopy(self.config);cfg['bounded_noise']['root_jitter_se']=20
        with self.assertRaises(ValueError):run(self.network,self.side,cfg)

    def test_missing_task_role_rejected(self):
        side=deepcopy(self.side);side['outputs'].pop()
        with self.assertRaises(ValueError):configuration(self.network,side)

    def test_no_fdna_parameters_or_relay_degradation(self):
        self.assertFalse(self.config['relay_degradation'])
        self.assertTrue(all(set(n['weights'].values())=={1.} for n in self.config['mechanism']['nodes'].values()))
        self.assertTrue(all('alpha' not in n and 'beta' not in n for n in self.config['mechanism']['nodes'].values()))


if __name__=='__main__':
    unittest.main()

import unittest
from copy import deepcopy

from excel_entry.edge_analysis_lab import example, get, PREFIX
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs
from fdna.edge_analysis_verify import verify


class DifferentiatedTests(unittest.TestCase):
    def test_control_changes_exactly_one_parameter_and_is_served(self):
        original=example('selected')['request']
        control=example('differentiated')['request']
        restored=deepcopy(control['input'])
        restored['id']=original['input']['id']
        restored['basis']=original['input']['basis']
        changes=[]
        for a,b in zip(original['input']['model']['edges'],restored['model']['edges']):
            if a!=b:
                changes.append((a,b.copy()))
                b['alpha']=a['alpha']
        self.assertEqual(len(changes),1)
        self.assertEqual(changes[0][1]['alpha'],.9)
        self.assertEqual(restored,original['input'])
        self.assertEqual(original['config'],control['config'])
        self.assertEqual(get(PREFIX+'/examples/differentiated')[0],200)

    def test_symmetry_sensitivity_path_gain_and_unaffected_chains(self):
        request=example('differentiated')['request']
        result=analyze(direct_jobs(request['input']),request['config'])
        audit=verify(result)
        self.assertEqual(audit['status'],'passed')
        job=result['jobs'][0]
        names={n['id']:n['label'].split(' · ')[0] for n in request['input']['model']['nodes']}
        values={names[r['id']]:r['mean_loss'] for r in job['nodes_analysis']['rankings'] if r['fraction']==0}
        self.assertAlmostEqual(values['D101'],values['D33'])
        self.assertAlmostEqual(values['D132'],.21)
        self.assertAlmostEqual(values['R87'],.09)
        self.assertAlmostEqual(values['A134'],.73/3)
        edges={names[r['feeder']]:r['mean_loss'] for r in job['edges']['rankings'] if r['fraction']==0}
        self.assertAlmostEqual(edges['D132'],.21)
        self.assertAlmostEqual(edges['R87'],.09)
        original=example('selected')['request']
        base=analyze(direct_jobs(original['input']),original['config'])['jobs'][0]
        self.assertEqual(job['structure']['nodes'],base['structure']['nodes'])
        unchanged={n for n,label in names.items() if label in ('R95','D101','A68','R33','D33','A112')}
        for a,b in zip(job['nodes_analysis']['records'],base['nodes_analysis']['records']):
            for n in unchanged:self.assertEqual(a['values'][n],b['values'][n])
        for p in job['paths']['paths']:
            if len(p['nodes'])==3 and names[p['nodes'][0]]=='R87':
                row=next(r for r in job['paths']['local_rankings'] if r['id']==p['id'])
                self.assertAlmostEqual(row['mean_gain'],.54)
        for group in job['paths']['joint_by_budget']:
            if group['budget']==2:
                losses=sorted(r['mean_loss'] for r in group['rankings'])
                self.assertEqual(len(losses),3)
                for a,b in zip(losses,[.14,.14,.21]):self.assertAlmostEqual(a,b)


if __name__=='__main__':unittest.main()

"""On-demand intervention versus native sweep, ownership and HTTP boundaries."""
from copy import deepcopy
import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fdna.interactive_propagation import InteractivePropagation
from fdna.formation_dependency_sweep import sweep
from tests.test_formation_dependency_sweep import fixture
from excel_entry.formation_presentation import Presentation

def snapshot():
    network,model,extension,ranges=fixture()
    return dict(format_version='fdna-interactive-1.0',run_id='run',baseline_policy='all_exogenous_roots_100',
        nodes=[dict(id=n,member=n,task='T'+n[-1],role={'R':'insight','D':'coordination','A':'manifestation'}[n[0]]) for n in network['nodes']],
        jobs=[dict(model='delta',group='normal',fitted_model=model,extension=extension,training_predictor_ranges=ranges)])

class InteractiveTests(unittest.TestCase):
    def test_single_decimal_point_and_suspended_equation(self):
        engine=InteractivePropagation(snapshot(),'run')
        p=engine.point('T0','delta','normal','insight',37.5)
        self.assertAlmostEqual(p['nodes'][2]['current'],27.)
        p=engine.point('T0','delta','normal','coordination',37.5)
        self.assertEqual(p['nodes'][0]['current'],100.);self.assertAlmostEqual(p['nodes'][2]['current'],33.75)
        self.assertTrue(p['suspendedIncoming']);self.assertTrue(p['supported']);self.assertLess(p['checks']['core_max_difference'],1e-10)
    def test_points_equal_full_sweep(self):
        e=InteractivePropagation(snapshot(),'run');native,ranges,_,_=e.jobs['delta','normal']
        for role,node in (('insight','R0'),('coordination','D0'),('manifestation','A0')):
            s=sweep(native,node,'A0',ranges,list(range(101)))
            for x in range(101):
                p=e.point('T0','delta','normal',role,x)
                self.assertEqual(p['nodes'][2]['current'],s['grid_y'][x]);self.assertEqual(p['supported'],s['inside_affected_training_support'][x])
    def test_owned_input_and_cache_returns(self):
        raw=snapshot();e=InteractivePropagation(raw,'run');before=e.point('T0','delta','normal','insight',30)
        raw['jobs'][0]['extension']['delta_values']['D0']=-99
        self.assertEqual(before['nodes'],e.point('T0','delta','normal','insight',30)['nodes'])
        with patch('fdna.interactive_propagation.sweep',wraps=sweep) as calls:
            c=e.curve('T0','delta','normal');c['series'][0]['grid_y'][0]=999
            self.assertNotEqual(e.curve('T0','delta','normal')['series'][0]['grid_y'][0],999)
            self.assertEqual(calls.call_count,2)
        self.assertEqual(len(e.curves),1)
    def test_unknown_and_nonfinite_rejected(self):
        e=InteractivePropagation(snapshot(),'run')
        for x in (-1,101,float('nan'),float('inf'),True):
            with self.assertRaises(ValueError):e.point('T0','delta','normal','insight',x)
        for args in (('missing','delta','normal','insight',30),('T0','unknown','normal','insight',30),('T0','delta','normal','unknown',30)):
            with self.assertRaises(ValueError):e.point(*args)
        with self.assertRaises(ValueError):InteractivePropagation(snapshot(),'different-run')
    def test_negative_values_are_not_clipped(self):
        s=snapshot();s['jobs'][0]['fitted_model']['edges'][0]['beta']=5
        e=InteractivePropagation(s,'run');p=e.point('T0','delta','normal','insight',0)
        self.assertLess(p['nodes'][2]['current'],0);self.assertTrue(p['nodes'][2]['outsideRange']);self.assertFalse(p['supported'])
    def test_cross_task_supply_is_not_silently_omitted(self):
        s=snapshot()
        next(n for n in s['nodes'] if n['id']=='D0')['task']='T1'
        with self.assertRaisesRegex(ValueError,'cross-task'):InteractivePropagation(s,'run')
    def test_whitelisted_http_queries_and_tamper(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);data=dict(format_version='formation-presentation-1.0',run_id='run',interactive={},integrity=dict(complete=True,verified=True,blockers=[]))
            files={'data.json':json.dumps(data).encode(),'sources.json':b'{}','interactive-model.json':json.dumps(snapshot()).encode()}
            for n,b in files.items():(root/n).write_bytes(b)
            (root/'manifest.json').write_text(json.dumps({n:hashlib.sha256(b).hexdigest() for n,b in files.items()}))
            page=Presentation(root)
            status,body,_=page.get('/presentation/point?task=T0&model=delta&group=normal&role=insight&se=37.5')
            self.assertEqual(status,200);self.assertAlmostEqual(json.loads(body)['nodes'][2]['current'],27.)
            for q in ('se=nan','se=30&se=40','extra=1',''):
                self.assertEqual(page.get('/presentation/point?task=T0&model=delta&group=normal&role=insight&'+q)[0],400)
            self.assertEqual(page.get('/presentation/curve?task=T0&model=delta&group=normal')[0],200)
            (root/'interactive-model.json').write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'snapshot changed'):Presentation(root)
if __name__=='__main__':unittest.main()

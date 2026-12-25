"""Synthetic release metadata only. No actual downstream computations."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from workflow_tools.formation_closure import obligations, check_edges, delivery
from workflow_tools.formation_runtime import Runtime, atomic_json, run_lock


class Closure(unittest.TestCase):
    def test_request_coverage_and_branches(self):
        for n in (1,3):
            config={'tasks':[str(i) for i in range(n)]}
            for audit in (False,True):
                graph=obligations(config,'full',audit)
                self.assertEqual(len(graph),2*n+10+int(audit))
                self.assertEqual(set(graph),delivery.business_scope(config,None) |
                                 ({'score_audit'} if audit else set()))
                self.assertEqual('score_audit' in graph['joint_network'],audit)
                self.assertIn('dependency_scan',graph['final_report'])
                self.assertNotIn('interactive_point',graph)
                self.assertEqual(graph['fit_inputs'],{'task_output_structure','se_generation'})
                self.assertEqual(len(graph['fit_and_publish']),5)
        with self.assertRaises(ValueError):
            obligations(dict(tasks=['A'],interactive_query={}), 'full', True)

    def test_authority_and_stale_parents(self):
        graph=obligations({'tasks':['a']},'full',True)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'isolated'
            runtime=Runtime(root,'structural-check')
            def fixture(folder):
                atomic_json(folder/'fixture.json',dict(synthetic=True))
                return ['fixture.json'],[]
            with run_lock(root):
                for name,parents in graph.items():
                    runtime.stage(name,sorted(parents),lambda:{},fixture)
                runtime.finish(list(graph),dict(scope='fixture'))
                authority=delivery.read(root/'commit.json')
                doc=delivery.read(root/authority['final']['path'])
                rows=authority['stages']
                check_edges(graph,rows,doc['plan'])
                delivery.check_final(root,authority,set(graph),'full')
                for omitted in graph:
                    partial={k:v for k,v in rows.items() if k!=omitted}
                    plan=[item for item in doc['plan'] if item['stage']!=omitted]
                    with self.subTest(missing=omitted),self.assertRaises(ValueError):
                        check_edges(graph,partial,plan)
                for child,parents in graph.items():
                    for parent in parents:
                        for key,wrong in [('revision','obsolete'),('publication_sha256','0'*64)]:
                            copy=deepcopy(rows)
                            copy[child]['signature']['parents'][parent][key]=wrong
                            with self.subTest(child=child,parent=parent,field=key),self.assertRaises(ValueError):
                                check_edges(graph,copy,doc['plan'])
                with self.assertRaises(ValueError):
                    check_edges(graph,rows,doc['plan'][::-1])
                for defect in ('missing','wrong_digest','wrong_run'):
                    copy=deepcopy(authority)
                    if defect=='missing':
                        copy['final']=None
                    elif defect=='wrong_digest':
                        copy['final']['sha256']='0'*64
                    else:
                        copy['run_id']='different'
                    with self.subTest(final=defect),self.assertRaises((ValueError,TypeError)):
                        delivery.check_final(root,copy,set(graph),'full')
                # The current controller remains authoritative; the reader cannot repair or republish.
                self.assertEqual(delivery.read(root/'commit.json'),authority)
            # Recover the same synthetic Run with a changed fit input snapshot.
            resumed=Runtime(root,'structural-check',resume=True)
            with run_lock(root):
                for name,parents in graph.items():
                    inputs={'changed':True} if name=='fit_inputs' else {}
                    resumed.stage(name,sorted(parents),lambda inputs=inputs:inputs,fixture)
                    if name=='fit_inputs':
                        halfway=delivery.read(root/'commit.json')
                        self.assertIsNone(halfway['final'])
                        self.assertTrue({'fit_and_publish','dependency_scan','final_report'}.isdisjoint(
                            halfway['stages']))
                resumed.finish(list(graph),dict(scope='fixture'))
                latest=delivery.read(root/'commit.json')
                replay=delivery.read(root/latest['final']['path'])
                check_edges(graph,latest['stages'],replay['plan'])
                delivery.check_final(root,latest,set(graph),'full')
                self.assertEqual({n for n in graph if latest['stages'][n]!=rows[n]},
                                 {'fit_inputs','fit_and_publish','dependency_scan','final_report'})
                old=deepcopy(latest)
                old['final']=authority['final']
                with self.assertRaises(ValueError):
                    delivery.check_final(root,old,set(graph),'full')

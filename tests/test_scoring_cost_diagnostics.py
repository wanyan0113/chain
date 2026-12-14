"""Development observer preserves validation and does not own measured graphs."""
from contextlib import ExitStack
from copy import deepcopy
import unittest
import weakref

from tests.test_primary_standby import primary_source
from task_flow import team_evaluation as evaluation
from workflow_tools.diagnose_scoring_costs import ScoringObserver
from workflow_tools.formation_native import _export_execution_view
from task_flow.team_optimization import execution_view
from fdna.workflow_common import dumps


class DiagnosticsTests(unittest.TestCase):
    def test_audit_is_observed_separately(self):
        from task_flow.team_optimization import run_team_optimization
        from task_flow.team_optimization_verify import verify_team_optimization
        source,_=primary_source()
        check=lambda source:dict(status='passed')
        observer=ScoringObserver()
        with ExitStack() as stack:
            observer.install(stack)
            with observer.phase_as('score'):
                result=run_team_optimization(source,source_verifier=check)
            with observer.phase_as('audit'):
                self.assertEqual(verify_team_optimization(result,source_verifier=check)['status'],'passed')
        self.assertEqual([r['phase'] for r in observer.schemas],['score','audit'])
        self.assertTrue(all(r['actual_records']==len(result['registry']['records']) for r in observer.schemas))
        self.assertIn('audit/copy:task_flow.team_optimization_verify._verify:scene',observer.rows)

    def test_export_projection_and_public_isolation(self):
        for fixed,routes in ((False,False),(True,False),(False,True)):
            source,_=primary_source('renamed-',fixed=fixed,route_variants=routes)
            for chain in source['candidates'].values():
                raw={'metrics':{'cost':1,'time':2,'accuracy':.8}}
                scored={'score':.5,'normalized':{'cost':.5}}
                before=deepcopy((chain,raw,scored))
                public=execution_view(chain,raw,scored)
                self.assertEqual(dumps(_export_execution_view(chain,raw,scored)),dumps(public))
                self.assertEqual((chain,raw,scored),before)
                public['plan']['steps'].clear();public['normalized'].clear()
                self.assertEqual((chain,raw,scored),before)

    def test_registry_results_errors_and_counts(self):
        source,_=primary_source()
        registry=evaluation.scaffold(source)
        expected=evaluation.validate_registry(source,registry)
        observer=ScoringObserver()
        with ExitStack() as stack:
            observer.install(stack)
            self.assertEqual(evaluation.validate_registry(source,registry),expected)
            self.assertEqual(observer.schemas[0]['actual_records'],len(registry['records']))
            self.assertEqual(observer.schemas[0]['actual_members'],sum(len(r['member_metrics']) for r in registry['records']))
            bad=deepcopy(registry);bad['records'][0]['unexpected']=True
            with self.assertRaises(Exception) as observed:
                evaluation.validate_registry(source,bad)
        with self.assertRaises(type(observed.exception)) as ordinary:
            evaluation.validate_registry(source,bad)
        self.assertEqual(str(observed.exception),str(ordinary.exception))
        self.assertIsNone(observer.active_schema)

    def test_copy_observation_does_not_retain_objects(self):
        class Item:pass
        observer=ScoringObserver();item=Item();ref=weakref.ref(item)
        result=observer.wrap_copy(deepcopy,'toy')(item);result_ref=weakref.ref(result)
        del item,result
        self.assertIsNone(ref());self.assertIsNone(result_ref())

    def test_iterator_failure_restores_context(self):
        class Broken:
            def __init__(self,*args,**kwargs):pass
            def iter_errors(self,*args,**kwargs):
                yield 'first'
                raise RuntimeError('broken')
        observer=ScoringObserver();validator=observer.schema_factory(Broken)({})
        iterator=validator.iter_errors({})
        self.assertEqual(next(iterator),'first')
        with self.assertRaisesRegex(RuntimeError,'broken'):next(iterator)
        self.assertIsNone(observer.active_schema)


if __name__=='__main__':unittest.main()

"""Private arithmetic keys preserve validation order and independent replay."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from task_flow import team_evaluation as evaluation
from task_flow.team_optimization import run_team_optimization
from task_flow.team_optimization_verify import verify_team_optimization
from task_flow.contracts import ContractError
from tests.test_primary_standby import primary_source, CHECK


class ScoringIdentityContextTests(unittest.TestCase):
    def test_each_side_recomputes_and_tampered_production_keys_do_not_leak(self):
        source,_=primary_source(route_variants=True)
        prepared=[]
        original=evaluation._validate_registry
        def capture(*args,**kwargs):
            value=original(*args,**kwargs)
            prepared.append(value[2])
            return value
        with patch.object(evaluation,'_validate_registry',side_effect=capture):
            result=run_team_optimization(source,source_verifier=lambda _:deepcopy(CHECK))
        production=prepared[0]
        self.assertTrue(all(type(v) is tuple and all(type(k) is str for k in v) for v in production.values()))
        for cid in production:
            production[cid]=('corrupted-production-key',)
        with patch.object(evaluation,'plan_keys',wraps=evaluation.plan_keys) as keys:
            check=verify_team_optimization(result,source_verifier=lambda _:deepcopy(CHECK))
        self.assertEqual(check['status'],'passed')
        self.assertEqual(keys.call_count,len(source['candidates']))
        damaged=deepcopy(result)
        cid=next(iter(damaged['raw_metrics']))
        damaged['raw_metrics'][cid]['stages'][0]['plan_key']='corrupted-production-key'
        self.assertEqual(verify_team_optimization(damaged,source_verifier=lambda _:deepcopy(CHECK))['status'],'failed')

    def test_schema_failure_precedes_identity_traversal(self):
        source,_=primary_source()
        registry=evaluation.scaffold(source)
        registry['format_version']='invalid'
        source['candidates'][next(iter(source['candidates']))].pop('plan')
        for api in (evaluation.validate_registry,evaluation.raw_metrics):
            with self.subTest(api=api.__name__),patch.object(evaluation,'plan_keys',side_effect=AssertionError('too early')):
                with self.assertRaisesRegex(ContractError,'invalid explicit team metrics'):
                    api(source,registry)

    def test_private_preparation_stays_local_on_retry_mutation_and_reentry(self):
        source,_=primary_source()
        registry=evaluation.scaffold(source)
        expected=evaluation.raw_metrics(source,registry)
        changed=deepcopy(registry)
        changed['records'][0]['quality']['value']=.123456
        with self.assertRaises(ContractError):
            evaluation.raw_metrics(source,changed)
        self.assertEqual(evaluation.raw_metrics(source,registry),expected)
        original=evaluation.plan_keys
        entered=False
        def nested(chain):
            nonlocal entered
            if not entered:
                entered=True
                self.assertEqual(evaluation.raw_metrics(source,registry),expected)
            return original(chain)
        with patch.object(evaluation,'plan_keys',side_effect=nested):
            self.assertEqual(evaluation.raw_metrics(source,registry),expected)
        first=evaluation.raw_metrics(source,registry)
        first[0][next(iter(first[0]))]['stages'].clear()
        self.assertEqual(evaluation.raw_metrics(source,registry),expected)
        candidate=source['candidates'][next(iter(source['candidates']))]
        candidate['execution']['elapsed_s']+=1
        with self.assertRaises(ContractError):
            evaluation.raw_metrics(source,registry)

    def test_public_results_remain_pairs_and_empty_candidates_work(self):
        source,_=primary_source()
        source['candidates']={}
        registry=evaluation.scaffold(source)
        self.assertEqual(evaluation.validate_registry(source,registry),({},[]))
        self.assertEqual(evaluation.raw_metrics(source,registry),({},[]))


if __name__=='__main__':
    unittest.main()

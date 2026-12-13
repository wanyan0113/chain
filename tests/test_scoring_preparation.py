"""Call-local identity preparation preserves public APIs and isolation."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from tests.test_primary_standby import primary_source
from task_flow import team_evaluation as evaluation
from task_flow.primary_standby import fill_registry
from task_flow.contracts import ContractError


class ScoringPreparationTests(unittest.TestCase):
    def test_empty_batch_and_nonprimary_paths(self):
        for fixed in (False,True):
            source,_=primary_source(fixed=fixed)
            source['input_snapshot']['config'].pop('organization_mode')
            with patch.object(evaluation,'plan_keys',wraps=evaluation.plan_keys) as keys:
                result=evaluation.scaffold(source)
            self.assertEqual(keys.call_count,len(source['candidates']))
            self.assertTrue(result['records'])
            self.assertTrue(all(r['quality']['value'] is None for r in result['records']))
            source['candidates']={}
            self.assertEqual(evaluation.scaffold(source)['records'],[])

    def test_each_chain_prepared_once_and_public_fill_agrees(self):
        for prefix, fixed, routes in [('renamed-',False,False),('other-',True,False),('routes-',False,True)]:
            source,_=primary_source(prefix,fixed=fixed,route_variants=routes)
            original=deepcopy(source)
            with patch.object(evaluation,'plan_keys',wraps=evaluation.plan_keys) as keys:
                result=evaluation.scaffold(source)
            self.assertEqual(keys.call_count,len(source['candidates']))
            ordinary=deepcopy(result)
            fill_registry(source,ordinary)
            self.assertEqual(result,ordinary)
            self.assertEqual(source,original)
            records,missing=evaluation.validate_registry(source,result)
            self.assertFalse(missing)
            self.assertTrue(records)

    def test_new_calls_observe_mutation_and_results_are_isolated(self):
        source,_=primary_source()
        first=evaluation.scaffold(source);saved=deepcopy(first)
        again=evaluation.scaffold(source)
        again['records'][0]['member_metrics'].clear()
        self.assertEqual(first,saved)
        source['input_hash']='different-input'
        changed=evaluation.scaffold(source)
        self.assertNotEqual(first['binding'],changed['binding'])
        with self.assertRaises(ContractError):evaluation.validate_registry(source,first)

    def test_independent_validation_rebuilds_and_rejects_tampering(self):
        source,_=primary_source();result=evaluation.scaffold(source)
        result['records'][0]['quality']['value']=.123456789
        with patch.object(evaluation,'plan_keys',wraps=evaluation.plan_keys) as keys:
            with self.assertRaises(ContractError):evaluation.validate_registry(source,result)
        self.assertEqual(keys.call_count,len(source['candidates']))


if __name__=='__main__':unittest.main()

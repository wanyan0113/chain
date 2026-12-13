"""Batch indexes preserve resource and execution checks, never candidate caches."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from design.plans import (prepare_resource_indexes,physical_resources,communication_resources,
    message_inventory,reuse_identities,resource_conflicts)
from task_flow.team_execution import prepare_indexes,verify_execution,materialize
from tests.test_team_execution import timed_fixture,generated
from tests.test_capacity_execution import fixture_scene,message_chain


class ResourceIndexTests(unittest.TestCase):
    def test_empty_and_legacy_inputs_preserve_behavior(self):
        for scene in ({'artifacts':[],'links':[],'policies':{}},timed_fixture()[0]):
            prepared=prepare_resource_indexes(scene)
            self.assertEqual(physical_resources(scene),physical_resources(scene,prepared=prepared))
            self.assertEqual(resource_conflicts([],scene),resource_conflicts([],scene,prepared=prepared))
            ids=[a['id'] for a in scene['artifacts']]
            self.assertEqual(communication_resources(scene,ids),communication_resources(scene,ids,prepared=prepared))
            self.assertEqual(reuse_identities(scene,ids),reuse_identities(scene,ids,prepared=prepared))

    def test_same_uid_roles_relays_cross_task_and_capacity_edges(self):
        scene=fixture_scene();original=deepcopy(scene);prepared=prepare_resource_indexes(scene)
        ids=['R17','D17','C17']
        self.assertEqual(communication_resources(scene,ids),communication_resources(scene,ids,prepared=prepared))
        for n in ids:
            self.assertEqual(message_inventory(scene,n,['C17']),message_inventory(scene,n,['C17'],prepared=prepared))
        cases=[[],[message_chain(scene,'first','R17','D17',[],0,1)],
            [message_chain(scene,'first','D17','R17',[],0,1),message_chain(scene,'second','D17','R17',[],1,2)],
            [message_chain(scene,'first','D17','R17',[],0,1),message_chain(scene,'second','D17','R17',[],0,1)],
            [message_chain(scene,'first','D26','A173',['C17'],0,1),message_chain(scene,'second','D17','A199',['C17'],0,1)]]
        for chains in cases:
            self.assertEqual(resource_conflicts(chains,scene),resource_conflicts(chains,scene,prepared=prepared))
        self.assertFalse(resource_conflicts(cases[2],scene,prepared=prepared))
        self.assertTrue(resource_conflicts(cases[3],scene,prepared=prepared))
        self.assertEqual(scene,original)
        with self.assertRaises(TypeError):prepared.artifacts['new']={}

    def test_communication_result_mutation_does_not_pollute_next_candidate(self):
        scene=fixture_scene();prepared=prepare_resource_indexes(scene)
        ids=['R17','D17','C17'];expected=communication_resources(scene,ids)
        result=communication_resources(scene,ids,prepared=prepared);result.clear()
        self.assertEqual(communication_resources(scene,ids,prepared=prepared),expected)
        changed=deepcopy(scene)
        changed['artifacts'][0]['available']=False
        self.assertIsNot(prepare_resource_indexes(changed),prepared)

    def test_component_reuse_validation_not_skipped(self):
        scene=fixture_scene();scene['policies']['reuse_identity_scope']='component'
        for a in scene['artifacts']:a['attributes']['source_component_id']=a['id']
        prepared=prepare_resource_indexes(scene)
        self.assertEqual(reuse_identities(scene,['R17','D17']),reuse_identities(scene,['R17','D17'],prepared=prepared))
        scene['artifacts'][0]['attributes'].pop('source_component_id')
        errors=[]
        for kwargs in ({},{'prepared':prepare_resource_indexes(scene)}):
            try:reuse_identities(scene,['R17'],**kwargs)
            except ValueError as exc:errors.append(str(exc))
        self.assertEqual(len(errors),2);self.assertEqual(errors[0],errors[1])


class ExecutionIndexTests(unittest.TestCase):
    def test_materialization_and_per_candidate_verification_are_unchanged(self):
        fixture=timed_fixture();scene,config,task,template,_,_,_=fixture
        (chains,_),_=generated(fixture)
        prepared=prepare_indexes(scene,config);original=deepcopy(scene)
        for chain in chains:
            steps=chain['plan']['steps'];routes=chain['execution']['chosen_routes']
            relations=[s.get('incoming_relation') for s in template['steps']]+['directed']
            self.assertEqual(materialize(task,steps,routes,scene,config,relations),
                materialize(task,steps,routes,scene,config,relations,prepared=prepared))
            # Verification must not call production materialization, even prepared.
            with patch('task_flow.team_execution.materialize',side_effect=AssertionError('generator called')):
                self.assertEqual(verify_execution(chain,task,template,scene,config,'directed'),
                    verify_execution(chain,task,template,scene,config,'directed',prepared=prepared))
        self.assertEqual(scene,original)

    def test_invalid_candidates_keep_failure_reasons_with_prepared_indexes(self):
        fixture=timed_fixture();scene,config,task,template,_,_,_=fixture
        (chains,_),_=generated(fixture);prepared=prepare_indexes(scene,config)
        def order(c):c['plan']['steps'].reverse()
        def route(c):c['execution']['chosen_routes'][1]=[]
        def time(c):c['execution']['schedule'][0]['end_s']+=1
        def usage(c):c['plan']['resource_usage'].pop()
        def missing(c):del c['execution']['messages']
        for mutate in (order,route,time,usage,missing):
            damaged=deepcopy(chains[0]);mutate(damaged);errors=[]
            for kwargs in ({},{'prepared':prepared}):
                try:verify_execution(damaged,task,template,scene,config,'directed',**kwargs)
                except (ValueError,KeyError,IndexError) as exc:errors.append((type(exc),str(exc)))
            self.assertEqual(len(errors),2);self.assertEqual(errors[0],errors[1])
        self.assertEqual(verify_execution(chains[0],task,template,scene,config,'directed',prepared=prepared),chains[0]['plan']['resource_usage'])

    def test_changed_route_policy_requires_new_batch_not_global_cache(self):
        fixture=timed_fixture();scene,config,task,template,_,_,_=fixture
        (chains,_),_=generated(fixture)
        changed=deepcopy(scene);changed['links']=[]
        altered=deepcopy(config);altered['execution']['routing']['routes']=[]
        errors=[]
        for kwargs in ({},{'prepared':prepare_indexes(changed,altered)}):
            try:verify_execution(chains[0],task,template,changed,altered,'directed',**kwargs)
            except ValueError as exc:errors.append(str(exc))
        self.assertEqual(len(errors),2);self.assertEqual(errors[0],errors[1])


if __name__=='__main__':unittest.main()

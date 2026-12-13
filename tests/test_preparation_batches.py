"""Fixed capacity batches preserve ordinary APIs and candidate independence."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

from task_flow.capacity_execution import prepare_capacity_batch,attach,reference_attachment
from task_flow import capacity_canonical
from task_flow._frozen_json import freeze
from task_flow.team_execution import edge,prepare_routes,validate_config
from tests.test_capacity_execution import fixture_scene,message_chain
from tests.test_team_execution import timed_fixture,generated


class CapacityBatchTests(unittest.TestCase):
    def test_ordinary_and_separately_prepared_reference_paths_match(self):
        scene=fixture_scene();producer=prepare_capacity_batch(scene);reference=prepare_capacity_batch(scene)
        self.assertIsNot(producer,reference)
        for name,sender,receiver,via in [('mission-alpha','R17','D17',[]),('other-beta','D26','A173',['C17'])]:
            chain=message_chain(scene,name,sender,receiver,via,0,1);execution=chain['execution']
            expected=attach(name,[],execution,scene)
            self.assertEqual(producer.attach(name,[],execution),expected)
            self.assertEqual(reference.reference_attachment(name,[],execution),reference_attachment(name,[],execution,scene))
            self.assertEqual(reference.reference_attachment(name,[],execution),expected)

    def test_snapshot_detaches_policy_and_uid_mapping_and_outputs(self):
        scene=fixture_scene();original=deepcopy(scene);batch=prepare_capacity_batch(scene)
        chain=message_chain(original,'batch','R17','D17',[],0,1);execution=chain['execution']
        expected=batch.attach('batch',[],execution)
        scene['policies']['multi_role_capacity']['resources'][0]['limit']='4'
        scene['artifacts'][0]['attributes']['physical_id']='changed'
        scene['policies']['multi_role_capacity']['rules'][0]['roles'].clear()
        self.assertEqual(batch.attach('batch',[],execution),expected)
        damaged=deepcopy(expected);damaged['works'][0]['participants'].clear();damaged['resources'].clear()
        self.assertEqual(batch.attach('batch',[],execution),expected)
        with self.assertRaises(TypeError):batch.extra='mutation'
        self.assertFalse(hasattr(batch,'scene'))

    def test_config_byte_vectors_equal_original_json_roundtrip(self):
        scene=fixture_scene();batch=prepare_capacity_batch(scene);evidence=batch.evidence()
        model=json.loads(json.dumps(scene['policies']['multi_role_capacity'],ensure_ascii=False,sort_keys=True,separators=(',',':')))
        for kind,payload,byte_key,hash_key in [('capacity_config',dict(resources=model['resources']),'capacity_config_bytes','capacity_config_hash'),
            ('occupancy_policy',dict(name=model['occupancy_policy'],role_codes=model['role_codes'],rules=model['rules']),'policy_bytes','policy_hash')]:
            expected=capacity_canonical.canonical_bytes(dict(canonical_version=capacity_canonical.VERSION,payload_type=kind,payload=payload))
            self.assertEqual(evidence[byte_key],expected)
            self.assertEqual(evidence[hash_key],hashlib.sha256(expected).hexdigest())

    def test_new_policy_batch_and_version_change_do_not_inherit_old_bindings(self):
        scene=fixture_scene();first=prepare_capacity_batch(scene)
        scene['policies']['multi_role_capacity']['resources'][0]['limit']='4'
        second=prepare_capacity_batch(scene)
        self.assertNotEqual(first.evidence()['capacity_config_hash'],second.evidence()['capacity_config_hash'])
        old_policy_hash=second.evidence()['policy_hash']
        with patch.object(capacity_canonical,'VERSION','future-version'):
            with self.assertRaisesRegex(ValueError,'version changed'):first.evidence()
            new_version=prepare_capacity_batch(scene).evidence()
            self.assertNotEqual(new_version['policy_hash'],old_policy_hash)
            self.assertEqual(new_version['policy_hash'],hashlib.sha256(new_version['policy_bytes']).hexdigest())

    def test_candidate_specific_facts_and_conflicts_are_never_cached(self):
        scene=fixture_scene();batch=prepare_capacity_batch(scene)
        a=message_chain(scene,'a','D17','R17',[],0,1);b=message_chain(scene,'b','D17','R17',[],0,1)
        one=batch.attach('a',[],a['execution']);two=batch.attach('b',[],b['execution'])
        self.assertNotEqual(one['ledger_hash'],two['ledger_hash'])
        self.assertFalse(batch.conflicts([a]));self.assertTrue(batch.conflicts([a,b]))
        self.assertFalse(batch.conflicts([a]))

    def test_frozen_nested_inputs_reject_normal_mutators_but_copy_as_json(self):
        frozen=freeze({'a':[{'b':1}]})
        for mutate in (lambda:frozen.update(a=[]),lambda:frozen['a'].append(2),lambda:frozen['a'][0].update(b=2)):
            with self.assertRaises(TypeError):mutate()
        copied=deepcopy(frozen);copied['a'][0]['b']=2
        self.assertEqual(frozen,{'a':[{'b':1}]});self.assertEqual(type(copied),dict)

    def test_reference_batch_never_calls_production_fact_or_demand_builder(self):
        scene=fixture_scene();batch=prepare_capacity_batch(scene)
        execution=message_chain(scene,'independent','R17','D17',[],0,1)['execution']
        expected=reference_attachment('independent',[],execution,scene)
        with (patch('task_flow.capacity_execution.work_records',side_effect=AssertionError('production facts')),
              patch('task_flow.capacity_execution.derive_demands',side_effect=AssertionError('production demands'))):
            self.assertEqual(batch.reference_attachment('independent',[],execution),expected)

    def test_empty_work_ledger_and_new_rule_versions_keep_ordinary_semantics(self):
        scene=fixture_scene();execution=dict(schedule=[],chosen_routes=[],messages=[])
        for kind in ('original','policy_version','amount'):
            changed=deepcopy(scene)
            if kind=='policy_version':changed['policies']['multi_role_capacity']['resources'][0]['policy_version']='policy-v2'
            if kind=='amount':changed['policies']['multi_role_capacity']['rules'][0]['amount']='2'
            batch=prepare_capacity_batch(changed)
            self.assertEqual(batch.attach('empty',[],execution),attach('empty',[],execution,changed))
            self.assertEqual(batch.reference_attachment('empty',[],execution),reference_attachment('empty',[],execution,changed))


class RouteBatchTests(unittest.TestCase):
    def policy(self):
        return dict(routing=dict(closed_world=True,direct_latency_s=0,routes=[
            dict(**{'from':'alpha','to':'beta'},paths=[dict(via=['z','y'],source_refs=['z']),dict(via=['c'],source_refs=['c'])])]),source_refs=['default'])

    def link(self):
        return dict(communicates=True,controls=True,blocking_issue_ids=[],distance={'value':0},max_distance={'value':1},source_refs=['link'])

    def test_lookup_semantics_match_all_direction_empty_and_local_cases(self):
        policy=self.policy();link=self.link();cases=[]
        cases += [('alpha','beta','communication','directed',policy,{('alpha','beta'):link}),
                  ('beta','alpha','communication','undirected',policy,{('alpha','beta'):link})]
        for forward_paths in ([],[dict(via=[],latency_s=0,source_refs=['direct'])]):
            changed=deepcopy(policy);changed['routing']['routes'].insert(0,dict(**{'from':'beta','to':'alpha'},paths=forward_paths))
            cases.append(('beta','alpha','communication','undirected',changed,{}))
        for closed in (False,True):
            for declared_only in (False,True):
                changed=deepcopy(policy);changed['routing'].update(routes=[],closed_world=closed);changed['declared_routes_only']=declared_only
                cases.append(('alpha','beta','communication','directed',changed,{('alpha','beta'):link}))
                cases.append(('alpha','beta','communication','directed',changed,{}))
        for local in (None,[],[dict(artifact='alpha',latency_s=0,source_refs=['local'])]):
            changed=deepcopy(policy)
            if local is not None:changed['local_handoffs']=local
            cases.append(('alpha','alpha','communication','directed',changed,{}))
            cases.append(('alpha','alpha','control','directed',changed,{}))
        for a,b,relation,model,policy,links in cases:
            with self.subTest(a=a,b=b,relation=relation,model=model,policy=policy):
                original=edge(a,b,relation,links,model,policy)
                indexed=edge(a,b,relation,links,model,policy,prepared_routes=prepare_routes(policy))
                self.assertEqual(indexed,original)

    def test_duplicate_endpoint_keeps_last_wins_and_main_validation_rejects(self):
        fixture=timed_fixture('renamed-route-');config=deepcopy(fixture[1]);execution=config['execution']
        row=deepcopy(execution['routing']['routes'][0]);row['paths']=[dict(via=[fixture[-1]['backup']],source_refs=['last'])]
        execution['routing']['routes'].append(row)
        original=edge(row['from'],row['to'],'communication',{},'directed',execution)
        self.assertEqual(original,edge(row['from'],row['to'],'communication',{},'directed',execution,prepared_routes=prepare_routes(execution)))
        self.assertEqual(original[2]['routes'],row['paths'])
        with self.assertRaisesRegex(ValueError,'duplicate/self route declaration'):validate_config(config)

    def test_snapshots_and_returned_paths_are_isolated(self):
        policy=self.policy();batch=prepare_routes(policy)
        expected=batch.edge('beta','alpha','communication',{},'undirected')
        policy['routing']['routes'][0]['paths'].clear()
        changed=batch.edge('beta','alpha','communication',{},'undirected')
        changed[2]['routes'][0]['via'].clear();changed[2]['routes'][0]['source_refs'].append('damage')
        self.assertEqual(batch.edge('beta','alpha','communication',{},'undirected'),expected)
        self.assertNotEqual(prepare_routes(policy).edge('beta','alpha','communication',{},'undirected'),expected)
        with self.assertRaises(TypeError):batch.extra='mutation'

    def test_prepared_local_result_is_mutable_without_affecting_snapshot(self):
        for policy in (self.policy(),dict(self.policy(),local_handoffs=[dict(artifact='alpha',latency_s=0,source_refs=['local'])])):
            batch=prepare_routes(policy);expected=batch.edge('alpha','alpha','communication',{},'directed')
            result=batch.edge('alpha','alpha','communication',{},'directed')
            result[2]['routes'][0]['source_refs'].append('changed')
            self.assertEqual(batch.edge('alpha','alpha','communication',{},'directed'),expected)

    def test_varied_declaration_sizes_and_names_have_no_special_case(self):
        for count in (0,1,7,73):
            policy=self.policy();policy['routing']['routes']=[dict(**{'from':f'unit-{i}','to':f'other-{i}'},paths=[dict(via=[],latency_s=0,source_refs=['scale'])]) for i in range(count)]
            batch=prepare_routes(policy)
            for i in (0,max(0,count-1),count):
                self.assertEqual(batch.edge(f'unit-{i}',f'other-{i}','communication',{},'directed'),
                    edge(f'unit-{i}',f'other-{i}','communication',{},'directed',policy))

    def test_generation_routes_use_batch_across_handoffs_and_executions(self):
        import task_flow.team_execution as module
        fixture=timed_fixture('different-directory-case-');original=module._edge;calls=[]
        def check(*args,**kwargs):
            calls.append(kwargs.get('route_rows') is not None)
            return original(*args,**kwargs)
        with patch.object(module,'_edge',side_effect=check):(chains,_),_=generated(fixture)
        self.assertTrue(chains);self.assertTrue(calls);self.assertTrue(all(calls))


if __name__=='__main__':unittest.main()

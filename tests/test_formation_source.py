"""Small hand-checkable projection cases; no OWL mock or simulated SE."""
from copy import deepcopy
import tempfile
from pathlib import Path
import unittest
import json
import hashlib

from fdna.formation_source import (candidate_graph, extract_facts, parse, within,
                                   capacity_binding, run, file_hash, load_bundle)
from fdna.formation_source_verify import verify_projection


def fixture(via=(), same_uid=False, cap='urn:test:observe', other='urn:test:decide'):
    artifacts = [dict(id=a, role=r, attributes=dict(physical_id=u)) for a,r,u in [
        ('R1','insight','uid-1'), ('D2','coordination','uid-1' if same_uid else 'uid-2'),
        ('C3','relay','uid-3'), ('C4','relay','uid-4')]]
    steps = [dict(step_instance_id='s1',activity='observe',role='insight',members=['R1'],
                  required_capabilities=[cap], capability_assignments={cap:'R1'}),
             dict(step_instance_id='s2',activity='decide',role='coordination',members=['D2'],
                  required_capabilities=[other],capability_assignments={other:'D2'})]
    message = dict(stage_index=1,from_member='R1',to_member='D2',
                   route=dict(via=list(via),source_refs=['fixture-path']),start_s=1,end_s=2)
    chain = dict(task='task-1',plan=dict(steps=steps),execution=dict(messages=[message]))
    stages = [dict(step=dict(id=s['step_instance_id']),required_capabilities=s['required_capabilities'],
        contributions=[dict(artifact=s['members'][0],common_status='pass',blocking_issue_ids=[],
                            capabilities={s['required_capabilities'][0]:'pass'},
                            ontology_evidence=dict(source_refs=['fixture-ontology']))]) for s in steps]
    analysis = dict(stages=stages,ontology_inference=dict(relations=dict(capabilities={'R1':[cap],'D2':[other]})))
    return dict(scene=dict(artifacts=artifacts,policies=dict(multi_role_capacity=dict(
        role_codes={'R1':'R','D2':'D','C3':'C','C4':'C'}))), chains={'chain-1':chain},
        evidence={'chain-1':dict(analysis=analysis,native=deepcopy(chain),source=dict(archive='fixture',entry='native'))})


def project(bundle):
    facts = extract_facts(bundle,'scenario')
    return dict(scenario='scenario',facts=facts,candidate_graph=candidate_graph(facts,'scenario'))


class ProjectionTests(unittest.TestCase):
    def test_direct_oracle(self):
        b=fixture();r=project(b)
        self.assertEqual(r['facts']['communications'][0]['classification'],'direct')
        self.assertEqual((len(r['candidate_graph']['nodes']),len(r['candidate_graph']['edges'])),(2,1))
        self.assertEqual(verify_projection(b,r)['status'],'passed')

    def test_relay_oracle(self):
        b=fixture(['C3']);r=project(b)
        self.assertEqual(r['facts']['communications'][0]['path'],['R1','C3','D2'])
        self.assertEqual(r['candidate_graph']['edges'][0]['references'][0]['classification'],'relayed')
        self.assertEqual(len(r['candidate_graph']['nodes']),2)  # no invented C SE node
        self.assertEqual(verify_projection(b,r)['status'],'passed')

    def test_multihop_path_order(self):
        b=fixture(['C4','C3']);r=project(b)
        self.assertEqual(r['facts']['communications'][0]['physical_path'],['uid-1','uid-4','uid-3','uid-2'])
        self.assertEqual(verify_projection(b,r)['status'],'passed')

    def test_internal_handoff(self):
        b=fixture(same_uid=True);r=project(b)
        self.assertEqual(r['facts']['communications'][0]['classification'],'internal_handoff')
        self.assertEqual(len(r['candidate_graph']['nodes']),2)  # two different capabilities
        self.assertFalse(r['candidate_graph']['has_directed_cycle'])

    def test_idle_c_does_not_create_relay(self):
        self.assertEqual(project(fixture())['facts']['communications'][0]['classification'],'direct')

    def test_zero_time_is_not_handoff(self):
        b=fixture();b['chains']['chain-1']['execution']['messages'][0]['end_s']=1
        self.assertEqual(project(b)['facts']['communications'][0]['classification'],'direct')

    def test_missing_via_not_direct(self):
        b=fixture();del b['chains']['chain-1']['execution']['messages'][0]['route']['via']
        r=project(b)
        self.assertEqual(r['facts']['communications'][0]['classification'],'unknown_or_conflicting')
        self.assertTrue(r['facts']['issues']);self.assertFalse(r['candidate_graph']['edges'])

    def test_missing_path_sources_blocks_edge(self):
        b=fixture(['C3']);b['chains']['chain-1']['execution']['messages'][0]['route']['source_refs']=[]
        self.assertFalse(project(b)['candidate_graph']['edges'])

    def test_repeated_path_alias(self):
        self.assertTrue(project(fixture(['C3','C3']))['facts']['issues'])

    def test_relay_role_mismatch(self):
        b=fixture(['C3']);b['scene']['policies']['multi_role_capacity']['role_codes']['C3']='D'
        self.assertTrue(project(b)['facts']['issues'])

    def test_missing_physical_identity_not_filled(self):
        b=fixture();del b['scene']['artifacts'][0]['attributes']['physical_id']
        r=project(b)
        self.assertEqual(len(r['candidate_graph']['nodes']),1)
        self.assertTrue(r['facts']['issues'])

    def test_failed_capability_not_filled(self):
        b=fixture();b['evidence']['chain-1']['analysis']['stages'][0]['contributions'][0]['capabilities']['urn:test:observe']='fail'
        r=project(b)
        self.assertEqual(len(r['facts']['stages']),2)
        self.assertEqual(len(r['candidate_graph']['nodes']),1)
        self.assertFalse(r['candidate_graph']['edges'])
        self.assertEqual(verify_projection(b,r)['status'],'failed')

    def test_noncanonical_uri_not_guessed(self):
        self.assertTrue(project(fixture(cap='Observe'))['facts']['issues'])

    def test_missing_capability_requirements(self):
        b=fixture();b['chains']['chain-1']['plan']['steps'][0]['required_capabilities']=[]
        self.assertTrue(project(b)['facts']['issues'])

    def test_endpoint_conflict(self):
        b=fixture();b['chains']['chain-1']['execution']['messages'][0]['from_member']='C3'
        self.assertTrue(project(b)['candidate_graph']['issues'])

    def test_self_loop_reported_not_removed(self):
        b=fixture(same_uid=True,cap='urn:test:shared',other='urn:test:shared');r=project(b)
        self.assertEqual(len(r['candidate_graph']['nodes']),1)
        self.assertEqual(len(r['candidate_graph']['edges']),1)
        self.assertTrue(r['candidate_graph']['self_loops'])
        self.assertTrue(r['candidate_graph']['has_directed_cycle'])
        self.assertEqual(verify_projection(b,r)['status'],'passed')  # faithfully reported, not approved

    def test_cycle_retained(self):
        b=fixture(cap='urn:test:shared',other='urn:test:shared')
        second=deepcopy(b['chains']['chain-1']);second['task']='task-2'
        b['scene']['artifacts'].extend([dict(id='R5',role='insight',attributes=dict(physical_id='uid-2')),
                                      dict(id='D6',role='coordination',attributes=dict(physical_id='uid-1'))])
        b['scene']['policies']['multi_role_capacity']['role_codes'].update(R5='R',D6='D')
        for step,alias in zip(second['plan']['steps'],['R5','D6']):
            step['members']=[alias];step['capability_assignments']={'urn:test:shared':alias}
        second['execution']['messages'][0].update(from_member='R5',to_member='D6')
        analysis=deepcopy(b['evidence']['chain-1']['analysis'])
        for stage,alias in zip(analysis['stages'],['R5','D6']):stage['contributions'][0]['artifact']=alias
        analysis['ontology_inference']['relations']['capabilities']={'R5':['urn:test:shared'],'D6':['urn:test:shared']}
        b['chains']['chain-2']=second
        b['evidence']['chain-2']=dict(native=deepcopy(second),analysis=analysis,source=dict(archive='fixture2',entry='native'))
        r=project(b)
        self.assertEqual(len(r['candidate_graph']['nodes']),2)
        self.assertEqual(len(r['candidate_graph']['edges']),2)
        self.assertTrue(r['candidate_graph']['has_directed_cycle'])
        self.assertEqual(verify_projection(b,r)['status'],'passed')

    def test_reference_detects_deleted_node(self):
        b=fixture();r=project(b);r['candidate_graph']['nodes'].pop()
        self.assertEqual(verify_projection(b,r)['status'],'failed')

    def test_reference_detects_deleted_message(self):
        b=fixture();r=project(b);r['facts']['communications']=[]
        self.assertEqual(verify_projection(b,r)['status'],'failed')

    def test_reference_detects_false_direct(self):
        b=fixture(['C3']);r=project(b);r['facts']['communications'][0]['classification']='direct'
        self.assertEqual(verify_projection(b,r)['status'],'failed')

    def test_reference_detects_source_forgery(self):
        b=fixture();r=project(b)
        r['candidate_graph']['edges'][0]['references'][0]['source']={'archive':'other'}
        self.assertEqual(verify_projection(b,r)['status'],'failed')

    def test_reference_detects_ontology_evidence_change(self):
        b=fixture();r=project(b)
        r['facts']['stages'][0]['capabilities'][0]['ontology_evidence']={}
        self.assertEqual(verify_projection(b,r)['status'],'failed')

    def test_reference_detects_false_approval(self):
        b=fixture();r=project(b);r['candidate_graph']['edges'][0]['review_status']='approved_assumption'
        self.assertEqual(verify_projection(b,r)['status'],'failed')

    def test_reference_ignores_reference_list_order(self):
        b=fixture();r=project(b);r['candidate_graph']['nodes'].reverse()
        self.assertEqual(verify_projection(b,r)['status'],'passed')

    def test_node_collision_is_reported(self):
        facts=extract_facts(fixture(),'scenario')
        facts['stages'][1]['capabilities'][0]['node_id']=facts['stages'][0]['capabilities'][0]['node_id']
        graph=candidate_graph(facts,'scenario')
        self.assertTrue(any(i['code']=='NODE_ID_COLLISION' for i in graph['issues']))

    def test_mixed_network_classifies_per_message(self):
        b=fixture(['C3']);second=deepcopy(b['chains']['chain-1'])
        second['task']='task-2';second['execution']['messages'][0]['route']['via']=[]
        b['chains']['chain-2']=second
        evidence=deepcopy(b['evidence']['chain-1']);evidence['native']=deepcopy(second)
        b['evidence']['chain-2']=evidence
        r=project(b)
        self.assertEqual({m['classification'] for m in r['facts']['communications']},{'direct','relayed'})
        self.assertEqual(len(r['candidate_graph']['nodes']),2)
        self.assertEqual(len(r['candidate_graph']['edges']),1)
        self.assertEqual(len(r['candidate_graph']['edges'][0]['references']),2)
        self.assertEqual(verify_projection(b,r)['status'],'passed')

    def _capacity_fixture(self):
        from tests.test_capacity_execution import fixture_scene, message_chain
        from task_flow.capacity_reference import reconstruct, reference_evaluate
        scene=fixture_scene();chain=message_chain(scene,'task','D17','A199',['C17'],0,1)
        works=chain['execution']['capacity_ledger']['works']
        config=scene['policies']['multi_role_capacity']
        demands=reconstruct(config['resources'],works,config['rules'])
        return dict(scene=scene,chains={'c':chain},historical_audit=reference_evaluate(config['resources'],works,demands),
                    input_checks=[],verifier_checks=[])

    def test_capacity_binding_current_object_matches(self):
        binding=capacity_binding(self._capacity_fixture())
        self.assertEqual(binding['current_object_match'],'matched')
        self.assertEqual(binding['independent_recheck'],'passed')
        self.assertEqual(binding['works'],1)

    def test_capacity_configuration_change_not_same_policy_pass(self):
        b=self._capacity_fixture()
        b['scene']['policies']['multi_role_capacity']['resources'][0]['limit']=4
        with self.assertRaises(ValueError):capacity_binding(b)

    def test_capacity_work_ledger_change_rejected(self):
        b=self._capacity_fixture()
        b['chains']['c']['execution']['capacity_ledger']['works'][0]['participants'].pop()
        with self.assertRaises(ValueError):capacity_binding(b)

    def test_capacity_historical_result_change_rejected(self):
        b=self._capacity_fixture();b['historical_audit']['feasible']=False
        with self.assertRaises(ValueError):capacity_binding(b)

    def test_capacity_selected_set_change_rejected(self):
        b=self._capacity_fixture();b['chains']={}
        with self.assertRaises(ValueError):capacity_binding(b)

    def test_duplicate_json_key_rejected(self):
        with self.assertRaises(ValueError):parse('{"a":1,"a":2}')

    def test_nonfinite_json_rejected(self):
        with self.assertRaises(ValueError):parse('{"a":NaN}')

    def test_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):within(Path(tmp),'../escape')

    def test_missing_source_returns_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=run(tmp,tmp)
            self.assertEqual(r['status'],'blocked')
            self.assertTrue(r['issues'])

    def _early_source(self, root):
        """Tiny source for early binding rejection only; not an OWL acceptance case."""
        source=root/'source';source.mkdir()
        document={
            'joint/selected_network.json':dict(format_version='formation-multicap-selected-network-1.0',network=dict(chains=['c'])),
            'joint/selected_chains.json':dict(format_version='formation-multicap-selected-chains-1.0',chains={'c':{}}),
            'joint/resource_scene.json':{},'joint/capacity_audit.json':{},
            'index.json':dict(targets=[dict(target='T1',selected_joint_candidate_id='c')]),
            'integrity_report.json':{},'input_hashes.json':{'bound.json':hashlib.sha256(b'{}').hexdigest()},
            'program_hashes.json':{}}
        (root/'bound.json').write_bytes(b'{}')
        # Use actual verifier bytes; no mock reasoner or mocked source verifier.
        real=Path(__file__).resolve().parents[1]
        for name in ['capacity_canonical','capacity_execution','capacity_execution_reference','capacity_ledger',
                     'capacity_reference','team_execution','team_verify','team_optimization_verify']:
            relative='task_flow/'+name+'.py';p=root/relative;p.parent.mkdir(exist_ok=True)
            p.write_bytes((real/relative).read_bytes())
            document['program_hashes.json'][relative]=file_hash(p)
        manifest={}
        for name,data in document.items():
            p=source/name;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(json.dumps(data),encoding='utf-8')
            manifest[name]={'sha256':file_hash(p)}
        (source/'publication_manifest.json').write_text(json.dumps({'files':manifest}),encoding='utf-8')
        return source

    def test_source_manifest_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self._early_source(root)
            (source/'joint/selected_network.json').write_text('{}',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'publication hash mismatch'):load_bundle(source,root)

    def test_current_input_hash_change_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self._early_source(root)
            (root/'bound.json').write_bytes(b'{"changed":true}')
            with self.assertRaisesRegex(ValueError,'current input hashes differ'):load_bundle(source,root)

    def test_current_verifier_change_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self._early_source(root)
            (root/'task_flow/capacity_reference.py').write_text('# changed',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'verifier version changed'):load_bundle(source,root)

    def test_selected_set_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=self._early_source(root)
            p=source/'joint/selected_chains.json'
            p.write_text(json.dumps(dict(format_version='formation-multicap-selected-chains-1.0',chains={})),encoding='utf-8')
            m=source/'publication_manifest.json';manifest=json.loads(m.read_text('utf-8'))
            manifest['files']['joint/selected_chains.json']['sha256']=file_hash(p)
            m.write_text(json.dumps(manifest),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'selected chain set mismatch'):load_bundle(source,root)


if __name__ == '__main__':
    unittest.main()

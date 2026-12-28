"""Stage-4 step-1: real OWL capability evidence, not role-seeded capability guesses."""
from copy import deepcopy
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError

from design.plans import resource_conflicts
from design.owl_scene import scene_uri
from design.vocabulary import KW,ARTIFACT_TYPES
from excel_entry.weekly_app import WeeklyHandler
from fdna.structure import digest
from task_flow.physical_candidates import infer,verify,validate_input,physical_scene

ROOT=Path(__file__).resolve().parents[1]
def example():return json.loads((ROOT/'data/physical_candidates/step1/input.json').read_text(encoding='utf8'))


class PhysicalCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=example();cls.result=infer(cls.raw)

    def test_actual_requirements_equipment_evidence_and_multi_role_identity(self):
        r=self.result
        self.assertEqual(r['owl_reasoning']['status'],'passed');self.assertEqual(r['owl_reasoning']['engine'],'HermiT')
        self.assertEqual(len(r['role_entries']),3);self.assertEqual(len(r['assignments']),6)
        shared=[e for e in r['role_entries'] if e['physical_id']=='equipment-multi']
        self.assertEqual({e['role'] for e in shared},{'insight','coordination'})
        self.assertEqual(len({e['id'] for e in shared}),2)
        self.assertTrue(all(e['attributes']['physical_id']=='equipment-multi' for e in shared))
        self.assertTrue(all({t['task'] for t in e['task_references']}=={'task-A','task-B'} for e in shared))
        self.assertTrue(all(sum(map(len,req['required_capabilities'].values()))==3 for req in r['requirements'].values()))
        subject=str(scene_uri('artifact','equipment-multi'))
        self.assertIn([subject,str(KW.hasCapability),str(KW.AirInsightCapability)],list(map(list,r['owl_reasoning']['facts'])))
        self.assertEqual(verify(r)['status'],'passed')
        self.assertEqual(self.raw,example())

    def test_physical_subjects_not_role_probes_and_unknown_not_negative(self):
        scene=physical_scene(self.raw)
        for physical in scene['artifacts']:
            self.assertNotIn('role',physical)
            self.assertEqual(physical['ontology_types'],[str(KW.Artifact)])
        unknown=[r for r in self.result['capability_coverage'] if r['physical_id']=='equipment-unknown']
        self.assertEqual(len(unknown),6);self.assertTrue(all(r['status']=='unproven' for r in unknown))
        self.assertFalse(any(r['physical_id']=='equipment-unknown' for r in self.result['role_entries']))
        self.assertFalse(self.result['planner_ready'])

    def test_shared_capacity_conflict_and_sequential_reuse(self):
        group=next(g for g in self.result['physical_resource_proposals'] if g['physical_id']=='equipment-multi')
        entries=self.result['role_entries'];self.assertEqual(len(group['artifacts']),2);self.assertEqual(group['capacity'],1)
        doc=dict(artifacts=entries,resource_groups=[dict(id=group['id'],artifacts=group['artifacts'],capacity=group['capacity'])])
        a,b=group['artifacts']
        def chain(node,start,end):return dict(plan=dict(resource_usage=[dict(artifact=node,start_s=start,end_s=end,capacity=1,inventory=0)]))
        self.assertTrue(any(e['code']=='GROUP_CAPACITY' for e in resource_conflicts([chain(a,0,2),chain(b,1,3)],doc)))
        self.assertEqual(resource_conflicts([chain(a,0,2),chain(b,2,4)],doc),[])

    def test_names_cannot_create_capabilities_unavailable_blocks_candidates(self):
        raw=example();raw['equipment'][0]['available']=False
        raw['equipment'][2]['id']='super-observer-decision-actuator'
        r=infer(raw)
        self.assertEqual(len(r['role_entries']),1)
        self.assertTrue(all(e['physical_id']=='equipment-act' for e in r['role_entries']))
        blocked=[e for e in r['capability_coverage'] if e['physical_id']=='equipment-multi']
        self.assertTrue(all(e['status']=='blocked' and 'equipment_unavailable' in e['blocking_reasons'] for e in blocked))

    def test_schema_identity_conflicts_and_no_legacy_shape_mutation(self):
        for kind in ('duplicate','role','alias','reserved','blank'):
            raw=example()
            if kind=='duplicate':raw['equipment'].append(deepcopy(raw['equipment'][0]))
            elif kind=='role':raw['equipment'][0]['role']='insight'
            elif kind=='alias':raw['equipment'][0]['attributes']['physical_id']='different-equipment'
            elif kind=='reserved':raw['equipment'][0]['attributes']['role']='insight'
            else:raw['equipment'][0]['id']=' '
            with self.subTest(kind=kind),self.assertRaises(ValueError):validate_input(raw)
        old=json.loads((ROOT/'formation_generator/selected_small_case/declared_work_inputs/scene.json').read_text(encoding='utf8'))
        with self.assertRaises(ValueError):validate_input(old)

    def test_parallel_replay_is_bound_to_input_knowledge_and_facts(self):
        from concurrent.futures import Future
        from task_flow.physical_candidates import _independent_reasoning, _verify
        proof = _independent_reasoning(self.raw)

        def result_for(*values):
            future = Future()
            future.set_result(values)
            return future

        self.assertEqual(_verify(self.result, replay=result_for(*proof))['status'], 'passed')
        for index in range(4):
            bad = list(proof)
            bad[index] = None
            with self.subTest(changed=index), self.assertRaises(ValueError):
                _verify(self.result, replay=result_for(*bad))
        tampered = deepcopy(self.result)
        tampered['role_entries'][0]['physical_id'] = 'equipment-unknown'
        tampered['result_sha256'] = digest({k:v for k,v in tampered.items() if k != 'result_sha256'})
        with self.assertRaises(ValueError):
            _verify(tampered, replay=result_for(*proof))

    def test_failed_worker_never_becomes_a_success(self):
        from concurrent.futures import Future
        from task_flow.intake_replay import _CapabilityReplay
        worker = Future()
        worker.set_exception(RuntimeError('worker failed'))
        with patch('concurrent.futures.ProcessPoolExecutor.submit', return_value=worker):
            from concurrent.futures import ProcessPoolExecutor
            with _CapabilityReplay() as replay, ProcessPoolExecutor(max_workers=1) as executor:
                replay.start_reasoning(executor, self.raw)
                with self.assertRaisesRegex(ValueError, 'once'):
                    replay.start_reasoning(executor, self.raw)
                with self.assertRaisesRegex(RuntimeError, 'worker failed'):
                    replay.check(self.result)
                self.assertIsNone(replay._signature)
                self.assertIsNone(replay._pending)

    def test_no_reasoner_fallback_and_rehashed_tamper_rejected(self):
        with patch('task_flow.physical_candidates.reason_scene',side_effect=ValueError('reasoner unavailable')):
            with self.assertRaisesRegex(ValueError,'unavailable'):infer(example())
        wrong=deepcopy(self.result);wrong['role_entries'][0]['physical_id']='equipment-unknown'
        wrong['result_sha256']=digest({k:v for k,v in wrong.items() if k!='result_sha256'})
        with self.assertRaises(ValueError):verify(wrong)
        wrong=deepcopy(self.result);wrong['physical_resource_proposals'][0]['capacity']=2
        wrong['result_sha256']=digest({k:v for k,v in wrong.items() if k!='result_sha256'})
        with self.assertRaises(ValueError):verify(wrong)

    def test_unknown_task_requirement_not_a_complete_plan(self):
        raw=example();raw['tasks'][0]['attributes'].pop('target_type')
        r=infer(raw)
        self.assertIn(dict(code='NO_PROVEN_TASK_REQUIREMENTS',task='task-A'),r['diagnostics'])
        self.assertFalse(any(e['task']=='task-A' for e in r['assignments']));self.assertFalse(r['planner_ready'])


class PhysicalCandidateHTTPTests(unittest.TestCase):
    def test_local_preview_errors_download_data_and_origin_boundary(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),WeeklyHandler)
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        root=f'http://127.0.0.1:{server.server_port}'
        try:
            for path in ('/physical-input','/physical-input/app.js','/physical-input/example.json'):
                with urlopen(root+path) as response:self.assertEqual(response.status,200)
            body=json.dumps(example()).encode()
            with urlopen(Request(root+'/physical-input/api/preview',data=body,headers={'Content-Type':'application/json','Origin':root}),timeout=60) as response:
                result=json.load(response)
            self.assertEqual(result['verification']['status'],'passed');self.assertFalse(result['result']['planner_ready'])
            for body,origin,status in ((b'{bad',root,400),(body,'https://other.example',403),(b'{"format_version":"x","format_version":"y"}',root,400)):
                with self.subTest(status=status),self.assertRaises(HTTPError) as error:
                    urlopen(Request(root+'/physical-input/api/preview',data=body,headers={'Origin':origin}),timeout=10)
                self.assertEqual(error.exception.code,status)
                error.exception.close()
        finally:server.shutdown();server.server_close();thread.join(timeout=5)


if __name__=='__main__':unittest.main()

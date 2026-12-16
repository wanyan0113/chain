"""Qualified functional facts stay separate in a role-free flat input."""
from copy import deepcopy
from pathlib import Path
from http.server import HTTPServer
from threading import Thread
from unittest.mock import patch
from urllib.request import Request, urlopen
import json
import unittest

from design.plans import resource_conflicts
from design.owl_scene import scene_uri
from design.vocabulary import KW
from fdna.structure import digest
from task_flow.flat_native_input import validate, compile_input, run, verify
from task_flow.physical_candidates import infer
from task_flow.planning_input import validate_request, public_view
from workflow_tools.compare_flat_property_case import prepare_case
from workflow_tools.property_case_common import load_source, read, replace_ids

ROOT = Path(__file__).resolve().parents[1]


def capabilities(report, pid):
    return {o for s, p, o in report['owl_reasoning']['facts'] if s == str(scene_uri('artifact', pid)) and p == str(KW.hasCapability)}


class FlatNativeInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = load_source(ROOT / 'formation_generator/selected_small_case/declared_work_inputs')
        cls.data, cls.answers, _ = prepare_case(cls.source, read(ROOT / 'data/physical_candidates/fifteen_scope/policy.json'),
            max_network_nodes=1000000, max_reference_combinations=100000)
        cls.evidence = infer(validate(cls.data))
        cls.compiled, cls.bindings = compile_input(cls.data, cls.evidence)

    def test_flat_records_have_no_input_members_modules_or_roles(self):
        self.assertEqual(len(self.data['physical_input']['equipment']), 15)
        self.assertEqual(len(self.bindings), 19)
        for row in self.data['physical_input']['equipment']:
            self.assertNotIn('components', row)
            self.assertNotIn('role', row)
            self.assertNotIn('ontology_types', row)
        self.assertNotIn('artifacts', self.data['scene'])
        self.assertEqual(self.compiled['config']['organization_mode'], 'primary_standby')
        self.assertEqual(self.compiled['scene']['tasks'], self.source['scene']['tasks'])

    def test_original_false_air_observation_is_not_inferred_from_air_action(self):
        own = capabilities(self.evidence, 'physical-367')
        self.assertEqual(own, {'urn:declared-work:demo-v1:SurfaceObserve', 'urn:declared-work:demo-v1:AirAct', 'urn:declared-work:demo-v1:SurfaceAct'})
        equipment = next(e for e in self.data['physical_input']['equipment'] if e['id'] == 'physical-367')
        self.assertFalse(equipment['attributes']['sensor_supports_air'])
        self.assertTrue(equipment['attributes']['effector_supports_air'])

    def test_action_attribute_change_does_not_change_sensor_capabilities(self):
        data = deepcopy(self.data)
        unit = next(e for e in data['physical_input']['equipment'] if e['id'] == 'physical-367')
        unit['attributes']['effector_supports_air'] = False
        changed = capabilities(infer(validate(data)), 'physical-367')
        self.assertEqual(changed, {'urn:declared-work:demo-v1:SurfaceObserve', 'urn:declared-work:demo-v1:SurfaceAct'})

    def test_business_attributes_and_metrics_match_withheld_reference(self):
        old = {r['id']: r for r in self.source['scene']['artifacts']}
        for row in self.compiled['scene']['artifacts']:
            original = old[self.answers[row['id']]['original_id']]
            for normal in self.data['attribute_projections'][row['role']]['fields']:
                self.assertEqual(row['attributes'][normal], original['attributes'][normal])
            self.assertEqual(row['attributes']['physical_id'], original['attributes']['physical_id'])
            self.assertEqual(row['available'], original['available'])
        originals = {(r['artifact'], r['activity']): r for r in self.source['config']['execution']['member_metrics']}
        for metric in self.compiled['config']['execution']['member_metrics']:
            reference = originals[self.answers[metric['artifact']]['original_id'], metric['activity']]
            self.assertEqual({k: v for k, v in metric.items() if k != 'artifact'}, {k: v for k, v in reference.items() if k != 'artifact'})

    def test_missing_enablement_reserved_projection_and_unknown_links_rejected(self):
        for kind in ('enable', 'identity', 'role', 'link'):
            data = deepcopy(self.data)
            if kind == 'enable': data['physical_input']['equipment'][0]['attributes']['sensor_enabled'] = None
            if kind == 'identity': data['attribute_projections']['insight']['fields']['physical_id'] = 'sensor_range'
            if kind == 'role': data['physical_input']['equipment'][0]['ontology_types'] = ['http://example.org/arcaneweb#InsightArtifact']
            if kind == 'link': data['scene']['links'][0]['from'] = 'unknown'
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                if kind == 'enable':
                    evidence = infer(validate(data)); compile_input(data, evidence)
                else: validate(data)

    def test_function_views_share_physical_capacity(self):
        scene = self.compiled['scene']
        members = [a['id'] for a in scene['artifacts'] if a['attributes']['physical_id'] == 'physical-33']
        self.assertEqual(len(members), 2)
        chains = [dict(plan=dict(resource_usage=[dict(artifact=m, start_s=0, end_s=2, capacity=1, inventory=0)])) for m in members]
        self.assertTrue(any(r['code'] == 'PHYSICAL_CAPACITY' for r in resource_conflicts(chains, scene)))

    def test_preview_and_rehashed_projection_tamper(self):
        result = run(self.data, 'preview')
        self.assertEqual(verify(result)['status'], 'passed')
        validate_request(dict(format_version='planning-input-1.0', input_mode='equipment_only', operation='preview', data=self.data))
        view = public_view(dict(input_mode='equipment_only', operation='preview', automatic_member_generation=True,
            engine_report=result, verification=dict(status='passed'), input_sha256=digest(self.data), result_sha256=result['result_sha256']))
        self.assertEqual(len(view['members']), 19)
        result['compiled_input']['scene']['artifacts'][0]['attributes']['target_types'] = []
        result['result_sha256'] = digest({k: v for k, v in result.items() if k != 'result_sha256'})
        with self.assertRaisesRegex(ValueError, '属性投影或物理归属不一致'): verify(result)

    def test_renamed_equipment_and_batch_input_isolation(self):
        original = digest(self.data)
        names = {e['id']: 'platform-' + str(i) for i, e in enumerate(self.data['physical_input']['equipment'])}
        data = replace_ids(self.data, names)
        compiled, bindings = compile_input(data, infer(validate(data)))
        self.assertEqual(sorted((b['physical_id'], b['role']) for b in bindings.values()),
            sorted((names[b['physical_id']], b['role']) for b in self.bindings.values()))
        compiled['scene']['artifacts'][0]['attributes']['target_types'].append('changed')
        self.assertEqual(digest(self.data), original)

    def test_independent_business_check_does_not_use_compiler_or_accept_wrong_values(self):
        from task_flow.equipment_activity_metrics_verify import verify_flat_business_data
        with patch('task_flow.flat_native_input.compile_input',side_effect=AssertionError('compiler called')):
            self.assertEqual(verify_flat_business_data(self.data,self.evidence,self.compiled,self.bindings)['status'],'passed')
        for kind in ('attribute','metric','identity'):
            compiled=deepcopy(self.compiled)
            if kind=='attribute':compiled['scene']['artifacts'][0]['attributes']['target_types']=[]
            if kind=='metric':compiled['config']['execution']['member_metrics'][0]['duration_s']+=1
            if kind=='identity':compiled['scene']['artifacts'][0]['attributes']['physical_id']='wrong-platform'
            with self.subTest(kind=kind),self.assertRaises(ValueError):verify_flat_business_data(self.data,self.evidence,compiled,self.bindings)

    def test_shared_compiler_error_cannot_pass_independent_business_check(self):
        from task_flow.flat_native_input import presentation
        wrong=deepcopy(self.compiled)
        wrong['config']['execution']['member_metrics'][0]['duration_s']+=1
        rows,trace=presentation(wrong,self.bindings)
        report=dict(format_version='flat-native-report-1.0',input_snapshot=deepcopy(self.data),operation='preview',
            candidate_report=self.evidence,compiled_input=wrong,role_entries=rows,identity_trace=trace,
            quality_diagnostics=[],team_report=None,optimization_report=None,status='draft')
        report['result_sha256']=digest(report)
        with patch('task_flow.flat_native_input.compile_input',return_value=(wrong,self.bindings)):
            with self.assertRaisesRegex(ValueError,'independent activity metric allocation'):verify(report)

    def test_retired_component_mode_cannot_dispatch(self):
        payload = dict(format_version='planning-input-1.0', input_mode='equipment_components', operation='preview', data=self.data)
        with self.assertRaisesRegex(ValueError, '未知输入方式'): validate_request(payload)
        from excel_entry.physical_candidates_lab import get
        self.assertEqual(get('/physical-input/entry-example/equipment_components/preview.json')[0], 404)
        self.assertNotIn('equipment_components', (ROOT / 'excel_entry/planning_input.html').read_text(encoding='utf8'))

    def test_http_flat_preview_after_component_removal(self):
        from excel_entry.weekly_app import WeeklyHandler
        server = HTTPServer(('127.0.0.1', 0), WeeklyHandler)
        thread = Thread(target=server.serve_forever, daemon=True); thread.start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        payload = dict(format_version='planning-input-1.0', input_mode='equipment_only', operation='preview', data=self.data)
        try:
            with patch('fdna.workflow_common.write_bundle'):
                with urlopen(Request(base + '/physical-input/api/entry', data=json.dumps(payload).encode(),
                    headers={'Content-Type': 'application/json', 'Origin': base}), timeout=120) as response:
                    result = json.load(response)
            self.assertEqual(result['verification']['status'], 'passed')
            self.assertEqual(len(result['result']['members']), 19)
            self.assertTrue(result['result']['automatic_member_generation'])
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=5)


if __name__ == '__main__': unittest.main()

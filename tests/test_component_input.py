"""Component identity, attribute scope, real inference and resource isolation."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from http.server import HTTPServer
from threading import Thread
from urllib.request import Request, urlopen
import unittest
from unittest.mock import patch

from fdna.structure import digest
from task_flow.component_input import example, expand, compile_components, run, verify
from task_flow.physical_candidates import infer, candidate_id
from task_flow.planning_input import validate_request, native_reports, public_view
from design.plans import resource_conflicts
from design.vocabulary import KW


class ComponentInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = example()
        cls.result = run(cls.data, 'optimization')
        cls.audit = verify(cls.result)

    def test_actual_role_free_components_to_scored_network(self):
        r = self.result
        self.assertEqual(r['status'], 'selected')
        self.assertEqual(self.audit['status'], 'passed')
        self.assertEqual(r['candidate_report']['owl_reasoning']['engine'], 'HermiT')
        self.assertTrue(r['team_report']['candidates'])
        self.assertTrue(r['optimization_report']['selected_candidate_ids'])
        self.assertEqual(self.data, example())
        for e in self.data['chain_input']['physical_input']['equipment']:
            self.assertNotIn('role', e)
            self.assertTrue(all('role' not in c for c in e['components']))
        wrapper = dict(engine_report=r, input_mode='equipment_components', operation='optimization',
            automatic_member_generation=True, verification=self.audit, input_sha256=digest(self.data), result_sha256=r['result_sha256'])
        team, optimized = native_reports(wrapper)
        self.assertIs(team, r['team_report'])
        self.assertIs(optimized, r['optimization_report'])
        self.assertTrue(all(m['component_id'] for m in public_view(wrapper)['members']))

    def test_public_and_component_attributes_do_not_cross_siblings(self):
        p = deepcopy(self.data)
        e = p['chain_input']['physical_input']['equipment'][0]
        e['attributes']['platform_note'] = 'shared platform fact'
        e['components'][0]['attributes']['sensor_range'] = dict(value=80, unit='sim-distance')
        e['components'][1]['attributes']['processing_limit'] = dict(value=30, unit='1')
        normalized, _ = expand(p)
        units = {u['id']: u for u in normalized['chain_input']['physical_input']['equipment']}
        a, b = (units[c['id']]['attributes'] for c in e['components'])
        self.assertEqual(a['platform_note'], b['platform_note'])
        self.assertNotIn('sensor_range', b)
        self.assertNotIn('processing_limit', a)
        a['target_types'].append('changed')
        self.assertNotIn('changed', b['target_types'])
        self.assertNotIn('changed', e['attributes']['target_types'])

    def test_multiple_same_role_components_keep_identity_and_metrics(self):
        p = deepcopy(self.data)
        e = p['chain_input']['physical_input']['equipment'][0]
        component = deepcopy(e['components'][0]); component['id'] = 'another-sensor'
        e['components'].append(component)
        metrics = p['chain_input']['config']['execution']['member_metrics']
        metric = deepcopy(next(m for m in metrics if m['artifact'] == e['components'][0]['id']))
        metric.update(artifact='another-sensor', duration_s=7)
        metrics.append(metric)
        compiled, trace, _ = compile_components(p)
        first = candidate_id(e['components'][0]['id'], 'insight')
        second = candidate_id('another-sensor', 'insight')
        self.assertNotEqual(first, second)
        self.assertEqual(trace['role_to_physical'][first], trace['role_to_physical'][second])
        duration = {m['artifact']: m['duration_s'] for m in compiled['config']['execution']['member_metrics'] if m['activity'] == 'observe'}
        self.assertEqual((duration[first], duration[second]), (1, 7))

    def test_physical_capacity_and_inventory_are_not_duplicated(self):
        scene = deepcopy(self.result['compiled_input']['scene'])
        aliases = [a['id'] for a in scene['artifacts'] if a['attributes']['physical_id'] == 'equipment-multi']
        self.assertEqual(len(aliases), 2)
        def chain(alias):
            return dict(plan=dict(resource_usage=[dict(artifact=alias, capacity=1, inventory=1, start_s=0, end_s=2)]))
        for a in scene['artifacts']:
            if a['id'] in aliases:
                a.update(consumable=True, inventory=1)
        errors = resource_conflicts([chain(a) for a in aliases], scene)
        self.assertTrue(any(e['code'] == 'PHYSICAL_CAPACITY' for e in errors))
        self.assertTrue(any(e['code'] == 'PHYSICAL_INVENTORY' for e in errors))

    def test_missing_metrics_are_blocked_and_not_fabricated(self):
        p = deepcopy(self.data)
        p['chain_input']['config']['execution']['member_metrics'] = [m for m in
            p['chain_input']['config']['execution']['member_metrics'] if m['activity'] != 'observe']
        r = run(p, 'chains')
        self.assertEqual(r['status'], 'blocked_missing_execution_inputs')
        self.assertIsNone(r['team_report'])
        self.assertTrue(r['identity_trace']['diagnostics'])
        self.assertEqual(verify(r)['status'], 'passed')

    def test_invalid_scopes_ids_roles_and_links_rejected_before_inference(self):
        for kind in ('duplicate', 'overlap', 'role', 'public_role', 'empty', 'metric', 'link'):
            with self.subTest(kind=kind):
                p = deepcopy(self.data)
                chain = p['chain_input']; e = chain['physical_input']['equipment'][0]
                if kind == 'duplicate': e['components'].append(deepcopy(e['components'][0]))
                if kind == 'overlap': e['attributes']['can_observe'] = False
                if kind == 'role': e['components'][0]['role'] = 'insight'
                if kind == 'public_role': e['attributes']['role'] = 'insight'
                if kind == 'empty': e['components'] = []
                if kind == 'metric': chain['config']['execution']['member_metrics'][0]['artifact'] = e['id']
                if kind == 'link': chain['physical_links'][0]['from'] = 'unknown'
                with self.assertRaises(ValueError): expand(p)

    def test_outer_mode_is_explicit_and_old_formats_remain_distinct(self):
        p = dict(format_version='planning-input-1.0', input_mode='equipment_components', operation='preview', data=self.data)
        validate_request(p)
        p['input_mode'] = 'equipment_only'
        with self.assertRaisesRegex(ValueError, '格式与当前选择不一致'): validate_request(p)
        from excel_entry.physical_candidates_lab import get
        status, body, _ = get('/physical-input/entry-example/equipment_components/preview.json')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)['format_version'], self.data['format_version'])

    def test_public_preview_dispatch_and_independent_replay(self):
        from task_flow.planning_input import run as entry_run, verify as entry_verify
        p = dict(format_version='planning-input-1.0', input_mode='equipment_components', operation='preview', data=self.data)
        r = entry_run(p)
        self.assertTrue(r['automatic_member_generation'])
        self.assertEqual(entry_verify(r)['status'], 'passed')
        self.assertTrue(all(m['component_id'] for m in public_view(r)['members']))

    def test_http_component_preview_uses_new_mode(self):
        from excel_entry.weekly_app import WeeklyHandler
        server = HTTPServer(('127.0.0.1', 0), WeeklyHandler)
        thread = Thread(target=server.serve_forever, daemon=True); thread.start()
        base = 'http://127.0.0.1:' + str(server.server_port)
        payload = dict(format_version='planning-input-1.0', input_mode='equipment_components', operation='preview', data=self.data)
        try:
            with urlopen(base + '/physical-input') as response:
                self.assertIn('equipment_components', response.read().decode('utf8'))
            with patch('fdna.workflow_common.write_bundle') as write:
                with urlopen(Request(base + '/physical-input/api/entry', data=json.dumps(payload).encode(),
                    headers={'Content-Type': 'application/json', 'Origin': base}), timeout=60) as response:
                    result = json.load(response)
                self.assertEqual(result['verification']['status'], 'passed')
                self.assertEqual(result['result']['input_mode'], 'equipment_components')
                self.assertTrue(all(m['component_id'] for m in result['result']['members']))
                self.assertEqual(write.call_count, 1)
        finally:
            server.shutdown(); server.server_close(); thread.join(timeout=5)

    def test_rehashed_physical_binding_tamper_is_rejected(self):
        r = deepcopy(self.result)
        alias = next(iter(r['identity_trace']['role_to_physical']))
        r['identity_trace']['role_to_physical'][alias] = 'not-the-owner'
        r['result_sha256'] = digest({k: v for k, v in r.items() if k != 'result_sha256'})
        with self.assertRaisesRegex(ValueError, '物理归属不一致'): verify(r)

    def test_numeric_fact_mapping_real_owl_and_renamed_inputs(self):
        # Isolated test knowledge: numerical conditions, not role labels or flags.
        with TemporaryDirectory() as directory:
            root = Path(directory)
            original = Path(__file__).resolve().parents[1] / 'knowledge/physical-candidates-step1.ttl'
            rules = original.read_text(encoding='utf8')
            for field, cap in [('sensor_range', 'AirInsightCapability'), ('processing_limit', 'RapidResponseCoordinationCapability'), ('max_range', 'ShortRangeManifestationCapability')]:
                rules += f'''\np:{field} a owl:DatatypeProperty .
p:{field}Enabled a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (
kw:Artifact [ a owl:Restriction ; owl:onProperty p:{field} ; owl:someValuesFrom
[ a rdfs:Datatype ; owl:onDatatype xsd:decimal ; owl:withRestrictions ([ xsd:minExclusive "0"^^xsd:decimal ]) ] ]) ] ;
rdfs:subClassOf [ a owl:Restriction ; owl:onProperty kw:hasCapability ; owl:hasValue kw:{cap} ] .\n'''
            (root / 'numeric.ttl').write_text(rules, encoding='utf8')
            maps = [dict(id=f, kind='artifact', field=f, property='urn:physical-candidates:step1:' + f,
                datatype='decimal', unit='sim-unit', required=False, source_refs=['synthetic-numeric-test'])
                for f in ('sensor_range', 'processing_limit', 'max_range')]
            maps.append(dict(id='target', kind='target', field='target_type', property=str(KW.targetType), datatype='string', source_refs=['synthetic-numeric-test']))
            (root / 'numeric.json').write_text(json.dumps(dict(mappings=maps)), encoding='utf8')
            p = deepcopy(self.data)
            raw = p['chain_input']['physical_input']
            raw['knowledge'].update(ontology_files=['numeric.ttl'], fact_mappings_file='numeric.json')
            for i, equipment in enumerate(raw['equipment']):
                equipment['id'] = 'renamed-platform-' + str(i)
                for j, c in enumerate(equipment['components']):
                    attrs = c['attributes']; values = {}
                    for flag, field in [('can_observe', 'sensor_range'), ('can_decide', 'processing_limit'), ('can_act', 'max_range')]:
                        if attrs.get(flag): values[field] = dict(value=80, unit='sim-unit')
                    c['attributes'] = values
            # Preview normalization does not need links/metrics in this isolated probe.
            p['chain_input']['physical_links'] = []
            p['chain_input']['config']['execution']['member_metrics'] = []
            with patch('design.knowledge.KNOWLEDGE_ROOT', root):
                normalized, owners = expand(p)
                report = infer(normalized['chain_input']['physical_input'])
                self.assertEqual(len(report['role_entries']), 6)
                for entry in report['role_entries']:
                    self.assertTrue(owners[entry['physical_id']].startswith('renamed-platform-'))


if __name__ == '__main__':
    unittest.main()

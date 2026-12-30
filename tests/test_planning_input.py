from copy import deepcopy
import json
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from http.server import HTTPServer

from fdna.structure import digest
from task_flow.planning_input import example,run,verify,compile_members,native_reports,outputs,validate_request


def request(mode,operation):
    return dict(format_version='planning-input-1.0',input_mode=mode,operation=operation,data=example(mode,operation))


class PlanningInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manual=request('equipment_members','optimization')
        # A real original fifteen-case run; automatic member generators must
        # never be called on this branch, including during verification.
        with (patch('task_flow.physical_candidates.infer',side_effect=AssertionError('automatic generator called')),
              patch('task_flow.physical_chains.run',side_effect=AssertionError('automatic chains called'))):
            cls.manual_result=run(cls.manual)
            cls.manual_check=verify(cls.manual_result)

    def test_manual_keeps_all_supplied_ids_roles_attributes_and_relations(self):
        team,opt=native_reports(self.manual_result)
        source=self.manual['data']['scene']
        self.assertEqual(team['input_snapshot']['scene'],source)
        self.assertEqual(len(team['input_snapshot']['scene']['artifacts']),22)
        self.assertEqual(len(team['candidates']),144)
        self.assertEqual(len(team['feasible_networks']),5118)
        self.assertAlmostEqual(opt['network']['score'],.6262585267336361,places=12)
        self.assertFalse(self.manual_result['automatic_member_generation'])
        self.assertTrue(self.manual_check['single_input_only'])

    def test_auto_preview_does_not_use_manual_branch(self):
        with patch('task_flow.planning_input.compile_members',side_effect=AssertionError('manual compiler called')):
            result=run(request('equipment_only','preview'))
            check=verify(result)
        self.assertTrue(result['automatic_member_generation'])
        self.assertEqual(check['status'],'passed')
        self.assertEqual(native_reports(result),(None,None))
        self.assertTrue(result['engine_report']['role_entries'])

    def test_mismatched_or_mixed_mode_is_rejected_without_dispatch(self):
        payload=request('equipment_only','preview')
        payload['data']=self.manual['data']
        with self.assertRaisesRegex(ValueError,'格式与当前选择不一致'):validate_request(payload)
        payload=request('equipment_only','preview');payload['second_input']=self.manual['data']
        with self.assertRaisesRegex(ValueError,'仅须提供一种'):validate_request(payload)

    def test_declared_member_distance_by_task(self):
        payload = deepcopy(self.manual)
        data = payload['data']
        row = data['config']['execution']['member_metrics'][0]
        row['distance_model'] = dict(
            base={k: row.pop(k) for k in ('duration_s', 'accuracy', 'cost')},
            distance_unit='sim-distance', time_per_distance_s=0.01,
            cost_per_distance=0.02, accuracy_loss_per_distance=0.0001)
        before = digest(data)
        rows = compile_members(data)['config']['execution']['member_metrics']
        calculated = {m['task_id']: m for m in rows if 'task_id' in m}
        self.assertEqual(len(calculated), 3)
        self.assertEqual(calculated['job-T14']['duration_s'], 6.553)
        self.assertEqual(calculated['job-T32']['duration_s'], 7.311)
        self.assertAlmostEqual(calculated['job-T14']['accuracy'], 0.94 - 55.317267 * 0.0001)
        self.assertAlmostEqual(calculated['job-T14']['cost']['value'], 1.8 + 55.317267 * 0.02)
        result = run(payload)
        self.assertFalse(result['automatic_member_generation'])
        self.assertEqual(verify(result)['status'], 'passed')
        self.assertEqual(before, digest(data))
        row['distance_model']['distance_unit'] = 'wrong'
        with self.assertRaisesRegex(ValueError, 'unit mismatch'):
            compile_members(data)

    def test_equipment_outage_gates_members_without_changing_original_input(self):
        data=deepcopy(self.manual['data'])
        next(e for e in data['equipment'] if e['id']=='physical-201')['available']=False
        before=digest(data);compiled=compile_members(data)
        affected=[a for a in compiled['scene']['artifacts'] if a['attributes']['physical_id']=='physical-201']
        self.assertEqual({a['id'] for a in affected},{'D101','A68'})
        self.assertTrue(all(not a['available'] for a in affected))
        self.assertEqual(digest(data),before)
        self.assertFalse(next(a for a in compiled['scene']['artifacts'] if a['id']=='C33')['available'])

    def test_unused_registered_equipment_does_not_create_members(self):
        data=deepcopy(self.manual['data'])
        data['equipment'].append(dict(id='unused-equipment',available=True,source_refs=['test']))
        compiled=compile_members(data)
        self.assertEqual([a['id'] for a in compiled['scene']['artifacts']],[a['id'] for a in data['scene']['artifacts']])

    def test_missing_owner_duplicate_identity_and_bad_metrics_rejected(self):
        data=deepcopy(self.manual['data']);data['equipment'].pop()
        with self.assertRaisesRegex(ValueError,'未登记'):compile_members(data)
        data=deepcopy(self.manual['data']);data['equipment'].append(deepcopy(data['equipment'][0]))
        with self.assertRaisesRegex(ValueError,'重复'):compile_members(data)
        data=deepcopy(self.manual['data']);data['config']['execution']['member_metrics'][0]['artifact']='unknown-member'
        with self.assertRaisesRegex(ValueError,'unknown artifact'):compile_members(data)

    def test_native_export_works_with_existing_capability_conversion(self):
        from fdna.team_selected_bridge import selected_team_report
        from fdna.capability_state_bridge import draft
        _,native=native_reports(self.manual_result)
        selected=selected_team_report(native,capability_evidence=True,physical_identity=True)
        mapping=draft(selected,'dual-input-normal-simulation',physical_identity=True)
        self.assertEqual(len(mapping['states']),9)
        self.assertEqual(selected['physical_identity']['role_to_physical']['D101'],'physical-201')
        exported=outputs(self.manual_result,self.manual_check)
        self.assertEqual(json.loads(exported['team_optimization.json'])['format_version'],native['format_version'])
        self.assertIn('team_report.json',exported)

    def test_rehashed_mode_tamper_is_rejected(self):
        result=deepcopy(self.manual_result);result['input_mode']='equipment_only'
        result['result_sha256']=digest({k:v for k,v in result.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError,'输入方式与本轮结果'):verify(result)


class PlanningInputHTTPTests(unittest.TestCase):
    def test_routes_and_wrong_mode_duplicate_keys_are_rejected(self):
        from excel_entry.weekly_app import WeeklyHandler
        server=HTTPServer(('127.0.0.1',0),WeeklyHandler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)
        try:
            with urlopen(base+'/physical-input') as r:self.assertIn('装备与成员输入',r.read().decode('utf8'))
            with urlopen(base+'/physical-input/lab') as r:self.assertIn('唯一物理装备',r.read().decode('utf8'))
            for mode in ('equipment_only','equipment_members'):
                with urlopen(base+'/physical-input/entry-example/'+mode+'/optimization.json') as r:self.assertIn('format_version',json.load(r))
            payload=request('equipment_only','preview');payload['data']=example('equipment_members','chains')
            for body,origin,status in [(json.dumps(payload).encode(),base,400),
                (b'{"format_version":"a","format_version":"b"}',base,400),
                (b'{}','https://other.example',403)]:
                with self.assertRaises(HTTPError) as error:urlopen(Request(base+'/physical-input/api/entry',data=body,headers={'Origin':origin}),timeout=20)
                self.assertEqual(error.exception.code,status);error.exception.close()
            with self.assertRaises(HTTPError) as error:urlopen(base+'/physical-input/entry-artifacts/invalid/report.json')
            self.assertEqual(error.exception.code,404);error.exception.close()
        finally:server.shutdown();server.server_close();thread.join(timeout=5)


if __name__=='__main__':unittest.main()

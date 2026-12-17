from pathlib import Path
from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from http.server import HTTPServer
from threading import Thread
from urllib.request import Request,urlopen
from fdna.structure import digest
from task_flow.planning_input import run,verify,outputs,public_view,validate_request
from task_flow.equipment_activity_metrics import prepare as allocate,map_legacy_rows
from workflow_tools.property_case_common import load_source,read
from workflow_tools.compare_flat_property_case import prepare_case

ROOT=Path(__file__).resolve().parents[1]


def scoped_data(flat):
    data=deepcopy(flat);data['format_version']='flat-native-task-input-1.0'
    rows=data['config']['execution'].pop('member_metrics')
    data['activity_metrics']=dict(format_version='equipment-activity-metrics-1.0',member_metrics=rows,source_refs=['scoped-integration-test'])
    return data


class ScopedInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=load_source(ROOT/'formation_generator/selected_small_case/declared_work_inputs')
        cls.flat,cls.answers,_=prepare_case(cls.source,read(ROOT/'data/physical_candidates/fifteen_scope/policy.json'),max_network_nodes=1000000,max_reference_combinations=100000)
        cls.data=scoped_data(cls.flat)
        row=deepcopy(cls.data['activity_metrics']['member_metrics'][0])
        row.update(task_id=cls.data['physical_input']['tasks'][1]['id'],duration_s=row['duration_s']+.125)
        cls.data['activity_metrics']['member_metrics'].append(row)
        cls.payload=dict(format_version='planning-input-1.0',input_mode='equipment_only',operation='chains',data=cls.data)
        cls.report=run(cls.payload);cls.audit=verify(cls.report)

    def test_unified_entry_emits_native_configs_and_engine_consumes_them(self):
        engine=self.report['engine_report'];self.assertEqual(self.audit['status'],'passed')
        self.assertEqual(len(engine['compiled_tasks']),3)
        self.assertEqual(len(engine['task_reports']),3)
        for compiled,executed in zip(engine['compiled_tasks'],engine['task_reports']):
            native=compiled['compiled_input']
            self.assertEqual(executed['team_report']['input_snapshot'],native)
            self.assertEqual([j['task_id'] for j in native['jobs']],[compiled['task_id']])
            self.assertEqual([t['id'] for t in native['scene']['tasks']],[compiled['task_id']])
            self.assertNotIn('member_metrics',self.data['config']['execution'])
        view=public_view(self.report)
        self.assertIsNone(view['network']);self.assertEqual(view['optimality'],'not_run')
        self.assertTrue(view['chains'])
        exported=outputs(self.report,self.audit)
        self.assertEqual(len(json.loads(exported['task_configs.json'])),3)

    def test_task_values_are_different_and_configs_do_not_alias(self):
        configs=self.report['engine_report']['compiled_tasks']
        durations=[]
        original=self.data['activity_metrics']['member_metrics'][0]
        for c in configs:
            rows=c['compiled_input']['config']['execution']['member_metrics']
            matches=[r for r in rows if self.answers[r['artifact']]['physical_id']==original['artifact'] and r['activity']==original['activity']]
            self.assertEqual(len(matches),1);durations.append(matches[0]['duration_s'])
        self.assertEqual(durations,[original['duration_s'],original['duration_s']+.125,original['duration_s']])
        other=deepcopy(configs);other[0]['compiled_input']['config']['execution']['member_metrics'][0]['cost']['value']=999
        self.assertNotEqual(other[1]['compiled_input']['config']['execution']['member_metrics'][0]['cost']['value'],999)

    def test_unified_path_calls_public_allocator_without_case_preparation(self):
        payload=deepcopy(self.payload);payload['operation']='preview'
        with patch('task_flow.equipment_activity_metrics.prepare',wraps=allocate) as called,patch('workflow_tools.compare_flat_property_case.prepare_case',side_effect=AssertionError('case prep called')):
            result=run(payload)
        self.assertGreater(called.call_count,0)
        self.assertEqual(len(result['engine_report']['compiled_tasks']),3)

    def test_legacy_and_scoped_use_the_same_assignment_primitive(self):
        from task_flow import equipment_activity_metrics as m
        members=self.report['engine_report']['member_bindings']
        rows=self.flat['config']['execution']['member_metrics']
        with patch.object(m,'_assign_row',wraps=m._assign_row) as shared:
            legacy=map_legacy_rows(rows,members);count=shared.call_count
            projected=allocate(dict(format_version='equipment-activity-metrics-1.0',member_metrics=rows,source_refs=['test']),
                equipment_ids=[e['id'] for e in self.flat['physical_input']['equipment']],members=members,
                task_ids=['task-new'],cost_unit=self.flat['scene']['policies']['cost_unit'])
            self.assertGreater(count,0);self.assertGreater(shared.call_count,count)
        self.assertEqual(legacy,projected['tasks'][0]['member_metrics'])

    def test_rehashed_config_input_scope_and_resource_tamper_are_rejected(self):
        for kind in ('metric','task','resource','link','template'):
            r=deepcopy(self.report);engine=r['engine_report'];native=engine['compiled_tasks'][0]['compiled_input']
            if kind=='metric':native['config']['execution']['member_metrics'][0]['duration_s']+=1
            if kind=='task':native['jobs']=[]
            if kind=='resource':native['scene']['artifacts'][0]['capacity']+=1
            if kind=='link':native['scene']['links']=[]
            if kind=='template':native['config']['max_members']=2
            engine['result_sha256']=digest({k:v for k,v in engine.items() if k!='result_sha256'})
            r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
            with self.subTest(kind=kind),self.assertRaises(ValueError):verify(r)

    def test_dual_metric_sources_and_joint_optimization_are_rejected(self):
        p=deepcopy(self.payload);p['operation']='optimization'
        with self.assertRaisesRegex(ValueError,'joint optimization'):validate_request(p)
        p=deepcopy(self.payload);p['operation']='preview';p['data']['config']['execution']['member_metrics']=[]
        with self.assertRaisesRegex(ValueError,'must omit'):run(p)

    def test_http_uses_the_same_scoped_protocol(self):
        from excel_entry.weekly_app import WeeklyHandler
        server=HTTPServer(('127.0.0.1',0),WeeklyHandler);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)
        payload=deepcopy(self.payload);payload['operation']='preview'
        try:
            with patch('fdna.workflow_common.write_bundle'):
                with urlopen(Request(base+'/physical-input/api/entry',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','Origin':base}),timeout=180) as response:
                    result=json.load(response)
            self.assertEqual(result['verification']['status'],'passed')
            self.assertEqual(len(result['result']['tasks']),3)
            self.assertIsNone(result['result']['network'])
        finally:server.shutdown();server.server_close();thread.join(timeout=5)

    def test_checked_native_export_preserves_all_task_inputs_and_rejects_tamper(self):
        import tempfile
        from task_flow.task_scoped_export import export_native
        with tempfile.TemporaryDirectory(dir=ROOT/'tmp') as temp:
            target=Path(temp)/'native';audit=export_native(self.report,target)
            self.assertEqual(audit['status'],'passed')
            for task in self.report['engine_report']['compiled_tasks']:
                original=task['compiled_input'];path=target/original['scene']['tasks'][0]['target']
                for key in ('scene','mapping','config'):self.assertEqual(read(path/(key+'.json')),original[key])
                self.assertEqual(read(path/'catalog.json'),original['jobs'][0]['catalog'])
                self.assertEqual(read(path/'request.json'),original['jobs'][0]['request'])
            self.assertEqual(read(target/'intake/report.json'),self.report)
            with self.assertRaises(ValueError):export_native(self.report,target)
            damaged=deepcopy(self.report);damaged['engine_report']['compiled_tasks'][0]['compiled_input']['config']['max_members']=99
            with self.assertRaises(ValueError):export_native(damaged,Path(temp)/'bad')
            self.assertFalse((Path(temp)/'bad').exists())


if __name__=='__main__':unittest.main()

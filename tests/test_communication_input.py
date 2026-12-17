from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import tempfile,shutil,json
import unittest
from fdna.structure import digest
from task_flow.planning_input import run,verify,outputs,public_view
from tests.test_task_scoped_input import scoped_data
from workflow_tools.property_case_common import load_source,read
from workflow_tools.compare_flat_property_case import prepare_case

ROOT=Path(__file__).resolve().parents[1]
SERVICE='urn:b2-test:Forwarder'


class CommunicationInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(dir=ROOT/'tmp');cls.addClassCleanup(cls.temp.cleanup)
        cls.kroot=Path(cls.temp.name);(cls.kroot/'knowledge').mkdir()
        shutil.copy2(ROOT/'arcane_ontology.ttl',cls.kroot/'arcane_ontology.ttl')
        source=load_source(ROOT/'formation_generator/selected_small_case/declared_work_inputs')
        flat,_,_=prepare_case(source,read(ROOT/'data/physical_candidates/fifteen_scope/policy.json'),max_network_nodes=1000000,max_reference_combinations=100000)
        for name in [*flat['physical_input']['knowledge']['ontology_files'],flat['physical_input']['knowledge']['fact_mappings_file']]:
            shutil.copy2(ROOT/'knowledge'/name,cls.kroot/'knowledge'/name)
        ttl='''@prefix t: <urn:b2-test:> .
@prefix kw: <http://example.org/arcaneweb#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
t:forwardingEnabled a owl:DatatypeProperty .
t:Forwarder a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf (
kw:Artifact [ a owl:Restriction ; owl:onProperty t:forwardingEnabled ; owl:hasValue true ]) ] .
'''
        (cls.kroot/'knowledge/service.ttl').write_text(ttl,encoding='utf-8')
        cls.data=scoped_data(flat);cls.data['format_version']='flat-native-task-input-1.1'
        raw=cls.data['physical_input']
        raw['knowledge']['ontology_files'].append('service.ttl')
        facts=read(cls.kroot/'knowledge'/raw['knowledge']['fact_mappings_file'])
        facts['mappings'].append(dict(id='b2-forwarding',kind='artifact',field='forwarding_enabled',property='urn:b2-test:forwardingEnabled',datatype='boolean',required=False,source_refs=['synthetic-b2-test']))
        (cls.kroot/'knowledge'/raw['knowledge']['fact_mappings_file']).write_text(json.dumps(facts),encoding='utf-8')
        unit=next(e for e in raw['equipment'] if e['id']=='physical-122');unit['attributes']['forwarding_enabled']=True
        cls.data['transport_service_rules']=[dict(id='test-forwarder-rule',entailed_type=SERVICE,scope='forwarding',attribute_fields={},source_refs=['synthetic-b2-test'])]
        execution=cls.data['config']['execution'];routing=deepcopy(execution['routing'])
        for key in ('routing','relay_metrics','local_handoffs','declared_routes_only'):execution.pop(key,None)
        link_rows=[]
        for link in cls.data['scene']['links']:
            r={k:deepcopy(v) for k,v in link.items() if k not in ('from_role','to_role')}
            r['from']=dict(physical_id=link['from'],scope=link['from_role']);r['to']=dict(physical_id=link['to'],scope=link['to_role']);link_rows.append(r)
        cls.data['scene']['links']=[]
        relay=dict(physical_id='physical-122',scope='forwarding')
        path=dict(**{'from':dict(physical_id='physical-33',scope='insight'),'to':dict(physical_id='physical-201',scope='coordination')},
            paths=[dict(via=[relay],source_refs=['synthetic-b2-test'])])
        tasks=[]
        for task in raw['tasks']:
            tasks.append(dict(task_id=task['id'],links=deepcopy(link_rows),routing=dict(deepcopy(routing),routes=[deepcopy(path)]),
                relay_metrics=[dict(artifact=deepcopy(relay),duration_s=.3,cost=dict(value=.2,unit=cls.data['scene']['policies']['cost_unit']),source_refs=['synthetic-b2-test'])],
                declared_routes_only=False))
        cls.data['communication']=dict(format_version='equipment-communication-1.0',tasks=tasks,source_refs=['synthetic-b2-test'])
        cls.payload=dict(format_version='planning-input-1.0',input_mode='equipment_only',operation='chains',data=cls.data)
        with cls.local():cls.result=run(cls.payload);cls.audit=verify(cls.result)

    @classmethod
    def local(cls):
        from contextlib import ExitStack
        stack=ExitStack();stack.enter_context(patch('design.knowledge.ROOT',cls.kroot));stack.enter_context(patch('design.knowledge.KNOWLEDGE_ROOT',cls.kroot/'knowledge'));return stack

    def test_unified_entry_emits_and_native_engine_consumes_relay_config(self):
        engine=self.result['engine_report'];self.assertEqual(self.audit['status'],'passed')
        services=engine['communication']['transport_bindings'];self.assertEqual(len(services),1)
        sid=next(iter(services));used=[]
        for compiled,reported in zip(engine['compiled_tasks'],engine['task_reports']):
            self.assertEqual(compiled['compiled_input'],reported['team_report']['input_snapshot'])
            self.assertEqual(compiled['compiled_input']['config']['execution']['relay_metrics'][0]['artifact'],sid)
            used.extend(m for c in reported['team_report']['candidates'].values() for m in c['execution']['messages'] if sid in m['route']['via'])
        self.assertTrue(used)
        view=public_view(self.result);self.assertTrue(any(m.get('service_scope')=='forwarding' for m in view['members']))
        self.assertIn('communication_projection.json',outputs(self.result,self.audit))

    def test_transport_has_no_task_decision_capability_and_keeps_physical_quota(self):
        engine=self.result['engine_report'];service=engine['communication']['transport_artifacts'][0]
        self.assertEqual(service['attributes']['physical_proven_capabilities'],[])
        original=next(e for e in self.data['physical_input']['equipment'] if e['id']=='physical-122')
        for key in ('capacity','consumable','inventory','cooldown_s'):self.assertEqual(service[key],original[key])
        self.assertNotIn(service['id'],engine['member_bindings'])

    def test_http_entry_accepts_communication_protocol_and_exposes_service_scope(self):
        from http.server import HTTPServer
        from threading import Thread
        from urllib.request import Request,urlopen
        from excel_entry.weekly_app import WeeklyHandler
        server=HTTPServer(('127.0.0.1',0),WeeklyHandler);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)
        payload=deepcopy(self.payload);payload['operation']='preview'
        try:
            with self.local(),patch('fdna.workflow_common.write_bundle'):
                with urlopen(Request(base+'/physical-input/api/entry',data=json.dumps(payload).encode(),
                    headers={'Origin':base,'Content-Type':'application/json'}),timeout=180) as response:
                    result=json.load(response)
            self.assertEqual(result['verification']['status'],'passed')
            self.assertTrue(any(m.get('service_scope')=='forwarding' for m in result['result']['members']))
        finally:server.shutdown();server.server_close();thread.join(timeout=5)

    def test_false_forwarding_fact_cannot_generate_service_or_map_hop(self):
        payload=deepcopy(self.payload);payload['operation']='preview'
        unit=next(e for e in payload['data']['physical_input']['equipment'] if e['id']=='physical-122')
        unit['attributes']['forwarding_enabled']=False
        with self.local(),self.assertRaisesRegex(ValueError,'unproven'):run(payload)

    def test_rehashed_communication_or_service_tamper_is_rejected(self):
        for kind in ('config','projection','proof'):
            r=deepcopy(self.result);engine=r['engine_report']
            if kind=='config':engine['compiled_tasks'][0]['compiled_input']['config']['execution']['routing']['routes']=[]
            if kind=='projection':
                p=engine['communication']['communication_projection'];p['tasks'][0]['routing']['routes'][0]['paths']=[]
                p['result_sha256']=digest({k:v for k,v in p.items() if k!='result_sha256'})
            if kind=='proof':engine['communication']['transport_artifacts'][0]['capacity']+=1
            engine['result_sha256']=digest({k:v for k,v in engine.items() if k!='result_sha256'})
            r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
            with self.subTest(kind=kind),self.local(),self.assertRaises(ValueError):verify(r)

    def test_dual_declarations_and_unintegrated_resource_policy_block(self):
        for kind in ('links','routing','capacity','interface'):
            p=deepcopy(self.payload);p['operation']='preview';d=p['data']
            if kind=='links':d['scene']['links']=[{}]
            if kind=='routing':d['config']['execution']['routing']={}
            if kind=='capacity':d['scene']['policies']['multi_role_capacity']={}
            if kind=='interface':d['communication']['interfaces']=[dict(physical_id='physical-33',interface_id='radio',allowed_scopes=['insight','coordination'],resource_id='independent-radio-slots',source_refs=['synthetic-b2-test'])]
            with self.subTest(kind=kind),self.local(),self.assertRaises(ValueError):run(p)

    def test_resource_protocol_compiles_and_native_execution_checks_full_policy(self):
        from task_flow.task_scoped_input import compile_tasks,verify_compilation
        from tests.test_capacity_execution import configure
        from task_flow.team_feasibility import run_teams
        from task_flow.team_verify import verify_teams
        data=deepcopy(self.data);data['format_version']='flat-native-task-input-1.2'
        for rule in data['scene']['artifact_rules']:
            rule['when'].append(dict(field='artifact.source_role',op='eq',value={'insight':'R','coordination':'D','manifestation':'A'}[rule['role']]))
        source_scene=deepcopy(self.result['engine_report']['compiled_tasks'][0]['compiled_input']['scene'])
        services=set(self.result['engine_report']['communication']['transport_bindings'])
        codes={a['id']:('C' if a['id'] in services else {'insight':'R','coordination':'D','manifestation':'A'}[a['role']]) for a in source_scene['artifacts']}
        # Synthetic capacity declarations reuse the existing native fixture model.
        for a in source_scene['artifacts']:a['cooldown_s']=0
        configure(source_scene,codes)
        model=deepcopy(source_scene['policies']['multi_role_capacity']);model.pop('role_codes')
        for rule in model['rules']:
            uid=next(r['uid'] for r in model['resources'] if r['resource_id']==rule['resource_id'])
            unit=next(e for e in data['physical_input']['equipment'] if e['id']==uid)
            rule['cooldown_ms']=int(unit['cooldown_s']*1000)
        data['scene']['policies']['multi_role_capacity']=model
        for row in data['scene']['contexts']:row['artifact']=dict(physical_id=row['artifact'])
        data['scene']['resource_groups']=[dict(id=g['id'],capacity=g['capacity'],members=[dict(physical_id=p) for p in g['artifacts']]) for g in data['scene']['resource_groups']]
        data['scene']['resource_groups'].append(dict(id='shared-radio-test',capacity=2,members=[dict(physical_id='physical-122',scope='forwarding')]))
        evidence=self.result['engine_report']['candidate_report']
        with self.local():
            configs,projection,members,comm=compile_tasks(data,evidence,return_communication=True)
            self.assertEqual(verify_compilation(data,evidence,configs,projection,members,comm)['status'],'passed')
            report=run_teams(**configs[0]['compiled_input'])
            self.assertEqual(verify_teams(report)['status'],'passed')
            self.assertTrue(report['candidates'])
            self.assertTrue(all('capacity_ledger' in c['execution'] for c in report['candidates'].values()))
            for artifact in configs[0]['compiled_input']['scene']['artifacts']:
                if artifact['id'] not in services:
                    self.assertEqual(artifact['attributes']['source_role'],codes[artifact['id']])
            for kind in ('quota','code','group','legacy-label'):
                altered=deepcopy(configs);scene=altered[0]['compiled_input']['scene']
                if kind=='quota':scene['policies']['multi_role_capacity']['resources'][0]['limit']+=1
                if kind=='code':scene['policies']['multi_role_capacity']['role_codes'][next(iter(services))]='D'
                if kind=='group':scene['resource_groups'][0]['capacity']+=1
                if kind=='legacy-label':
                    next(a for a in scene['artifacts'] if a['id'] not in services)['attributes']['source_role']='C'
                with self.subTest(kind=kind),self.assertRaises(ValueError):verify_compilation(data,evidence,altered,projection,members,comm)
            from task_flow.task_scoped_input import validate
            contaminated=deepcopy(data);contaminated['physical_input']['equipment'][0]['attributes']['source_role']='D'
            with self.assertRaisesRegex(ValueError,'derived legacy business field'):validate(contaminated)


if __name__=='__main__':unittest.main()

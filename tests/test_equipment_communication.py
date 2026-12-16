from copy import deepcopy
import unittest
from unittest.mock import patch
from fdna.structure import digest
from task_flow.equipment_communication import prepare
from task_flow.equipment_communication_verify import verify
from task_flow.team_execution import edge


class CommunicationMappingTests(unittest.TestCase):
    def setUp(self):
        self.ctx=dict(equipment_ids=['p1','p2','p3'],members={
            'r':dict(physical_id='p1',scope='insight'),'d':dict(physical_id='p1',scope='coordination'),
            'a':dict(physical_id='p2',scope='manifestation'),'c':dict(physical_id='p3',scope='forwarding')},
            relay_members=['c'],task_ids=['t1','t2'],cost_unit='u')
        self.r=dict(physical_id='p1',scope='insight');self.d=dict(physical_id='p1',scope='coordination')
        self.a=dict(physical_id='p2',scope='manifestation');self.c=dict(physical_id='p3',scope='forwarding')
        task=dict(task_id='t1',links=[dict(**{'from':self.r,'to':self.d},communicates=None,controls=None,
                distance=dict(value=1,unit='m'),max_distance=dict(value=10,unit='m'),source_refs=['test'],blocking_issue_ids=[])],
            routing=dict(closed_world=True,direct_latency_s=.1,routes=[
                dict(**{'from':self.r,'to':self.d},paths=[dict(via=[self.c],source_refs=['relay'])]),
                dict(**{'from':self.d,'to':self.a},paths=[]),
                dict(**{'from':self.a,'to':self.r},paths=[dict(via=[],latency_s=.2,source_refs=['direct'])])]),
            relay_metrics=[dict(artifact=self.c,duration_s=.3,cost=dict(value=2,unit='u'),source_refs=['test'])],
            declared_routes_only=True)
        self.doc=dict(format_version='equipment-communication-1.0',source_refs=['test'],tasks=[task,dict(deepcopy(task),task_id='t2')])

    def project(self,doc=None,**kw):
        source=deepcopy(self.doc if doc is None else doc);ctx=deepcopy(self.ctx);ctx.update(kw)
        result=prepare(source,**ctx);self.assertEqual(verify(result,source,**ctx)['status'],'passed')
        return result,source,ctx

    def test_direct_relay_internal_empty_direction_and_unknown_are_preserved(self):
        result,_,_=self.project();t=result['tasks'][0]
        self.assertIsNone(t['links'][0]['communicates']);self.assertIsNone(t['links'][0]['controls'])
        routes=t['routing']['routes'];self.assertEqual(routes[0],dict(**{'from':'r','to':'d'},paths=[dict(via=['c'],source_refs=['relay'])]))
        self.assertEqual(routes[1]['paths'],[]);self.assertEqual(routes[2]['from'],'a')
        self.assertNotIn('local_handoffs',t)

    def test_omitted_and_empty_local_handoffs_remain_distinct(self):
        d=deepcopy(self.doc);d['tasks'][1]['local_handoffs']=[]
        r,_,_=self.project(d);self.assertNotIn('local_handoffs',r['tasks'][0]);self.assertEqual(r['tasks'][1]['local_handoffs'],[])

    def test_shared_interface_keeps_one_physical_interface_identity(self):
        d=deepcopy(self.doc);d['interfaces']=[dict(physical_id='p1',interface_id='bus',allowed_scopes=['insight','coordination'],resource_id='shared-radio',source_refs=['declared-interface'])]
        r,_,_=self.project(d)
        matches=[x for x in r['endpoint_trace'] if x['endpoint']['physical_id']=='p1']
        self.assertEqual({x['interface']['interface_id'] for x in matches},{'bus'})
        self.assertEqual({x['member_id'] for x in matches},{'r','d'})

    def test_ambiguous_member_or_interface_is_not_arbitrarily_selected(self):
        d=deepcopy(self.doc);d['tasks'][0]['links'][0]['from']={'physical_id':'p1'}
        with self.assertRaisesRegex(ValueError,'ambiguous'):self.project(d)
        d=deepcopy(self.doc);d['interfaces']=[dict(physical_id='p1',interface_id=n,allowed_scopes=['insight','coordination'],source_refs=['test']) for n in ('port-a','port-b')]
        with self.assertRaisesRegex(ValueError,'ambiguous'):self.project(d)
        for task in d['tasks']:
            for link in task['links']:
                for key in ('from','to'):link[key]['interface_id']='port-a'
            for route in task['routing']['routes']:
                for key in ('from','to'):
                    if route[key]['physical_id']=='p1':route[key]['interface_id']='port-a'
        self.project(d)

    def test_unknown_interface_scope_equipment_and_cost_unit_rejected(self):
        for kind in ('interface','scope','equipment','unit'):
            d=deepcopy(self.doc)
            if kind=='interface':d['tasks'][0]['links'][0]['from']['interface_id']='unknown'
            if kind=='scope':d['tasks'][0]['links'][0]['from']['scope']='unproven'
            if kind=='equipment':d['tasks'][0]['links'][0]['from']['physical_id']='unknown'
            if kind=='unit':d['tasks'][0]['relay_metrics'][0]['cost']['unit']='other'
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.project(d)

    def test_duplicate_mapped_declarations_paths_and_missing_relay_rejected(self):
        for kind in ('route','link','path','hop','missing','unproven','latency'):
            d=deepcopy(self.doc);t=d['tasks'][0];ctx={}
            if kind=='route':t['routing']['routes'].append(deepcopy(t['routing']['routes'][0]))
            if kind=='link':t['links'].append(deepcopy(t['links'][0]))
            if kind=='path':t['routing']['routes'][0]['paths']*=2
            if kind=='hop':t['routing']['routes'][0]['paths'][0]['via']*=2
            if kind=='missing':t['relay_metrics']=[]
            if kind=='unproven':ctx['relay_members']=[]
            if kind=='latency':t['routing']['routes'][0]['paths'][0]['latency_s']=.4
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.project(d,**ctx)

    def test_outputs_inputs_and_subsequent_batches_are_isolated(self):
        r,d,c=self.project();before=digest([d,c]);r['tasks'][0]['relay_metrics'][0]['cost']['value']=999
        self.assertEqual(r['tasks'][1]['relay_metrics'][0]['cost']['value'],2)
        self.assertEqual(digest([d,c]),before)
        self.assertEqual(prepare(d,**c)['tasks'][0]['relay_metrics'][0]['cost']['value'],2)

    def test_renamed_equipment_members_and_tasks_are_semantically_mapped(self):
        def rename(x):
            names={'p1':'equip-x','p2':'equip-y','p3':'equip-z','r':'new-r','d':'new-d','a':'new-a','c':'new-c','t1':'job-x','t2':'job-y'}
            if isinstance(x,str):return names.get(x,x)
            if isinstance(x,list):return [rename(v) for v in x]
            if isinstance(x,dict):return {names.get(k,k):rename(v) for k,v in x.items()}
            return x
        r,_,_=self.project(rename(self.doc),**rename(self.ctx))
        self.assertEqual(r['tasks'][0]['routing']['routes'][0]['paths'][0]['via'],['new-c'])

    def test_independent_verifier_never_calls_mapper_and_catches_rehashed_tamper(self):
        r,d,c=self.project()
        with patch('task_flow.equipment_communication.prepare',side_effect=AssertionError('mapper called')):
            self.assertEqual(verify(r,d,**c)['status'],'passed')
        for kind in ('direction','empty','via','metric','trace','policy'):
            x=deepcopy(r);t=x['tasks'][0]
            if kind=='direction':t['routing']['routes'][0]['from']='d'
            if kind=='empty':t['routing']['routes'][1]['paths']=[dict(via=[],latency_s=0,source_refs=['invented'])]
            if kind=='via':t['routing']['routes'][0]['paths'][0]['via']=[]
            if kind=='metric':t['relay_metrics'][0]['duration_s']=99
            if kind=='trace':x['endpoint_trace'][0]['member_id']='d'
            if kind=='policy':t['routing']['closed_world']=False
            x['result_sha256']=digest({k:v for k,v in x.items() if k!='result_sha256'})
            with self.subTest(kind=kind),self.assertRaises(ValueError):verify(x,d,**c)

    def test_low_level_edge_duplicate_last_row_behavior_is_unchanged(self):
        rows=[dict(**{'from':'r','to':'d'},paths=[dict(via=[],latency_s=v,source_refs=['test'])]) for v in (.1,.8)]
        execution=dict(routing=dict(routes=rows,closed_world=True,direct_latency_s=0),source_refs=['test'])
        self.assertEqual(edge('r','d','communication',{},'directed',execution)[2]['routes'][0]['latency_s'],.8)

    def test_empty_route_does_not_fall_back_to_a_valid_direct_link(self):
        r,_,_=self.project();task=r['tasks'][0]
        direct=dict(**{'from':'d','to':'a'},communicates=True,controls=True,distance=dict(value=1,unit='m'),
            max_distance=dict(value=10,unit='m'),source_refs=['test'],blocking_issue_ids=[])
        execution=dict(routing=task['routing'],declared_routes_only=False,source_refs=['test'])
        self.assertEqual(edge('d','a','communication',{('d','a'):direct},'directed',execution)[:2],('fail','NO_DECLARED_ROUTE'))

    def test_reverse_policy_remains_in_native_lookup_not_mapping(self):
        r,_,_=self.project();task=r['tasks'][0]
        execution=dict(routing=task['routing'],source_refs=['test'])
        self.assertEqual(task['routing']['routes'][0]['from'],'r')
        self.assertEqual(edge('d','r','communication',{},'undirected',execution)[0],'pass')
        self.assertEqual(edge('d','r','communication',{},'directed',execution)[:2],('fail','NO_DECLARED_ROUTE'))


if __name__=='__main__':unittest.main()

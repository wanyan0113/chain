from copy import deepcopy
from unittest.mock import patch
import unittest

from fdna.structure import digest
from task_flow.equipment_activity_metrics import prepare
from task_flow.equipment_activity_metrics_verify import verify_projection
from task_flow.team_execution import metric


class EquipmentActivityMetricTests(unittest.TestCase):
    def setUp(self):
        self.context = dict(equipment_ids=['platform-x','platform-y'], members={
            'new-analysis':dict(physical_id='platform-x',role='coordination'),
            'new-action':dict(physical_id='platform-x',role='manifestation')},
            task_ids=['job-one','job-two'], cost_unit='u')
        self.rows = [self.row('decide',2), self.row('act',5)]

    def row(self, activity, duration, **extra):
        return dict(artifact='platform-x', activity=activity, duration_s=duration,
            accuracy=.8, cost=dict(value=3,unit='u'),source_refs=['declared-test'],**extra)

    def project(self,rows=None,**changes):
        context=deepcopy(self.context);context.update(changes)
        doc=dict(format_version='equipment-activity-metrics-1.0',member_metrics=deepcopy(self.rows if rows is None else rows),source_refs=['test'])
        out=prepare(doc,**context)
        self.assertEqual(verify_projection(out,doc,**context)['status'],'passed')
        return out,doc,context

    def test_multiple_roles_use_correct_activity_and_keep_values(self):
        r,_,_=self.project()
        self.assertEqual([(x['artifact'],x['duration_s']) for x in r['tasks'][0]['member_metrics']],
            [('new-analysis',2),('new-action',5)])
        self.assertEqual(r['assignments'][0]['input_index'],0)

    def test_task_scope_override_is_per_selector_and_source_order_is_preserved(self):
        rows=[self.row('decide',2),self.row('act',5),self.row('decide',9,task_id='job-two')]
        r,_,_=self.project(rows)
        self.assertEqual([x['duration_s'] for x in r['tasks'][0]['member_metrics']],[2,5])
        self.assertEqual([x['duration_s'] for x in r['tasks'][1]['member_metrics']],[5,9])
        self.assertEqual(r['not_applicable'],[dict(task_id='job-two',input_index=0,reason='task_specific_same_selector')])

    def test_capability_exact_and_default_selectors_remain_distinct(self):
        r,_,_=self.project([self.row('decide',2),self.row('decide',7,capabilities=['urn:cap:a'])])
        config=dict(execution=dict(member_metrics=r['tasks'][0]['member_metrics']))
        self.assertEqual(metric(config,dict(activity='decide',required_capabilities=['urn:cap:a']),'new-analysis')['duration_s'],7)
        self.assertEqual(metric(config,dict(activity='decide',required_capabilities=['urn:cap:other']),'new-analysis')['duration_s'],2)

    def test_task_default_does_not_erase_a_distinct_global_exact_selector(self):
        r,_,_=self.project([self.row('decide',2),self.row('decide',7,capabilities=['urn:cap:a']),self.row('decide',9,task_id='job-two')])
        self.assertEqual([x['duration_s'] for x in r['tasks'][1]['member_metrics']],[7,9])

    def test_duplicate_selector_never_overwrites(self):
        for rows in ([self.row('decide',2),self.row('decide',3)],
                     [self.row('decide',2,task_id='job-two'),self.row('decide',3,task_id='job-two')],
                     [self.row('decide',2,capabilities=['a','b']),self.row('decide',3,capabilities=['b','a'])]):
            with self.subTest(rows=rows),self.assertRaisesRegex(ValueError,'duplicate scoped metric selector'):self.project(rows)

    def test_unknown_task_equipment_unit_and_activity_are_rejected(self):
        for field,value in [('task_id','wrong-task'),('artifact','unknown-platform'),('activity','invented'),('cost',dict(value=2,unit='other'))]:
            row=self.row('decide',2);row[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):self.project([row])

    def test_no_proven_role_is_reported_and_never_invented(self):
        row=self.row('observe',2)
        r,_,_=self.project([row])
        self.assertTrue(all(not t['member_metrics'] for t in r['tasks']))
        self.assertEqual({r['reason'] for r in r['not_applicable']},{'no_proven_member_for_activity'})

    def test_empty_source_is_not_filled_with_defaults(self):
        r,_,_=self.project([])
        self.assertTrue(all(t['member_metrics']==[] for t in r['tasks']))
        self.assertIn('required-stage completeness',r['coverage'])

    def test_ambiguous_same_equipment_role_and_unknown_owner_are_rejected(self):
        for bindings in (
            dict(self.context['members'],other=dict(physical_id='platform-x',role='coordination')),
            dict(self.context['members'],other=dict(physical_id='unknown',role='insight'))):
            with self.subTest(bindings=bindings),self.assertRaises(ValueError):self.project(members=bindings)

    def test_nested_outputs_tasks_and_batches_do_not_alias(self):
        result,doc,ctx=self.project();source=digest([doc,ctx])
        result['tasks'][0]['member_metrics'][0]['cost']['value']=999
        self.assertEqual(result['tasks'][1]['member_metrics'][0]['cost']['value'],3)
        self.assertEqual(digest([doc,ctx]),source)
        again=prepare(doc,**ctx);self.assertEqual(again['tasks'][0]['member_metrics'][0]['cost']['value'],3)

    def test_rename_equipment_members_and_tasks(self):
        context=deepcopy(self.context);context['equipment_ids']=['changed-x','platform-y']
        context['members']={'id-1':dict(physical_id='changed-x',role='coordination'),'id-2':dict(physical_id='changed-x',role='manifestation')}
        context['task_ids']=['other-job']
        rows=deepcopy(self.rows)
        for row in rows:row['artifact']='changed-x'
        r,_,_=self.project(rows,**context)
        self.assertEqual([m['artifact'] for m in r['tasks'][0]['member_metrics']],['id-1','id-2'])

    def test_independent_verifier_does_not_call_allocator_and_detects_rehashed_tamper(self):
        r,d,c=self.project()
        with patch('task_flow.equipment_activity_metrics.prepare',side_effect=AssertionError('allocator called')):
            self.assertEqual(verify_projection(r,d,**c)['status'],'passed')
        for kind in ('value','owner','order','trace','scope','input'):
            tampered=deepcopy(r)
            if kind=='value':tampered['tasks'][0]['member_metrics'][0]['duration_s']=99
            if kind=='owner':tampered['tasks'][0]['member_metrics'][0]['artifact']='new-action'
            if kind=='order':tampered['tasks'][0]['member_metrics'].reverse()
            if kind=='trace':tampered['assignments'][0]['input_index']=1
            if kind=='scope':tampered['not_applicable'].append(dict(task_id='job-one',input_index=0,reason='task_specific_same_selector'))
            if kind=='input':tampered['binding']['input_sha256']='stale'
            tampered['result_sha256']=digest({k:v for k,v in tampered.items() if k!='result_sha256'})
            with self.subTest(kind=kind),self.assertRaises(ValueError):verify_projection(tampered,d,**c)

    def test_changed_input_and_rule_version_invalidate_saved_projection(self):
        r,d,c=self.project();changed=deepcopy(d);changed['member_metrics'][0]['duration_s']=8
        with self.assertRaisesRegex(ValueError,'input binding'):verify_projection(r,changed,**c)
        r['rule']='different-rule';r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaisesRegex(ValueError,'version'):verify_projection(r,d,**c)


if __name__=='__main__':unittest.main()

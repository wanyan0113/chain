"""Reference-only identity integration; no capacity formula changes."""
from copy import deepcopy
import unittest
from task_flow.equipment_resources import prepare,verify


class EquipmentResourceTests(unittest.TestCase):
    def setUp(self):
        self.members={'auto-d':dict(physical_id='unit',scope='coordination'),
                      'auto-a':dict(physical_id='unit',scope='manifestation'),
                      'auto-c':dict(physical_id='unit',scope='forwarding')}
        self.source=dict(resource_groups=[dict(id='shared',capacity=3,members=[dict(physical_id='unit')]),
                dict(id='non-decision',capacity=1,members=[dict(physical_id='unit',scope='manifestation'),dict(physical_id='unit',scope='forwarding')])],
            contexts=[dict(task='T1',artifact=dict(physical_id='unit',scope='coordination'),attributes={'value':1})],
            policies=dict(multi_role_capacity=dict(format_version='multi-role-capacity-1.0',occupancy_policy='communication-endpoints-v1',resources=[dict(resource_id='independent',limit=2)],rules=[dict(resource_id='independent')])) )

    def compiled(self,source=None,members=None):
        source=self.source if source is None else source;members=self.members if members is None else members
        groups,policies,contexts=prepare(source,members,{'auto-c'})
        policies.update(physical_resource_mode='shared_equipment_v1',role_capability_projection='physical_evidence_v1',reuse_identity_scope='component')
        return dict(resource_groups=groups,policies=policies,contexts=contexts,tasks=[dict(id='T1')],
                    artifacts=[dict(id=n,role='coordination' if b['scope']=='forwarding' else b['scope']) for n,b in members.items()])

    def test_partial_groups_context_scope_and_source_resources_preserved(self):
        before=deepcopy(self.source);scene=self.compiled()
        self.assertEqual(scene['resource_groups'][1]['artifacts'],['auto-a','auto-c'])
        self.assertEqual([c['artifact'] for c in scene['contexts']],['auto-d'])
        self.assertEqual(scene['policies']['multi_role_capacity']['role_codes'],{'auto-d':'D','auto-a':'A','auto-c':'C'})
        self.assertEqual(verify(self.source,scene,self.members,{'auto-c'})['status'],'passed')
        self.assertEqual(before,self.source)

    def test_independent_verifier_does_not_use_generator(self):
        from unittest.mock import patch
        scene=self.compiled()
        with patch('task_flow.equipment_resources.prepare',side_effect=AssertionError('generator called')):
            self.assertEqual(verify(self.source,scene,self.members,{'auto-c'})['status'],'passed')

    def test_quota_policy_resource_role_context_and_group_tamper_rejected(self):
        for kind in ('quota','identity','rule','role','context','group'):
            scene=self.compiled();model=scene['policies']['multi_role_capacity']
            if kind=='quota':model['resources'][0]['limit']=99
            if kind=='identity':model['resources'][0]['resource_id']='replacement'
            if kind=='rule':model['rules'][0]['resource_id']='replacement'
            if kind=='role':model['role_codes']['auto-c']='D'
            if kind=='context':scene['contexts'][0]['artifact']='auto-a'
            if kind=='group':scene['resource_groups'][1]['artifacts'].append('auto-d')
            with self.subTest(kind=kind),self.assertRaises(ValueError):verify(self.source,scene,self.members,{'auto-c'})

    def test_overlap_unknown_scope_and_legacy_member_codes_rejected(self):
        for kind in ('overlap','unknown','scope','old_ids'):
            source=deepcopy(self.source)
            if kind=='overlap':source['resource_groups'][0]['members'].append(dict(physical_id='unit',scope='coordination'))
            if kind=='unknown':source['resource_groups'][0]['members'][0]['physical_id']='missing'
            if kind=='scope':source['resource_groups'][0]['members'][0]['scope']='not-proven'
            if kind=='old_ids':source['policies']['multi_role_capacity']['role_codes']={'D87':'D'}
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.compiled(source)

    def test_generated_identity_changes_do_not_change_equipment_selectors(self):
        members={n+'-renamed':b for n,b in self.members.items()}
        groups,policies,contexts=prepare(self.source,members,{'auto-c-renamed'})
        self.assertEqual(groups[1]['artifacts'],['auto-a-renamed','auto-c-renamed'])
        self.assertEqual(policies['multi_role_capacity']['role_codes']['auto-c-renamed'],'C')
        self.assertEqual(contexts[0]['artifact'],'auto-d-renamed')

    def test_outputs_are_isolated_from_input_and_other_calls(self):
        scene=self.compiled();scene['policies']['multi_role_capacity']['resources'][0]['limit']=99
        scene['contexts'][0]['attributes']['value']=99
        next_scene=self.compiled()
        self.assertEqual(next_scene['policies']['multi_role_capacity']['resources'][0]['limit'],2)
        self.assertEqual(next_scene['contexts'][0]['attributes']['value'],1)

    def test_unproved_context_is_reported_without_creating_member(self):
        self.source['contexts'].append(dict(task='T1',artifact=dict(physical_id='unit',scope='insight'),attributes={}))
        scene=self.compiled()
        audit=verify(self.source,scene,self.members,{'auto-c'})
        self.assertEqual(audit['not_applicable_contexts'],[dict(input_index=1,reason='no_proven_member_for_context_selector')])
        self.assertEqual(len(scene['contexts']),1)


if __name__=='__main__':unittest.main()

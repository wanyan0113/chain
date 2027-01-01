"""Native bridge regressions; synthetic execution cases, not OWL acceptance."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from design.plans import communication_resources, resource_conflicts
from task_flow.capacity_execution import attach, reference_attachment, validate_policy, conflicts
from task_flow.team_execution import prepare_execution, verify_execution
from tests.test_capacity_ledger import resource
from tests.test_team_execution import timed_fixture, generated


def configure(scene, codes):
    resources, rules = [], []
    by_uid = {}
    for a in scene['artifacts']:
        by_uid.setdefault(a['attributes']['physical_id'], set()).add(codes[a['id']])
    for uid, roles in by_uid.items():
        specs = [(uid+'/slots', roles, 3, 'work_slots')]
        specs += [(uid+'/role/'+role, [role], 1 if role == 'C' else 3, 'role') for role in sorted(roles)]
        non_d = roles - {'D'}
        if non_d: specs.append((uid+'/non-D', non_d, 1, 'shared_group'))
        for name, selected, capacity, kind in specs:
            r, rule = resource(name, sorted(selected), capacity)
            r.update(uid=uid, kind=kind)
            resources.append(r); rules.append(rule)
    scene['policies'].update(physical_resource_mode='shared_equipment_v1', multi_role_capacity=dict(
        format_version='multi-role-capacity-1.0', occupancy_policy='communication-endpoints-v1',
        role_codes=codes, resources=resources, rules=rules))
    validate_policy(scene)
    return scene


def fixture_scene():
    aliases = [('D17','17','D'),('C17','17','C'),('R17','17','R'),
               ('D26','26','D'),('A173','173','A'),('A199','199','A')]
    scene = dict(artifacts=[dict(id=name, role='coordination', attributes={'physical_id':uid},
        capacity=3, consumable=False, inventory=0, cooldown_s=0) for name,uid,_ in aliases], policies={})
    return configure(scene, {a:r for a,_,r in aliases})


def message_chain(scene, task, sender, receiver, via, start, end):
    ex = dict(schedule=[], chosen_routes=[], messages=[dict(stage_index=0, from_member=sender,
        to_member=receiver, route={'via':via}, start_s=start, end_s=end)])
    ex['capacity_ledger'] = attach(task, [], ex, scene)
    ids = communication_resources(scene, [sender, *via, receiver])
    return dict(task=task, execution=ex, plan=dict(steps=[], resource_usage=[dict(artifact=a, capacity=1,
        inventory=0, start_s=start, end_s=end) for a in ids]))


class CapacityExecutionTests(unittest.TestCase):
    def test_generation_prepares_once_per_independent_ledger(self):
        from task_flow import capacity_ledger

        scene = fixture_scene()
        for index in range(2):
            with patch.object(capacity_ledger, 'prepare', wraps=capacity_ledger.prepare) as prepare:
                chain = message_chain(scene, 'relay', 'D26', 'A173', ['C17'], index, index+1)
                self.assertEqual(prepare.call_count, 1)
            execution = chain['execution']
            self.assertEqual(execution['capacity_ledger'],
                             reference_attachment('relay', [], execution, scene))

    def test_reference_validates_once_per_chain_and_rechecks_external_demands(self):
        from task_flow import capacity_reference

        scene = fixture_scene()
        chain = message_chain(scene, 'relay', 'D26', 'A173', ['C17'], 0, 1)
        execution = chain['execution']
        with patch.object(capacity_reference, 'validate_demands',
                          wraps=capacity_reference.validate_demands) as validate:
            for expected_calls in (1, 2):
                ledger = reference_attachment(chain['task'], [], execution, scene)
                self.assertEqual(ledger, execution['capacity_ledger'])
                self.assertEqual(validate.call_count, expected_calls)

        demands = ledger['demands']
        demands.append(deepcopy(demands[0]))
        resources = scene['policies']['multi_role_capacity']['resources']
        with self.assertRaisesRegex(ValueError, 'duplicate demand identity'):
            capacity_reference.reference_evaluate(resources, ledger['works'], demands)

    def test_actual_conflict_shape_detected_production_and_reference(self):
        s=fixture_scene()
        chains=[message_chain(s,'T11','D26','A173',['C17'],5.415,8.615),
                message_chain(s,'T23','D17','A199',['C17'],5.835,9.035)]
        self.assertTrue(any(c['resource']=='17/role/C' for c in resource_conflicts(chains,s)))
        self.assertTrue(any(c['resource']=='17/role/C' for c in conflicts(chains,s,reference=True)))
        rows={r['resource_id']:r for r in chains[1]['execution']['capacity_ledger']['resources']}
        self.assertEqual(rows['17/slots']['peak'],'1')
        self.assertEqual(rows['17/role/C']['peak'],'1')

    def test_direct_same_uid_keeps_both_roles_without_c(self):
        s=fixture_scene();c=message_chain(s,'direct','R17','D17',[],0,1)
        a=c['execution']['capacity_ledger'];participants=a['works'][0]['participants']
        self.assertEqual({p['role'] for p in participants},{'R','D'})
        rows={r['resource_id']:r for r in a['resources']}
        self.assertEqual(rows['17/slots']['peak'],'1')
        self.assertNotIn('17/role/C',rows)
        self.assertEqual(a,reference_attachment(c['task'],[],c['execution'],s))

    def test_direct_conflict_not_hidden_by_first_d_alias(self):
        s=fixture_scene()
        cs=[message_chain(s,'a','D17','R17',[],0,1),message_chain(s,'b','D17','R17',[],0,1)]
        self.assertTrue(any(c['resource']=='17/non-D' for c in resource_conflicts(cs,s)))

    def test_zero_handoff_and_time_reuse(self):
        s=fixture_scene()
        zero=message_chain(s,'zero','D17','R17',[],1,1)
        self.assertEqual(zero['execution']['capacity_ledger']['resources'],[])
        a=message_chain(s,'a','D17','R17',[],0,1)
        b=message_chain(s,'b','D17','R17',[],1,2)
        self.assertFalse(resource_conflicts([zero,a,b],s))

    def test_reference_ignores_tampered_cached_reservations(self):
        s=fixture_scene()
        cs=[message_chain(s,'a','D17','R17',[],0,1),message_chain(s,'b','D17','R17',[],0,1)]
        for c in cs:c['execution']['capacity_ledger']['resources']=[]
        self.assertTrue(conflicts(cs,s,reference=True))

    def test_missing_new_ledger_rejected(self):
        s=fixture_scene();c=message_chain(s,'a','D17','R17',[],0,1)
        del c['execution']['capacity_ledger']
        with self.assertRaises(ValueError):resource_conflicts([c],s)

    def test_native_generation_and_verifier_with_two_route_options(self):
        f=timed_fixture();s,config,task,template,_,_,names=f
        codes={names[k]:r for k,r in [('sensor','R'),('solver','D'),('reviewer','D'),
                                     ('tool','A'),('wire','C'),('backup','C')]}
        for a in s['artifacts']:
            a['attributes']['physical_id']=('solver-device' if a['id'] in [names['solver'],names['wire']]
                                            else a['id'])
            a['capacity']=3
        configure(s,codes);prepare_execution(s,config)
        (chains,_),_=generated(f)
        self.assertEqual(len(chains),2)
        for c in chains:
            verify_execution(c,task,template,s,config,'directed')
            altered=deepcopy(c);altered['execution']['capacity_ledger']['works'][0]['participants']=[]
            with self.assertRaises(ValueError):verify_execution(altered,task,template,s,config,'directed')

    def test_role_capacities_can_increase_independently(self):
        s=fixture_scene()
        for r in s['policies']['multi_role_capacity']['resources']:
            if r['resource_id']=='17/non-D':r['limit']=2
        a=message_chain(s,'a','D17','R17',[],0,1)
        b=message_chain(s,'b','D17','R17',[],0,1)
        self.assertFalse(resource_conflicts([a,b],s))


if __name__=='__main__':unittest.main()

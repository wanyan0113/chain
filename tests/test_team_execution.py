"""Generic synthetic unit/pipeline tests; no real-case input or Java reasoning."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

from task_flow.contracts import ContractError
from task_flow.joint_identity import sha, canonical
from task_flow.team_contracts import prepare
from task_flow.team_execution import (edge, metric, milliseconds, prepare_execution,
                                      verify_execution, execution_context)
from task_flow.team_feasibility import Budget, checked_edges, generate_chains, run_teams
from task_flow.team_evaluation import scaffold, raw_metrics, plan_key
from task_flow.team_optimization import run_team_optimization
from task_flow.team_optimization_verify import verify_team_optimization
from task_flow.team_verify import verify_teams
from design.plans import resource_conflicts

ROOT = Path(__file__).resolve().parents[1]


def q(value):
    return dict(value=value, unit='credit/use')


def timed_fixture(prefix='lab-'):
    names = {k: prefix+k for k in ('sensor', 'solver', 'reviewer', 'tool', 'wire', 'backup')}
    artifacts = [dict(id=n, role='insight' if k == 'sensor' else 'manifestation' if k == 'tool' else 'coordination',
                      available=True, attributes={}, metrics=None, capacity=1, consumable=False, inventory=0,
                      cooldown_s=0, source_refs=['fixture'], blocking_issue_ids=[]) for k, n in names.items()]
    task = dict(id=prefix+'job', target=prefix+'target', start_s=0, attributes={},
                source_refs=['fixture'], blocking_issue_ids=[])
    scene = dict(format_version='1.0', scope='Generic time/resource unit fixture', tasks=[task], artifacts=artifacts,
                 links=[dict(**{'from':names[c], 'to':names['tool']}, communicates=False, controls=True,
                             distance=dict(value=0, unit='relation'), max_distance=dict(value=1, unit='relation'),
                             source_refs=['fixture'], blocking_issue_ids=[]) for c in ('solver','reviewer')],
                 task_rules=[], artifact_rules=[], weights=dict(time=.3, accuracy=.3, cost=.4),
                 policies=dict(equal_metric_score=.5, cost_unit='credit/use', max_chain_combinations=10000,
                               max_network_combinations=10000, article_table10=False))
    member = [dict(artifact=names[k], activity=a, duration_s=t, cost=q(1), source_refs=['fixture'])
              for k,a,t in [('sensor','observe',1),('solver','decide',2),('reviewer','decide',1.5),('tool','act',3)]]
    pairs = [('sensor','solver'),('reviewer','solver'),('reviewer','tool'),('solver','tool')]
    routes = [dict(**{'from':names[a],'to':names[b]}, paths=[dict(via=[names['wire']],source_refs=['fixture'])] +
                   ([dict(via=[names['backup']],source_refs=['fixture'])] if a == 'sensor' else [])) for a,b in pairs]
    execution = dict(format_version='team-execution-1.0', timing_policy='serial_member_timed',
        allow_adjacent_reuse=False, member_metrics=member,
        fusion_metrics=[dict(activity=a,duration_s=.1 if a=='decide' else 0,cost=q(.1 if a=='decide' else 0),
                             source_refs=['fixture']) for a in ('observe','decide','act')],
        relay_metrics=[dict(artifact=names[k],duration_s=t,cost=q(.1),source_refs=['fixture'])
                       for k,t in [('wire',.1),('backup',.2)]],
        routing=dict(closed_world=True,direct_latency_s=0,routes=routes),source_refs=['fixture'])
    config = dict(format_version='task-flow-team-config-1.0',max_members=2,
        internal_policy='member_to_hub_routes',control_policy='all_contributing_controllers_to_all_executors_direct',
        budgets=dict(flows_per_task=10,flow_analyses=10,team_nodes=1000,plans_per_stage=100,chain_nodes=1000,
                     chains_per_task=100,network_nodes=1000,networks=1000),schedules={},execution=execution)
    steps = [dict(id='s1',activity='observe',role='insight',capabilities=['urn:test:detect'],min_level=0),
             dict(id='s2',activity='decide',role='coordination',capabilities=['urn:test:solve','urn:test:review'],
                  min_level=0,incoming_relation='communication'),
             dict(id='s3',activity='act',role='manifestation',capabilities=['urn:test:act'],min_level=0,incoming_relation='control')]
    template = dict(steps=steps,allow_nonadjacent_reuse=True)
    links = {(e['from'],e['to']):e for e in scene['links']}
    domains=[]
    for step, keys in zip(steps,[['sensor'],['solver','reviewer'],['tool']]):
        members=sorted(names[k] for k in keys)
        hub=names['solver'] if len(keys)>1 else members[0]
        plan=dict(step_instance_id=step['id'],activity=step['activity'],role=step['role'],
                  required_capabilities=step['capabilities'],min_level=0,members=members,hub=hub,
                  capability_assignments=dict(zip(step['capabilities'],[names[k] for k in keys])))
        plan['internal_connections']=checked_edges([(n,hub,'communication') for n in members if n!=hub],
                                                    links,'directed',execution)
        domains.append([plan])
    context=dict(communication_model='directed',**execution_context(config))
    return scene,config,task,template,domains,context,names


def generated(fixture, flow='flow'):
    scene,config,task,template,domains,context,_=fixture
    budget=Budget(config['budgets'])
    return generate_chains(task,flow,template,domains,scene,config,context,budget,100),budget


def complete_quality(source):
    r=scaffold(source)
    r['quality_assumption']='Explicit synthetic stage quality factors; no probability interpretation.'
    r['source_refs']=['fixture']
    for row in r['records']:
        quality=row['quality']
        quality.update(value=.9,origin='synthetic_assumption',source_refs=['fixture'],semantics='quality_score',
                       definition='Synthetic comparable stage output quality',evaluation_method='fixture-v1',
                       population='synthetic fixture tasks',comparison_scale_id='fixture-scale')
        quality['execution_conditions']['description']='Bound synthetic input and execution policy only'
    return r


class GenericExecutionTests(unittest.TestCase):
    def test_selected_network_view_includes_real_relay_resources(self):
        from task_flow.team_optimization import execution_view
        f=timed_fixture();(chains,_),_=generated(f)
        view=execution_view(chains[0],dict(metrics={}),dict(score=0,normalized={}))
        self.assertIn(f[-1]['wire'],view['plan']['members']['relay'])

    def test_execution_verifier_does_not_call_the_production_materializer(self):
        f=timed_fixture();(chains,_),_=generated(f)
        with patch('task_flow.team_execution.materialize',side_effect=AssertionError('generator must not be called')):
            verify_execution(chains[0],f[2],f[3],f[0],f[1],'directed')

    def test_each_transmission_consumes_declared_relay_inventory(self):
        f=timed_fixture();wire=next(a for a in f[0]['artifacts'] if a['id']==f[-1]['wire'])
        wire.update(consumable=True,inventory=3)
        (chains,_),_=generated(f)
        self.assertEqual(len(chains),1)
        self.assertEqual(chains[0]['execution']['chosen_routes'][1][0]['via'],[f[-1]['backup']])
        wire_claims=[r for r in chains[0]['plan']['resource_usage'] if r['artifact']==f[-1]['wire']]
        self.assertEqual(sum(r['inventory'] for r in wire_claims),3)

    def test_declared_cooldown_is_not_silently_ignored_or_auto_scheduled(self):
        f=timed_fixture();f[0]['artifacts'][0]['cooldown_s']=.1
        (chains,_),_=generated(f)
        self.assertFalse(chains)

    def test_three_and_four_stage_candidates_use_the_same_original_optimizer(self):
        short=timed_fixture();short[1]['execution']['allow_adjacent_reuse']=True
        short[5].update(execution_context(short[1]))
        long=deepcopy(short)
        extra=deepcopy(long[3]['steps'][1]);extra['id']='extra-coordination'
        long[3]['steps'].insert(2,extra)
        extra_plan=deepcopy(long[4][1]);extra_plan[0]['step_instance_id']='extra-coordination'
        long[4].insert(2,extra_plan)
        (a,_),_=generated(short,'short-flow');(b,_),_=generated(long,'long-flow')
        self.assertEqual({len(c['plan']['steps']) for c in a+b},{3,4})
        snapshot=dict(scene=short[0],config=short[1],jobs=[dict(task_id=short[2]['id'])],mapping={'communication_model':'directed'})
        source=dict(format_version='task-flow-team-feasibility-1.0',input_snapshot=snapshot,input_hash=sha(snapshot),
                    context=short[5],candidates={c['candidate_id']:c for c in a+b},
                    candidate_search_complete=True,network_search_complete=False)
        check=dict(status='passed',scope='synthetic timing/optimizer boundary fixture only')
        with patch('task_flow.team_optimization.verify_teams',return_value=check):
            result=run_team_optimization(source,complete_quality(source))
        with patch('task_flow.team_optimization_verify.verify_teams',return_value=check):
            verified=verify_team_optimization(result)
        self.assertEqual(verified['status'],'passed',verified)
        self.assertTrue(verified['optimality_verified'])
        self.assertEqual(len(source['candidates'][result['selected_candidate_ids'][0]]['plan']['steps']),3)
        with patch('task_flow.team_optimization.verify_teams',return_value=check):
            limited=run_team_optimization(source,complete_quality(source),max_network_nodes=1)
        self.assertEqual(limited['optimality'],'not_proven')
        with patch('task_flow.team_optimization_verify.verify_teams',return_value=check):
            self.assertFalse(verify_team_optimization(limited)['optimality_verified'])

    def test_multihop_route_accounts_for_each_real_relay(self):
        f=timed_fixture();names=f[-1]
        f[1]['execution']['routing']['routes'][0]['paths']=[dict(via=[names['wire'],names['backup']],source_refs=['fixture'])]
        (chains,_),_=generated(f)
        self.assertEqual(len(chains),1)
        self.assertEqual(chains[0]['execution']['elapsed_s'],6.7)
        message=chains[0]['execution']['messages'][0]
        self.assertEqual(message['relay_cost'],.2)
        used={r['artifact'] for r in chains[0]['plan']['resource_usage'] if r['start_s']==message['start_s']}
        self.assertTrue({names['wire'],names['backup']}<=used)

    def test_unknown_relay_facts_remain_unresolved(self):
        from task_flow.team_execution import route_unknowns
        f=timed_fixture();names=f[-1]
        owl=dict(data_projection=[dict(kind='artifact',owner=names['wire'],required=True,status='unknown',mapping='availability')])
        self.assertEqual(route_unknowns(f[0],f[1],owl),{names['wire']})
        (chains,_),_=generated(f)
        self.assertFalse(chains)  # remaining internal/control transmissions need the blocked relay

    def test_optional_extension_cannot_be_mixed_with_fixed_schedule(self):
        f=timed_fixture();f[1]['schedules']={f[2]['id']:[dict(start_s=0,end_s=1)]*3}
        with self.assertRaises(ContractError):prepare_execution(f[0],f[1])

    def test_relay_and_stage_cost_units_must_match(self):
        f=timed_fixture();f[1]['execution']['relay_metrics'][0]['cost']['unit']='other-unit'
        with self.assertRaises(ContractError):prepare_execution(f[0],f[1])

    def test_communication_never_implies_control(self):
        f=timed_fixture();names=f[-1]
        link=deepcopy(f[0]['links'][0]);link['controls']=False
        self.assertEqual(edge(link['from'],link['to'],'control',{(link['from'],link['to']):link},
                              'directed',f[1]['execution'])[0],'fail')

    def test_same_arithmetic_in_two_unrelated_backgrounds(self):
        for prefix in ('laboratory-','warehouse-'):
            f=timed_fixture(prefix)
            prepare_execution(f[0],f[1])
            (chains,_),_=generated(f)
            self.assertEqual(len(chains),2)
            self.assertEqual(sorted(c['execution']['elapsed_s'] for c in chains),[6.5,6.6])
            self.assertEqual(len({c['candidate_id'] for c in chains}),2)
            for c in chains:
                self.assertEqual(len(c['plan']['steps'][1]['members']),2)
                self.assertEqual(len(c['execution']['messages']),4)  # control and hub demand deduplicated
                verify_execution(c,f[2],f[3],f[0],f[1],'directed')

    def test_route_reservation_and_cooldown_tampering_rejected(self):
        f=timed_fixture();(chains,_),_=generated(f)
        for kind in ('time','reservation','cost','route'):
            c=deepcopy(chains[0])
            if kind=='time':c['execution']['schedule'][1]['end_s']+=1
            elif kind=='reservation':c['plan']['resource_usage'].pop()
            elif kind=='cost':c['execution']['messages'][0]['relay_cost']=100
            else:c['execution']['chosen_routes'][1][0]['via']=['invented']
            with self.assertRaises(ContractError):verify_execution(c,f[2],f[3],f[0],f[1],'directed')

    def test_shared_physical_group_rejects_endpoint_relay_collision(self):
        f=timed_fixture();scene,config,_,_,_,_,names=f
        scene['resource_groups']=[dict(id='shared',capacity=1,artifacts=[names['sensor'],names['wire']])]
        (chains,_),_=generated(f)
        self.assertEqual(len(chains),1)
        self.assertEqual(chains[0]['execution']['chosen_routes'][1][0]['via'],[names['backup']])

    def test_relay_availability_does_not_delete_other_route(self):
        f=timed_fixture();f[0]['artifacts'][-1]['available']=False
        (chains,_),_=generated(f)
        self.assertEqual(len(chains),1)
        self.assertEqual(chains[0]['execution']['elapsed_s'],6.5)

    def test_unknown_route_and_control_remain_unknown(self):
        f=timed_fixture();scene,config,*_,names=f
        e=deepcopy(config['execution']);e['routing']['routes']=[];e['routing']['closed_world']=False
        self.assertEqual(edge(names['sensor'],names['tool'],'communication',{},'directed',e)[0],'unknown')
        self.assertEqual(edge(names['solver'],names['tool'],'control',{},'directed',config['execution'])[0],'unknown')
        e['routing']['closed_world']=True
        self.assertEqual(edge(names['sensor'],names['tool'],'communication',{},'directed',e)[0],'fail')

    def test_millisecond_precision_and_capability_metric_override(self):
        self.assertEqual(milliseconds(.1),100)
        for x in (True,.00001,float('nan'),-1):
            with self.assertRaises(ContractError):milliseconds(x)
        f=timed_fixture();p=f[4][1][0]
        base=deepcopy(f[1]['execution']['member_metrics'][1])
        base.update(capabilities=p['required_capabilities'],duration_s=7)
        f[1]['execution']['member_metrics'].append(base)
        self.assertEqual(metric(f[1],p,base['artifact'])['duration_s'],7)

    def test_budget_truncation_is_visible(self):
        f=timed_fixture();f[1]['budgets']['chain_nodes']=3
        (_, _),budget=generated(f)
        self.assertIn('chain_nodes',budget.hit)

    def test_generic_module_contains_no_case_input_dependency(self):
        text=(ROOT/'task_flow/team_execution.py').read_text(encoding='utf-8')
        for literal in ('selected_small_case','formation_generator','T14','R33','problem.demands'):
            self.assertNotIn(literal,text)


class ExistingEntryExecutionTests(unittest.TestCase):
    """Reuse archived synthetic OWL evidence via a mock, never launch Java."""
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(ROOT/'docs/task-flow/complementary-team-phase1-evidence/full-run.zip') as archive:
            cls.old=json.loads(archive.read('team_report.json').decode('utf-8'))
        snap=cls.old['input_snapshot'];cls.scene=deepcopy(snap['scene']);cls.config=deepcopy(snap['config'])
        cls.config.update(schedules={},internal_policy='member_to_hub_routes')
        cls.config['execution']=dict(format_version='team-execution-1.0',timing_policy='serial_member_timed',
            allow_adjacent_reuse=False,member_metrics=[],fusion_metrics=[],relay_metrics=[],
            routing=dict(closed_world=False,direct_latency_s=.05,routes=[]),source_refs=['fixture'])
        for i,a in enumerate(cls.scene['artifacts']):
            for activity in ('observe','decide','act','assess'):
                cls.config['execution']['member_metrics'].append(dict(artifact=a['id'],activity=activity,
                    duration_s=2+(i%3)*.5,cost=dict(value=1+i%3,unit=cls.scene['policies']['cost_unit']),source_refs=['fixture']))
        for activity in ('observe','decide','act','assess'):
            cls.config['execution']['fusion_metrics'].append(dict(activity=activity,duration_s=.1,
                cost=dict(value=.1,unit=cls.scene['policies']['cost_unit']),source_refs=['fixture']))
        evidence={canonical(a['design_input']['knowledge']['sequences_inline']):a['owl_reasoning'] for a in cls.old['analyses']}
        def cached(document,*args,**kwargs):
            return deepcopy(evidence[canonical(document['knowledge']['sequences_inline'])])
        cls.cached=staticmethod(cached)
        with patch('task_flow.team_feasibility.reason_scene',side_effect=cached):
            cls.source=run_teams(snap['jobs'],cls.scene,snap['mapping'],cls.config)
            cls.legacy=run_teams(snap['jobs'],snap['scene'],snap['mapping'],snap['config'])

    def test_original_feasibility_entry_accepts_generic_execution(self):
        self.assertTrue(self.source['candidates'])
        with patch('task_flow.team_verify.reason_scene',side_effect=self.cached):
            self.assertEqual(verify_teams(self.source)['status'],'passed')

    def test_original_optimization_entry_and_independent_reference(self):
        registry=complete_quality(self.source)
        with patch('task_flow.team_verify.reason_scene',side_effect=self.cached):
            result=run_team_optimization(self.source,registry)
            check=verify_team_optimization(result)
        self.assertEqual(result['format_version'],'task-flow-team-optimization-1.2')
        self.assertEqual(result['status'],'selected')
        self.assertEqual(check['status'],'passed',check)
        self.assertTrue(check['optimality_verified'])
        times=[v['metrics']['time'] for v in result['raw_metrics'].values()]
        self.assertGreater(len(set(times)),1)

    def test_quality_is_still_required_and_no_metric_is_fabricated(self):
        registry=scaffold(self.source)
        raw,missing=raw_metrics(self.source,registry)
        self.assertFalse(raw);self.assertTrue(missing)
        self.assertTrue(all(r['quality']['value'] is None for r in registry['records']))

    def test_cost_and_duration_changes_require_regenerating_bound_execution(self):
        registry=complete_quality(self.source)
        registry['records'][0]['member_metrics'][registry['records'][0]['members'][0]]['cost']['value']+=1
        with self.assertRaises(ContractError):raw_metrics(self.source,registry)

    def test_old_config_and_legacy_pipeline_remain_valid(self):
        prepare(self.old['input_snapshot']['mapping'],self.old['input_snapshot']['config'])
        with patch('task_flow.team_verify.reason_scene',side_effect=self.cached):
            check=verify_teams(self.legacy)
            self.assertEqual(check['status'],'passed',check)
        self.assertEqual(len(self.legacy['candidates']),len(self.old['candidates']))
        self.assertEqual(len(self.legacy['feasible_networks']),len(self.old['feasible_networks']))

    def test_legacy_optimization_keeps_its_policy_and_known_result(self):
        from workflow_tools.team_optimization_demo import synthetic_registry
        with patch('task_flow.team_verify.reason_scene',side_effect=self.cached):
            result=run_team_optimization(self.legacy,synthetic_registry(self.legacy))
            check=verify_team_optimization(result)
        self.assertEqual(result['format_version'],'task-flow-team-optimization-1.1')
        self.assertEqual(result['policy'],'team-fixed-interval-explicit-quality-1.0')
        self.assertEqual(result['network']['score'],.6)
        self.assertEqual(result['network']['cost_per_execution'],25)
        self.assertEqual(check['status'],'passed',check)


if __name__=='__main__':unittest.main()

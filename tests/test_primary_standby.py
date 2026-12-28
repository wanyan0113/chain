"""Phase-one primary/static-standby tests; no failure execution or real case."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from task_flow.contracts import ContractError
from task_flow.joint_identity import sha
from task_flow.primary_standby import validate, validate_scene, static_roles
from task_flow.team_contracts import identity
from task_flow.team_evaluation import scaffold, validate_registry, raw_metrics
from task_flow.team_execution import execution_context
from task_flow.team_feasibility import Budget, generate_chains, run_teams
from task_flow.team_optimization import run_team_optimization, main as optimize_cli
from task_flow.team_optimization_verify import verify_team_optimization
from task_flow.team_verify import verify_teams
from tests.test_team_execution import q
import tests.test_team_execution as execution_tests


CHECK = dict(status='passed', scope='synthetic candidate boundary; no real OWL')


def primary_source(prefix='factory-', *, route_variants=False, fixed=False):
    """Hand-built legal candidate boundaries exercise real network search."""
    kinds = {'s1':'insight','d1':'coordination','s2':'insight','d2':'coordination',
             'x':'manifestation','y':'manifestation','z':'manifestation','w':'manifestation','v':'manifestation'}
    if route_variants:
        kinds.update(r1='coordination',r2='coordination')
    names={k:prefix+k for k in kinds}
    accuracy={'x':.99,'y':.9,'z':.1,'w':.1,'v':.6}
    artifacts=[dict(id=names[k],role=role,available=True,attributes={},metrics=None,capacity=1,
                    consumable=False,inventory=0,cooldown_s=0,source_refs=['synthetic-member-data'],blocking_issue_ids=[])
               for k,role in kinds.items()]
    tasks=[dict(id=prefix+'task'+str(i),target=prefix+'target'+str(i),start_s=0,attributes={},
                source_refs=['synthetic-task-data'],blocking_issue_ids=[]) for i in (1,2)]
    member=[]
    for k,role in kinds.items():
        if k.startswith('r'):
            continue
        a={'insight':'observe','coordination':'decide','manifestation':'act'}[role]
        member.append(dict(artifact=names[k],activity=a,duration_s=1,accuracy=accuracy.get(k,.95),
                           cost=q(1),source_refs=['synthetic-member-data']))
    links=[dict(**{'from':names[a],'to':names[b]},communicates=True,
                controls=kinds[a]=='coordination' and kinds[b]=='manifestation',
                distance=dict(value=1,unit='declared-link'),max_distance=dict(value=2,unit='declared-link'),
                source_refs=['synthetic-connections'],blocking_issue_ids=[])
           for a in kinds for b in kinds if a!=b]
    scene=dict(format_version='1.0',scope='Synthetic normal selection',tasks=tasks,artifacts=artifacts,
               links=links,task_rules=[],artifact_rules=[],weights=dict(time=.3,accuracy=.3,cost=.4),
               policies=dict(equal_metric_score=.5,cost_unit='credit/use',max_chain_combinations=10000,
                             max_network_combinations=10000,max_network_search_nodes=10000,article_table10=False))
    e=dict(format_version='team-execution-1.0',timing_policy='serial_member_timed',allow_adjacent_reuse=False,
           member_metrics=member,fusion_metrics=[dict(activity=a,duration_s=0,cost=q(0),source_refs=['no-fusion'])
                                                for a in ('observe','decide','act')],
           relay_metrics=[],routing=dict(closed_world=False,direct_latency_s=0,routes=[]),source_refs=['synthetic-policy'])
    if route_variants:
        e['relay_metrics']=[dict(artifact=names[k],duration_s=t,cost=q(.1),source_refs=['synthetic-relay'])
                            for k,t in [('r1',.1),('r2',.2)]]
        e['routing']['routes']=[dict(**{'from':names['d1'],'to':names['v']},
                                     paths=[dict(via=[names[k]],source_refs=['synthetic-relay']) for k in ('r1','r2')])]
    config=dict(format_version='task-flow-team-config-1.0',max_members=1,internal_policy='member_to_hub_routes',
                control_policy='all_contributing_controllers_to_all_executors_direct',schedules={},execution=e,
                organization_mode='primary_standby',primary_evaluation=dict(accuracy_origin='synthetic_assumption',
                accuracy_definition='Comparable synthetic member activity quality',source_refs=['synthetic-member-data']),
                budgets=dict(flows_per_task=10,flow_analyses=10,team_nodes=1000,plans_per_stage=100,chain_nodes=1000,
                             chains_per_task=100,network_nodes=1000,networks=1000))
    if fixed:
        for m in member:
            a=next(a for a in artifacts if a['id']==m['artifact'])
            a.setdefault('activity_metrics',{})[m['activity']]={k:deepcopy(m[k]) for k in ('duration_s','accuracy','cost')}
        config.pop('execution')
        config['internal_policy']='member_to_hub_direct'
        config['schedules']={t['id']:[dict(start_s=i,end_s=i+1) for i in range(3)] for t in tasks}
    context=dict(communication_model='directed',organization_mode='primary_standby',**execution_context(config))
    candidates={}
    for i,task in enumerate(tasks,1):
        choices=['w','x','y','v'] if i==1 else ['z','x']
        specs=[('observe','insight',['urn:test:observe'],['s'+str(i)]),
               ('decide','coordination',['urn:test:decide'],['d'+str(i)]),
               ('act','manifestation',['urn:test:act'],choices)]
        steps=[];domains=[]
        for j,(activity,role,caps,objects) in enumerate(specs):
            step=dict(id='s'+str(j),activity=activity,role=role,capabilities=caps,min_level=0)
            if j:step['incoming_relation']='control' if activity=='act' else 'communication'
            steps.append(step)
            domains.append([dict(step_instance_id=step['id'],activity=activity,role=role,
                                 required_capabilities=caps,min_level=0,members=[names[k]],hub=names[k],
                                 capability_assignments={c:names[k] for c in caps},internal_connections=[]) for k in objects])
        chains,_=generate_chains(task,'flow-'+task['id'],dict(steps=steps,allow_nonadjacent_reuse=False),
                                 domains,scene,config,context,Budget(config['budgets']),100)
        candidates.update((c['candidate_id'],c) for c in chains)
    snapshot=dict(scene=scene,config=config,jobs=[dict(task_id=t['id']) for t in tasks],mapping={'communication_model':'directed'})
    source=dict(format_version='task-flow-team-feasibility-1.0',organization_mode='primary_standby',
                input_snapshot=snapshot,input_hash=sha(snapshot),context=context,candidates=candidates,
                candidate_search_complete=True,network_search_complete=True)
    return source,names


def optimize(source, **kw):
    with patch('task_flow.team_optimization.verify_teams',return_value=CHECK):
        return run_team_optimization(source,**kw)


class PrimaryStandbyPolicyTests(unittest.TestCase):
    def test_explicit_unknown_activity_metric_cannot_fall_back_to_general_metric(self):
        source,_=primary_source(fixed=True)
        a=source['input_snapshot']['scene']['artifacts'][0]
        a['metrics']=dict(duration_s=1,accuracy=.99,cost=q(1))
        a['activity_metrics']['observe']=None
        source['input_hash']=sha(source['input_snapshot'])
        with self.assertRaises(ContractError):scaffold(source)

    def test_optional_direct_fixed_time_mode_also_reads_member_accuracy(self):
        source,names=primary_source(fixed=True)
        result=optimize(source)
        self.assertEqual(result['status'],'selected')
        self.assertTrue(all('execution' not in c for c in source['candidates'].values()))
        with patch('task_flow.team_optimization_verify.verify_teams',return_value=CHECK):
            check=verify_team_optimization(result)
        self.assertEqual(check['status'],'passed',check)
        self.assertTrue(check['optimality_verified'])

    def test_global_normal_selection_not_first_found_or_local_best(self):
        for prefix in ('factory-','observatory-'):
            source,names=primary_source(prefix)
            result=optimize(source)
            self.assertEqual(result['status'],'selected')
            chosen=[source['candidates'][c]['plan']['steps'][-1]['members'][0] for c in result['selected_candidate_ids']]
            self.assertEqual(chosen,[names['y'],names['x']])
            with patch('task_flow.team_optimization_verify.verify_teams',return_value=CHECK):
                checked=verify_team_optimization(result)
            self.assertEqual(checked['status'],'passed',checked)
            self.assertTrue(checked['optimality_verified'])

    def test_single_member_accuracy_is_copied_without_manual_team_quality(self):
        source,names=primary_source()
        registry=scaffold(source)
        self.assertEqual(registry['format_version'],'task-flow-team-evaluation-1.3')
        source_by_member={r['artifact']:r['accuracy'] for r in source['input_snapshot']['config']['execution']['member_metrics']}
        for row in registry['records']:
            self.assertEqual(len(row['members']),1)
            self.assertEqual(row['quality']['value'],source_by_member[row['members'][0]])
            self.assertEqual(row['fusion']['duration_s'],0)
        self.assertFalse(validate_registry(source,registry)[1])

    def test_static_standby_checks_entire_selected_network(self):
        source,names=primary_source()
        result=optimize(source)
        act=[s for s in result['primary_standby']['stages'] if s['task_id']=='factory-task1' and s['activity']=='act'][0]
        self.assertEqual(act['primary']['artifact'],names['y'])
        self.assertEqual([r['artifact'] for r in act['standby']],[names['v'],names['w']])
        self.assertNotIn(names['x'],[r['artifact'] for r in act['standby']])  # occupied by task2
        self.assertTrue(result['primary_standby']['complete'])
        self.assertFalse(result['primary_standby']['standby_capacity_reserved'])
        self.assertFalse(result['primary_standby']['failover_verified'])

    def test_backup_limit_and_budget_do_not_change_normal_selection(self):
        source,_=primary_source()
        full=optimize(source)
        source['input_snapshot']['config']['standby']=dict(limit=0,max_checks=1)
        source['input_hash']=sha(source['input_snapshot'])
        disabled=optimize(source)
        self.assertEqual(full['network'],disabled['network'])
        self.assertEqual(full['selected_candidate_ids'],disabled['selected_candidate_ids'])
        self.assertTrue(all(not r['standby'] for r in disabled['primary_standby']['stages']))
        source['input_snapshot']['config']['standby']=dict(limit=3,max_checks=1)
        source['input_hash']=sha(source['input_snapshot'])
        partial=optimize(source)
        self.assertEqual(partial['network'],full['network'])
        self.assertFalse(partial['primary_standby']['complete'])
        self.assertEqual(partial['primary_standby']['checks'],1)

    def test_same_physical_alias_cannot_be_independent_backup(self):
        source,names=primary_source()
        scene=source['input_snapshot']['scene']
        for a in scene['artifacts']:
            if a['id'] in (names['y'],names['v']):a['attributes']['physical_id']='same-physical-unit'
        with self.assertRaises(ContractError):validate_scene(scene,source['input_snapshot']['config'])
        scene['resource_groups']=[dict(id='physical-unit',capacity=1,artifacts=[names['y'],names['v']])]
        validate_scene(scene,source['input_snapshot']['config'])
        source['input_hash']=sha(source['input_snapshot'])
        result=optimize(source)
        act=[s for s in result['primary_standby']['stages'] if s['task_id']=='factory-task1' and s['activity']=='act'][0]
        self.assertNotIn(names['v'],[r['artifact'] for r in act['standby']])

    def test_route_variants_are_deduplicated_per_backup_member(self):
        source,names=primary_source(route_variants=True)
        result=optimize(source)
        act=[s for s in result['primary_standby']['stages'] if s['task_id']=='factory-task1' and s['activity']=='act'][0]
        alternatives=[r for r in act['standby'] if r['artifact']==names['v']]
        self.assertEqual(len(alternatives),1)
        c=source['candidates'][alternatives[0]['replacement_candidate_id']]
        self.assertEqual(c['execution']['elapsed_s'],3.1)
        scores=[r['replacement_network_score'] for r in act['standby']]
        self.assertEqual(scores,sorted(scores,reverse=True))

    def test_automatic_scoring_builds_keys_once_and_audit_rebuilds(self):
        from task_flow import team_evaluation
        source, _ = primary_source()
        with patch.object(team_evaluation, 'plan_keys', wraps=team_evaluation.plan_keys) as keys:
            scored = optimize(source)
            self.assertEqual(keys.call_count, len(source['candidates']))
            audit = verify_team_optimization(scored, source_verifier=lambda _: deepcopy(CHECK))
            self.assertEqual(audit['status'], 'passed', audit)
            self.assertEqual(keys.call_count, 2 * len(source['candidates']))
        self.assertEqual(raw_metrics(source, scored['registry'])[0], scored['raw_metrics'])

    def test_supplied_and_replayed_metrics_still_require_fresh_bindings(self):
        source, _ = primary_source()
        scored = optimize(source)
        changed = deepcopy(scored['registry'])
        changed['records'][0]['quality']['value'] = .123
        with self.assertRaises(ContractError):
            optimize(source, registry=changed)
        scored['registry'] = changed
        scored['registry_hash'] = sha(changed)
        audit = verify_team_optimization(scored, source_verifier=lambda _: deepcopy(CHECK))
        self.assertEqual(audit['status'], 'failed')
        with self.assertRaises(ContractError):
            raw_metrics(source, None)

    def test_manual_primary_precision_override_is_rejected(self):
        source,_=primary_source();r=scaffold(source)
        r['records'][0]['quality']['value']=.123
        with self.assertRaises(ContractError):validate_registry(source,r)

    def test_primary_mode_rejects_multi_active_or_fusion_overhead(self):
        source,_=primary_source();config=source['input_snapshot']['config']
        config['max_members']=2
        with self.assertRaises(ContractError):validate(config)
        config['max_members']=1;config['execution']['fusion_metrics'][0]['duration_s']=.1
        with self.assertRaises(ContractError):validate(config)

    def test_missing_accuracy_cannot_be_replaced_with_a_default(self):
        source,_=primary_source();config=source['input_snapshot']['config']
        del config['execution']['member_metrics'][0]['accuracy']
        with self.assertRaises(ContractError):validate(config)

    def test_role_or_backup_tampering_is_detected(self):
        source,_=primary_source();result=optimize(source)
        result['primary_standby']['stages'][0]['primary']['artifact']='invented'
        with patch('task_flow.team_optimization_verify.verify_teams',return_value=CHECK):
            self.assertEqual(verify_team_optimization(result)['status'],'failed')

    def test_unproven_normal_search_does_not_gain_a_proof_from_backups(self):
        source,_=primary_source();result=optimize(source,max_network_nodes=1)
        self.assertEqual(result['optimality'],'not_proven')
        if result['selected_candidate_ids']:
            self.assertEqual(result['primary_standby']['normal_optimality'],'not_proven')


class PrimaryExistingEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse only the synthetic archived reasoning boundary, never Java or the real case.
        execution_tests.ExistingEntryExecutionTests.setUpClass()
        cls.base=execution_tests.ExistingEntryExecutionTests
        cls.config=deepcopy(cls.base.config)
        cls.config.update(max_members=1,organization_mode='primary_standby',
            primary_evaluation=dict(accuracy_origin='synthetic_assumption',accuracy_definition='Synthetic activity quality',source_refs=['fixture']))
        for i,row in enumerate(cls.config['execution']['member_metrics']):row['accuracy']=.85+.01*(i%5)
        for row in cls.config['execution']['fusion_metrics']:row['duration_s']=0;row['cost']['value']=0
        cls.scene=deepcopy(cls.base.scene)
        next(a for a in cls.scene['artifacts'] if a['id']=='O-Combined')['capacity']=2
        snapshot=cls.base.old['input_snapshot']
        with patch('task_flow.team_feasibility.reason_scene',side_effect=cls.base.cached):
            cls.source=run_teams(snapshot['jobs'],cls.scene,snapshot['mapping'],cls.config)

    def test_original_entry_generates_only_single_active_candidates(self):
        self.assertTrue(self.source['candidates'])
        self.assertTrue(all(len(s['members'])==1 for c in self.source['candidates'].values() for s in c['plan']['steps']))
        with patch('task_flow.team_verify.reason_scene',side_effect=self.base.cached):
            check=verify_teams(self.source)
        self.assertEqual(check['status'],'passed',check)

    def test_original_optimizer_needs_no_extra_team_quality_registry(self):
        with patch('task_flow.team_verify.reason_scene',side_effect=self.base.cached):
            result=run_team_optimization(self.source)
            check=verify_team_optimization(result)
        self.assertEqual(result['format_version'],'task-flow-team-optimization-1.3')
        self.assertEqual(result['status'],'selected')
        self.assertEqual(check['status'],'passed',check)
        self.assertTrue(check['optimality_verified'])

    def test_existing_cli_auto_evaluates_primary_mode_without_metrics_argument(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);path=root/'source.json';out=root/'result'
            path.write_text(json.dumps(self.source,ensure_ascii=False),encoding='utf-8')
            with patch('task_flow.team_verify.reason_scene',side_effect=self.base.cached), patch('builtins.print'):
                status=optimize_cli(['--source-report',str(path),'--output-dir',str(out)])
            self.assertEqual(status,0)
            result=json.loads((out/'team_optimization.json').read_text(encoding='utf-8'))
            self.assertEqual(result['status'],'selected')
            self.assertTrue((out/'member-metrics.json').is_file())
            self.assertIn('Normal primary and static standby',(out/'summary.md').read_text(encoding='utf-8'))


if __name__=='__main__':unittest.main()

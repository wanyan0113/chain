"""Identity, joint interventions and retained-work recovery contracts."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from task_flow.physical_identity import registry,validate,expand
from fdna.capability_state_bridge import draft,compile_states,validate_sidecar,model_template
from fdna.physical_migration import source_with_identity,migrate
from fdna.edge_analysis import analyze,Session
from fdna.edge_analysis_io import direct_jobs
from fdna.edge_analysis_verify import verify
from fdna.equipment_recovery import recover
from fdna.structure import digest

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'data/fdna/fifteen_capability_states'
def read(path):return json.loads(path.read_text(encoding='utf8'))
def approve(m):
    m=deepcopy(m);m['review_gate'].update(status='approved_assumption',reviewed_by='synthetic regression',note='Explicit re-review of physical capability identities and unchanged simulated dependencies')
    for s in m['states']:s.update(review_status='approved_assumption',review_note='Synthetic physical capability, independently reviewed identity')
    for r in m['reviews']:r.update(status='approved_assumption',rationale='Explicit simulated capability dependency under physical identity')
    return m
def fifteen():
    scene=read(ROOT/'formation_generator/selected_small_case/declared_work_inputs/scene.json')
    report=source_with_identity(read(BASE/'selected_plan.json'),scene)
    mapping=approve(draft(report,'fifteen-declared-work-scenario',physical_identity=True))
    bundle,config,comparison=migrate(read(BASE/'input.json'),read(BASE/'config.json'),report,mapping)
    return report,bundle,config,comparison


class PhysicalEquipmentTests(unittest.TestCase):
    def test_full_registry_formal_and_explicit_legacy_no_guesses(self):
        scene=read(ROOT/'formation_generator/selected_small_case/declared_work_inputs/scene.json')
        r=registry(scene);self.assertEqual((len(r['role_to_physical']),len(r['equipment'])),(22,15))
        self.assertEqual(expand(r,'physical-201'),['A68','D101']);validate(r,scene)
        bad=deepcopy(scene);bad['artifacts'][0]['attributes'].pop('physical_id')
        with self.assertRaisesRegex(ValueError,'缺失物理ID'):registry(bad)
        legacy=registry(bad,mode='legacy_isolated');alias=bad['artifacts'][0]['id']
        with self.assertRaisesRegex(ValueError,'未声明'):expand(legacy,legacy['role_to_physical'][alias])
        bad=deepcopy(scene);bad['artifacts'].append(deepcopy(bad['artifacts'][0]))
        with self.assertRaisesRegex(ValueError,'重复'):registry(bad)
        tamper=deepcopy(r);tamper['equipment']['physical-201']['role_ids'].append('dangling');tamper['identity_sha256']=digest({k:v for k,v in tamper.items() if k!='identity_sha256'})
        with self.assertRaises(ValueError):validate(tamper)

    def test_physical_migration_preserves_single_ability_and_joint_recomputes(self):
        report,bundle,cfg,comparison=fifteen();original=read(BASE/'input.json')
        self.assertEqual((comparison['new_node_count'],comparison['new_edge_count']),(9,6))
        self.assertNotIn('physical_identity',read(BASE/'selected_plan.json'))
        result=analyze(direct_jobs(bundle),cfg);audit=verify(result);job=result['jobs'][0];equipment=job['equipment_analysis']
        self.assertEqual(audit['equipment_analysis'][0]['status'],'passed');self.assertEqual(len(equipment['equipment']),7)
        self.assertAlmostEqual(next(r['mean_loss'] for r in equipment['rankings'] if r['id']=='physical-201' and r['fraction']==0),.2733333333333333)
        old=analyze(direct_jobs(original),read(BASE/'config.json'))
        names=comparison['old_to_new']
        for r in old['jobs'][0]['nodes_analysis']['rankings']:
            new=next(v for v in job['nodes_analysis']['rankings'] if v['id']==names[r['id']] and v['fraction']==r['fraction'])
            self.assertAlmostEqual(r['mean_loss'],new['mean_loss'])
        d=next(n for n,s in bundle['mapping']['capability_instances'].items() if 'D101' in s['source_aliases'])
        self.assertAlmostEqual(next(r['mean_loss'] for r in job['nodes_analysis']['rankings'] if r['id']==d and r['fraction']==0),.14)
        group=next(r for r in equipment['structure'] if r['id']=='physical-201')
        self.assertAlmostEqual(group['score'],1/3);self.assertAlmostEqual(group['deletion_loss'],1/3)
        for r in equipment['records']:
            if r['fraction']==1:self.assertAlmostEqual(r['loss'],0)
            if r['id']=='physical-201' and r['fraction']==0:self.assertTrue(all(r['values'][n]==0 for n in r['nodes']))
        tamper=deepcopy(result);tamper['jobs'][0]['equipment_analysis']['structure'][0]['score']+=1
        tamper['result_sha256']=digest({k:v for k,v in tamper.items() if k!='result_sha256'})
        with self.assertRaises(ValueError):verify(tamper)

    def test_same_capability_aliases_merge_and_different_devices_do_not(self):
        from tests.test_capability_state_bridge import source
        report=source();aliases=['O1','O2','O3','C_shared','F1','F2','F3']
        scene=dict(artifacts=[dict(id=a,attributes=dict(physical_id='observe-device' if a in ('O1','O2') else a)) for a in aliases])
        report=source_with_identity(report,scene);m=approve(draft(report,'s',physical_identity=True));network,side=compile_states(report,m)
        observations=[s for s in side['capability_instances'].values() if s['physical_id']=='observe-device']
        self.assertEqual(len(observations),1);self.assertEqual(observations[0]['source_aliases'],['O1','O2'])
        self.assertEqual(len(network['nodes']),6);self.assertEqual(len(network['edges']),5)
        self.assertEqual(len(observations[0]['task_references']),2)
        validate_sidecar(model_template(network,side),side)
        observations[0]['source_aliases']=[]
        with self.assertRaises(ValueError):validate_sidecar(model_template(network,side),side)

    def test_shared_partial_clamp_uses_each_tasks_asymmetric_baseline(self):
        folder=ROOT/'data/fdna/member_capability_states';original=read(folder/'input.json');old_side=original['mapping']
        from tests.test_capability_state_bridge import source
        report=source();aliases=sorted({s['subject'] for s in old_side['capability_instances'].values()})
        report=source_with_identity(report,dict(artifacts=[dict(id=a,attributes=dict(physical_id=a)) for a in aliases]))
        mapping=approve(draft(report,old_side['scenario'],physical_identity=True))
        bundle,cfg,_=migrate(original,read(folder/'config.json'),report,mapping)
        roots=cfg['path_sources'];bundle['scenarios']=[dict(id='asymmetric',basis='regression',node_values=dict(zip(roots,[10.,50.,90.])))]
        cfg['retained_fractions']=[1.,.5,0.];cfg['primary_fraction']=0.
        cfg['route_analysis']=dict(edge_probabilities=[dict(feeder=e['feeder'],receiver=e['receiver'],probability=.8) for e in bundle['model']['edges']],probability_basis='explicit independent simulated relation events')
        result=analyze(direct_jobs(bundle),cfg);verify(result)
        row=next(r for r in result['jobs'][0]['equipment_analysis']['records'] if r['id']=='C_shared' and r['fraction']==.5)
        clamps=[next(iter(v.values())) for v in row['task_clamps'].values()]
        self.assertEqual(len(set(clamps)),3)
        for c,vs in row['task_clamps'].items():
            for n,v in vs.items():self.assertAlmostEqual(v,row['task_baseline_values'][c][n]*.5)

    def test_joint_order_invariance_missing_baseline_and_pending_reviews(self):
        report,bundle,cfg,_=fifteen()
        from fdna.task_conditioned import evaluate_job
        job=direct_jobs(bundle)[0];Session(job,cfg,dict(evaluations=0))
        nodes=[n for n,s in bundle['mapping']['capability_instances'].items() if s['physical_id']=='physical-201']
        a=evaluate_job(job,job['scenarios'][0],fractions=dict.fromkeys(nodes,.5))
        b=evaluate_job(job,job['scenarios'][0],fractions=dict.fromkeys(reversed(nodes),.5))
        self.assertEqual(a,b)
        pending=draft(report,'fifteen-declared-work-scenario',physical_identity=True)
        with self.assertRaisesRegex(ValueError,'尚未确认'):compile_states(report,pending)
        bundle['scenarios'][0]['node_values'][cfg['path_sources'][0]]=None
        result=analyze(direct_jobs(bundle),cfg);verify(result)
        self.assertNotIn(bundle['scenarios'][0]['id'],result['jobs'][0]['equipment_analysis']['common_baselines'])

    def test_recovery_bridge_reuses_engine_and_blocks_unreviewed_fdna(self):
        import tests.test_primary_standby as fixture
        from tests.test_failure_recovery import policy
        with patch('task_flow.team_optimization_verify.verify_team_optimization',return_value=fixture.CHECK):
            source,names=fixture.primary_source()
            for a in source['input_snapshot']['scene']['artifacts']:a.setdefault('attributes',{}).setdefault('physical_id','physical-'+a['id'])
            normal=fixture.optimize(source)
            identity=registry(normal['search_scene']);physical=identity['role_to_physical'][names['y']]
            from fdna.capability_state_bridge import node_id
            instances={}
            for cid in normal['selected_candidate_ids']:
                for step in normal['source_report']['candidates'][cid]['plan']['steps']:
                    alias=step['members'][0];p=identity['role_to_physical'][alias]
                    for cap in step['required_capabilities']:
                        n=node_id('recovery-test',p,cap)
                        instances[n]=dict(physical_id=p,capability=cap,source_aliases=[alias])
            side=dict(physical_identity=identity,upstream_normal_report_sha256=digest(normal),scenario='recovery-test',
                scope_chain_ids=normal['selected_candidate_ids'],capability_instances=instances)
            request=dict(physical_id=physical,observed_at_s=2.2,source_refs=['synthetic event'],task_weights={t['id']:1/len(normal['search_scene']['tasks']) for t in normal['search_scene']['tasks']})
            result,recovery=recover(normal,side,request,policy())
            self.assertEqual(result['verification']['status'],'passed');self.assertEqual(result['affected_capabilities'],sorted(n for n,s in instances.items() if s['physical_id']==physical))
            self.assertTrue(result['fixed_at_same_event']['unable_to_complete_tasks'])
            self.assertEqual(result['recovered_capabilities']['fdna_status'],'blocked_pending_dependencies_metrics_parameters_and_baselines')
            self.assertTrue(any(s['retained'] for t in recovery['ranked_plans'][0]['network']['tasks'].values() for s in t['stages']))
            request['observed_at_s']=4
            late,_=recover(normal,side,request,policy());self.assertEqual(late['recovery_status'],'unaffected')
            self.assertEqual(late['fixed_at_same_event']['unable_to_complete_tasks'],[])


if __name__=='__main__':unittest.main()

"""Real physical-to-scored selection plus cached probes of a verified boundary."""
from copy import deepcopy
import math
import unittest
from unittest.mock import patch

from design.vocabulary import KW,ARTIFACT_TYPES
from fdna.structure import digest
from task_flow.physical_optimization import run,verify,quality_registry,selection_details
from task_flow.physical_chains import run as run_chains
from task_flow.physical_candidates import candidate_id
from task_flow.team_feasibility import run_teams
from task_flow.team_optimization import run_team_optimization
from task_flow.team_optimization_verify import verify_team_optimization,_feasible
from workflow_tools.physical_optimization_demo import inputs


class PhysicalOptimizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload=inputs();cls.result=run(cls.payload);cls.audit=verify(cls.result)
        cls.source=cls.result['source_report'];cls.optimized=cls.result['optimization_report']

    def patches(self):
        # Unit probes reuse the independently checked HermiT source above;
        # arithmetic, independent exhaustive reference and quality gates still run.
        return [patch('task_flow.physical_optimization.verify_chains',return_value=deepcopy(self.result['source_verification'])),
                patch('task_flow.team_optimization.verify_teams',return_value=deepcopy(self.optimized['source_verification'])),
                patch('task_flow.team_optimization_verify.verify_teams',return_value=deepcopy(self.optimized['source_verification']))]

    def cached(self,payload):
        a,b,c=self.patches()
        with a,b,c:return run(payload,source_report=self.source)

    def audit_cached(self,result):
        a,b,c=self.patches()
        with a,b,c:return verify(result)

    def test_actual_end_to_end_joint_optimum_and_proof_scope(self):
        r=self.result;o=self.optimized
        self.assertEqual(r['status'],'selected');self.assertEqual(r['optimality'],'candidate_set_optimum')
        self.assertEqual(r['global_optimality'],'not_proven');self.assertEqual(len(o['source_report']['candidates']),16)
        self.assertEqual(self.audit['optimization']['reference_combinations'],64)
        self.assertEqual(self.audit['optimization']['reference_feasible'],4)
        self.assertTrue(self.audit['optimization']['optimality_verified'])
        self.assertAlmostEqual(o['network']['score'],.5)
        self.assertEqual(self.payload,inputs())

    def test_individual_best_is_not_a_feasible_joint_answer(self):
        comparison=self.result['individual_comparison']
        self.assertFalse(comparison['jointly_feasible'])
        self.assertTrue(all(r['score']==1 and r['tied_top_count']==1 for r in comparison['individual_first_choices']))
        self.assertTrue(any(r['code']=='PHYSICAL_CAPACITY' for r in comparison['conflicts']))
        self.assertTrue(self.result['selected_physical_assignments']['equipment'])

    def test_frozen_full_pools_and_manual_metric_arithmetic(self):
        o=self.optimized;source=o['source_report'];owners=self.source['identity_trace']['role_to_physical']
        for pool in o['evaluation']['pools']:
            self.assertEqual(len(pool['candidate_ids']),8)
            self.assertEqual(pool['extrema']['cost'],dict(min=3,max=6))
            self.assertAlmostEqual(pool['extrema']['time']['min'],3.3)
            self.assertAlmostEqual(pool['extrema']['time']['max'],4.8)
            for cid in pool['candidate_ids']:
                chain=source['candidates'][cid];physical=[owners[s['members'][0]] for s in chain['plan']['steps']]
                expected=math.prod(.85 if p in ('equipment-multi-backup','equipment-act-backup') else .95 for p in physical)
                self.assertAlmostEqual(o['raw_metrics'][cid]['metrics']['accuracy'],expected)
                self.assertAlmostEqual(o['raw_metrics'][cid]['metrics']['cost'],sum(2 if p in ('equipment-multi-backup','equipment-act-backup') else 1 for p in physical))
                normalized={}
                for key,bound in pool['extrema'].items():
                    v=o['raw_metrics'][cid]['metrics'][key]
                    normalized[key]=.5 if bound['min']==bound['max'] else ((v-bound['min']) if key=='accuracy' else (bound['max']-v))/(bound['max']-bound['min'])
                for key,value in normalized.items():self.assertAlmostEqual(value,o['evaluation']['candidates'][cid]['normalized'][key],places=12)
                self.assertAlmostEqual(o['evaluation']['candidates'][cid]['score'],sum(self.payload['weights'][k]*v for k,v in normalized.items()))

    def test_independent_reference_catches_cross_role_physical_capacity(self):
        source=self.optimized['source_report'];owners=self.source['identity_trace']['role_to_physical']
        wanted={'task-A':('equipment-multi','equipment-multi-backup','equipment-act'),
                'task-B':('equipment-multi-backup','equipment-multi','equipment-act-backup')}
        ids=[next(n for n,c in source['candidates'].items() if c['task']==task and tuple(owners[s['members'][0]] for s in c['plan']['steps'])==pattern) for task,pattern in wanted.items()]
        self.assertFalse(_feasible(ids,source))
        legacy=deepcopy(source);legacy['input_snapshot']['scene']['policies'].pop('physical_resource_mode')
        self.assertTrue(_feasible(ids,legacy))

    def test_independent_reference_shares_stock_across_roles(self):
        artifacts=[dict(id=n,attributes=dict(physical_id='one-device'),capacity=1,consumable=True,inventory=1,cooldown_s=0) for n in ('observer','decider')]
        source=dict(input_snapshot=dict(scene=dict(artifacts=artifacts,policies=dict(physical_resource_mode='shared_equipment_v1')),config=dict(execution={})),
            candidates=dict(chain=dict(task='task-A',plan=dict(resource_usage=[dict(artifact=n,capacity=1,inventory=1,start_s=i*2,end_s=i*2+1) for i,n in enumerate(('observer','decider'))]))))
        self.assertFalse(_feasible(['chain'],source))
        source['input_snapshot']['scene']['policies'].pop('physical_resource_mode');self.assertTrue(_feasible(['chain'],source))

    def explicit_policy(self):
        q=deepcopy(self.payload['quality_policy']);q.update(mode='explicit_stage_quality',definition='Explicit synthetic output-quality rubric, not inferred from role or member count.')
        profiles=[]
        for p,activity,cap,value in [('equipment-multi','observe',str(KW.AirInsightCapability),.95),('equipment-multi','decide',str(KW.RapidResponseCoordinationCapability),.95),
            ('equipment-multi-backup','observe',str(KW.AirInsightCapability),.85),('equipment-multi-backup','decide',str(KW.RapidResponseCoordinationCapability),.85),
            ('equipment-act','act',str(KW.ShortRangeManifestationCapability),.95),('equipment-act-backup','act',str(KW.ShortRangeManifestationCapability),.85)]:
            profiles.append(dict(task='*',activity=activity,physical_members=[p],physical_hub=p,physical_assignments={cap:p},capabilities=[cap],value=value,origin='synthetic_assumption',source_refs=['explicit-unit-rubric']))
        q['profiles']=profiles;return q

    def test_explicit_quality_agrees_and_missing_quality_keeps_full_pool(self):
        p=deepcopy(self.payload);p['quality_policy']=self.explicit_policy();result=self.cached(p)
        self.assertEqual(result['status'],'selected');self.assertEqual(self.audit_cached(result)['status'],'passed')
        self.assertEqual(result['optimization_report']['raw_metrics'],self.optimized['raw_metrics'])
        p['quality_policy']['profiles']=[];blocked=self.cached(p)
        self.assertEqual(blocked['status'],'blocked');self.assertEqual(blocked['optimality'],'not_run')
        self.assertEqual(len(blocked['optimization_report']['source_report']['candidates']),16)
        self.assertNotIn('evaluation',blocked['optimization_report']);self.assertTrue(blocked['quality_diagnostics'])

    def test_ambiguous_quality_is_not_silently_chosen(self):
        p=deepcopy(self.payload);p['quality_policy']=self.explicit_policy()
        p['quality_policy']['profiles'].append(deepcopy(p['quality_policy']['profiles'][0]));p['quality_policy']['profiles'][-1]['value']=.1
        result=self.cached(p);self.assertEqual(result['status'],'blocked')
        self.assertTrue(any(d['reason']=='ambiguous_explicit_stage_quality' for d in result['quality_diagnostics']))

    def test_missing_member_accuracy_is_pending_not_zero(self):
        source=deepcopy(self.optimized['source_report'])
        for m in source['input_snapshot']['config']['execution']['member_metrics']:
            if m['artifact']==candidate_id('equipment-multi','coordination'):m.pop('accuracy')
        registry,diagnostics=quality_registry(source,self.payload['quality_policy'])
        self.assertTrue(any(d['reason']=='missing_member_activity_accuracy' for d in diagnostics))
        self.assertTrue(any(r['quality']['value'] is None for r in registry['records']))

    def test_group_quality_is_never_automatically_multiplied(self):
        # Guard-only synthetic stage; it is not claimed as a verified chain.
        source=deepcopy(self.optimized['source_report']);chain=next(iter(source['candidates'].values()))
        stage=chain['plan']['steps'][1];other=candidate_id('equipment-multi-backup' if stage['members'][0]==candidate_id('equipment-multi','coordination') else 'equipment-multi','coordination')
        stage['members'].append(other)
        registry,diagnostics=quality_registry(source,self.payload['quality_policy'])
        self.assertTrue(any(r['reason']=='multi_member_stage_requires_explicit_group_quality' for r in diagnostics))
        self.assertTrue(any(r['quality']['value'] is None for r in registry['records'] if len(r['members'])>1))

    def test_stale_source_and_missing_context_do_not_produce_scores(self):
        payload=deepcopy(self.payload);payload['chain_input']['task_starts']['task-B']=1.
        with self.assertRaisesRegex(ValueError,'不一致'):self.cached(payload)
        payload=deepcopy(self.payload);payload['quality_policy']['definition']=''
        blocked=self.cached(payload);self.assertEqual(blocked['status'],'blocked');self.assertNotIn('evaluation',blocked['optimization_report'])

    def test_source_missing_execution_inputs_stays_blocked(self):
        payload=deepcopy(self.payload)
        payload['chain_input']['config']['execution']['member_metrics']=[m for m in payload['chain_input']['config']['execution']['member_metrics'] if m['activity']!='decide']
        result=run(payload);self.assertEqual(result['status'],'blocked_source');self.assertIsNone(result['optimization_report'])
        self.assertEqual(verify(result)['status'],'passed')

    def test_weight_changes_do_not_refreeze_or_drop_chains(self):
        p=deepcopy(self.payload);p['weights']=dict(time=1.,accuracy=0.,cost=0.)
        changed=self.cached(p);self.assertEqual(self.audit_cached(changed)['status'],'passed')
        self.assertEqual(changed['optimization_report']['evaluation']['pools'],self.optimized['evaluation']['pools'])
        self.assertEqual(changed['optimization_report']['raw_metrics'],self.optimized['raw_metrics'])
        self.assertTrue(any(changed['optimization_report']['evaluation']['candidates'][n]['score']!=v['score'] for n,v in self.optimized['evaluation']['candidates'].items()))

    def test_budget_and_reference_limits_preserve_proof_boundaries(self):
        p=deepcopy(self.payload);p['max_network_nodes']=1;result=self.cached(p)
        self.assertEqual(result['optimality'],'not_proven');self.assertFalse(result['optimization_verification']['optimality_verified'])
        self.assertEqual(self.audit_cached(result)['status'],'passed')
        p=deepcopy(self.payload);p['max_reference_combinations']=1;result=self.cached(p)
        self.assertEqual(result['optimality'],'candidate_set_optimum');self.assertFalse(result['optimization_verification']['reference_complete'])
        self.assertFalse(result['optimization_verification']['optimality_verified'])

    def test_rehashed_score_and_quality_tampering_rejected(self):
        r=deepcopy(self.result);r['optimization_report']['network']['score']+=.1
        r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaises(ValueError):self.audit_cached(r)
        r=deepcopy(self.result);r['registry']['records'][0]['quality']['value']=.1
        r['result_sha256']=digest({k:v for k,v in r.items() if k!='result_sha256'})
        with self.assertRaises(ValueError):self.audit_cached(r)

    def test_manual_role_input_matches_metrics_scores_and_best_value(self):
        compiled=deepcopy(self.source['compiled_input']);raw={e['id']:e for e in self.payload['chain_input']['physical_input']['equipment']}
        spec=[('equipment-multi','insight',str(KW.AirInsightCapability)),('equipment-multi','coordination',str(KW.RapidResponseCoordinationCapability)),
            ('equipment-multi-backup','insight',str(KW.AirInsightCapability)),('equipment-multi-backup','coordination',str(KW.RapidResponseCoordinationCapability)),
            ('equipment-act','manifestation',str(KW.ShortRangeManifestationCapability)),('equipment-act-backup','manifestation',str(KW.ShortRangeManifestationCapability))]
        names={candidate_id(p,role):'manual-'+str(i) for i,(p,role,cap) in enumerate(spec)}
        def rename(v):
            if isinstance(v,str):return names.get(v,v)
            if isinstance(v,list):return [rename(x) for x in v]
            if isinstance(v,dict):return {names.get(k,k):rename(x) for k,x in v.items()}
            return v
        compiled=rename(compiled);compiled['scene']['artifacts']=[];compiled['scene']['ontology_relations']=[]
        for i,(p,role,cap) in enumerate(spec):
            device=raw[p];alias='manual-'+str(i)
            compiled['scene']['artifacts'].append(dict(id=alias,role=role,ontology_types=[str(ARTIFACT_TYPES[role])],attributes={**deepcopy(device['attributes']),'physical_id':p,'physical_proven_capabilities':[cap]},metrics=None,
                **{k:device[k] for k in ('available','capacity','consumable','inventory','cooldown_s','source_refs','blocking_issue_ids')}))
            compiled['scene']['ontology_relations'].append(dict(subject=dict(kind='artifact',id=alias),predicate=str(KW.hasCapability),object=dict(kind='capability',id=cap),source_refs=device['source_refs'],blocking_issue_ids=[]))
        manual_source=run_teams(**compiled);registry,_=quality_registry(manual_source,self.payload['quality_policy'])
        manual=run_team_optimization(manual_source,registry,weights=self.payload['weights'],max_network_nodes=10000)
        audit=verify_team_optimization(manual);self.assertEqual(audit['status'],'passed');self.assertTrue(audit['optimality_verified'])
        self.assertEqual(manual['network']['score'],self.optimized['network']['score'])
        def values(o):
            owners={a['id']:a['attributes']['physical_id'] for a in o['source_report']['input_snapshot']['scene']['artifacts']}
            return sorted((c['task'],tuple((s['activity'],tuple(owners[n] for n in s['members'])) for s in c['plan']['steps']),o['raw_metrics'][cid]['metrics']['time'],o['raw_metrics'][cid]['metrics']['accuracy'],o['raw_metrics'][cid]['metrics']['cost'],o['evaluation']['candidates'][cid]['score']) for cid,c in o['source_report']['candidates'].items())
        self.assertEqual(values(manual),values(self.optimized))


if __name__=='__main__':unittest.main()

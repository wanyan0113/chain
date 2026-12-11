"""Real end-to-end feasibility plus independent physical-resource counterexamples."""
from copy import deepcopy
import unittest

from design.plans import resource_conflicts,communication_resources
from fdna.structure import digest
from task_flow.physical_candidates import candidate_id
from task_flow.physical_chains import compile_input,run,verify,resource_audit
from task_flow.team_feasibility import run_teams
from task_flow.team_verify import verify_teams
from workflow_tools.physical_chains_demo import inputs


class PhysicalChainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=inputs();cls.result=run(cls.raw);cls.compiled=cls.result['compiled_input']
        cls.audit=verify(cls.result)

    def test_actual_owl_business_screening_planning_and_unscored_chains(self):
        self.assertEqual(self.audit['status'],'passed');team=self.result['team_report']
        self.assertEqual(self.result['status'],'feasible_networks')
        self.assertEqual((len(team['candidates']),len(team['feasible_networks'])),(2,1))
        for chain in team['candidates'].values():
            self.assertEqual([s['activity'] for s in chain['plan']['steps']],['observe','decide','act'])
            self.assertIsNone(chain['score']);self.assertIsNone(chain['metrics'])
        self.assertEqual(self.result['evaluation'],self.result['optimality']);self.assertEqual(self.result['optimality'],'not_run')
        self.assertEqual(self.raw,inputs())

    def test_internal_positive_latency_counts_equipment_once(self):
        team=self.result['team_report'];scene=self.compiled['scene'];owner={a['id']:a['attributes']['physical_id'] for a in scene['artifacts']}
        for chain in team['candidates'].values():
            self.assertAlmostEqual(chain['end_s']-chain['start_s'],3.3)
            own=chain['execution']['messages'][0]
            self.assertEqual(owner[own['from_member']],owner[own['to_member']])
            self.assertAlmostEqual(own['end_s']-own['start_s'],.2)
            reservations=[u for u in chain['plan']['resource_usage'] if u['start_s']==own['start_s'] and u['end_s']==own['end_s']]
            self.assertEqual(len(reservations),1)
        self.assertEqual(resource_audit(team)['status'],'passed')

    def test_local_handoff_requires_explicit_metric_new_mode_only(self):
        from task_flow.team_execution import edge
        execution=deepcopy(self.compiled['config']['execution']);alias=candidate_id('equipment-multi','insight')
        execution['local_handoffs']=[]
        self.assertEqual(edge(alias,alias,'communication',{},'directed',execution)[:2],('unknown','UNKNOWN_LOCAL_HANDOFF'))
        execution.pop('local_handoffs')
        self.assertEqual(edge(alias,alias,'communication',{},'directed',execution)[0],'pass')

    def test_new_mode_does_not_fall_back_to_default_route_latency(self):
        from task_flow.team_execution import edge
        execution=deepcopy(self.compiled['config']['execution']);execution['routing']['routes']=[]
        links={(e['from'],e['to']):e for e in self.compiled['scene']['links']}
        a=candidate_id('equipment-multi','coordination');b=candidate_id('equipment-act','manifestation')
        self.assertEqual(edge(a,b,'communication',links,'directed',execution)[:2],('unknown','UNKNOWN_ROUTE'))
        execution.pop('declared_routes_only')
        self.assertEqual(edge(a,b,'communication',links,'directed',execution)[0],'pass')

    def test_role_view_keeps_physical_proof_and_unassigned_owl_facts(self):
        from design.vocabulary import KW
        from design.owl_scene import scene_uri
        observer=candidate_id('equipment-multi','insight');cap=str(KW.RapidResponseCoordinationCapability)
        for analysis in self.result['team_report']['analyses']:
            inference=analysis['ontology_inference']['relations']
            self.assertNotIn(cap,inference['capabilities'][observer])
            self.assertIn([str(scene_uri('artifact',observer)),str(KW.hasCapability),cap],list(map(list,analysis['owl_reasoning']['facts'])))
            self.assertTrue(any(r['subject']['id']==observer and r['object']['id']==cap for r in inference['unassigned_owl_capability_facts']))

    def test_explicit_manual_role_input_produces_same_physical_chains(self):
        # Independent known specification: three roles, two physical devices.
        compiled=deepcopy(self.compiled);scene=compiled['scene']
        names={candidate_id('equipment-multi','insight'):'manual-observe',candidate_id('equipment-multi','coordination'):'manual-decide',candidate_id('equipment-act','manifestation'):'manual-act'}
        def rename(v):
            if isinstance(v,str):return names.get(v,v)
            if isinstance(v,list):return [rename(x) for x in v]
            if isinstance(v,dict):return {names.get(k,k):rename(x) for k,x in v.items()}
            return v
        compiled=rename(compiled)
        from design.vocabulary import KW,ARTIFACT_TYPES
        physical={e['id']:e for e in self.raw['physical_input']['equipment']}
        manual_spec=[('manual-observe','equipment-multi','insight',str(KW.AirInsightCapability)),
                     ('manual-decide','equipment-multi','coordination',str(KW.RapidResponseCoordinationCapability)),
                     ('manual-act','equipment-act','manifestation',str(KW.ShortRangeManifestationCapability))]
        # Build equipment roles from the hand specification, not adapter entries.
        compiled['scene']['artifacts']=[];compiled['scene']['ontology_relations']=[]
        for alias,p,role,cap in manual_spec:
            source=physical[p]
            compiled['scene']['artifacts'].append(dict(id=alias,role=role,ontology_types=[str(ARTIFACT_TYPES[role])],
                attributes={**deepcopy(source['attributes']),'physical_id':p,'physical_proven_capabilities':[cap]},metrics=None,
                **{k:source[k] for k in ('available','capacity','consumable','inventory','cooldown_s','source_refs','blocking_issue_ids')}))
            compiled['scene']['ontology_relations'].append(dict(subject=dict(kind='artifact',id=alias),predicate=str(KW.hasCapability),
                object=dict(kind='capability',id=cap),source_refs=self.raw['source_refs'],blocking_issue_ids=[]))
        manual=run_teams(**compiled);self.assertEqual(verify_teams(manual)['status'],'passed')
        def shape(team):
            owners={a['id']:a['attributes']['physical_id'] for a in team['input_snapshot']['scene']['artifacts']}
            return sorted((c['task'],tuple((s['activity'],tuple(owners[m] for m in s['members'])) for s in c['plan']['steps']),
                           c['start_s'],c['end_s']) for c in team['candidates'].values())
        self.assertEqual(shape(manual),shape(self.result['team_report']))
        self.assertEqual(len(manual['feasible_networks']),1)

    def test_simultaneous_tasks_share_physical_capacity(self):
        compiled=deepcopy(self.compiled)
        for t in compiled['scene']['tasks']:t['start_s']=0.
        team=run_teams(**compiled)
        self.assertEqual(len(team['candidates']),2);self.assertEqual(team['feasible_networks'],[])
        self.assertTrue(any(e['code']=='PHYSICAL_CAPACITY' for r in team['network_rejections'] for e in r['conflicts']))

    def test_shared_inventory_rejects_one_chain_across_two_roles(self):
        compiled=deepcopy(self.compiled)
        for a in compiled['scene']['artifacts']:
            if a['attributes']['physical_id']=='equipment-multi':a.update(consumable=True,inventory=1)
        team=run_teams(**compiled)
        self.assertFalse(team['candidates'])
        self.assertTrue(any(e['code']=='PHYSICAL_INVENTORY' for r in team['physical_resource_rejections'] for e in r['conflicts']))
        self.assertEqual(resource_audit(team)['status'],'passed')

    def test_role_aliases_do_not_double_stock_legacy_mode_unchanged(self):
        scene=deepcopy(self.compiled['scene']);names=[a['id'] for a in scene['artifacts'] if a['attributes']['physical_id']=='equipment-multi']
        for a in scene['artifacts']:
            if a['id'] in names:a.update(consumable=True,inventory=1)
        chain=dict(plan=dict(resource_usage=[dict(artifact=n,capacity=1,inventory=1,start_s=i*2,end_s=i*2+1) for i,n in enumerate(names)]))
        self.assertIn(dict(code='PHYSICAL_INVENTORY',resource='equipment-multi'),resource_conflicts([chain],scene))
        scene['policies'].pop('physical_resource_mode')
        self.assertEqual(resource_conflicts([chain],scene),[])

    def test_shared_cooldown_and_resource_definition_conflict(self):
        scene=deepcopy(self.compiled['scene']);names=[a['id'] for a in scene['artifacts'] if a['attributes']['physical_id']=='equipment-multi']
        for a in scene['artifacts']:
            if a['id'] in names:a['cooldown_s']=.5
        def uses(start):return [dict(plan=dict(resource_usage=[dict(artifact=names[0],capacity=1,inventory=0,start_s=0,end_s=1.5),dict(artifact=names[1],capacity=1,inventory=0,start_s=start,end_s=start+1.5)]))]
        self.assertTrue(any(e['code']=='PHYSICAL_CAPACITY' for e in resource_conflicts(uses(1.2),scene)))
        self.assertEqual(resource_conflicts(uses(1.5),scene),[])
        next(a for a in scene['artifacts'] if a['id']==names[0])['capacity']=2
        with self.assertRaisesRegex(ValueError,'冲突'):resource_conflicts([],scene)

    def test_missing_level_remains_unknown_in_original_screening(self):
        compiled=deepcopy(self.compiled)
        for a in compiled['scene']['artifacts']:a['attributes'].pop('level_decide',None)
        team=run_teams(**compiled);self.assertFalse(team['candidates']);self.assertFalse(team['candidate_search_complete'])
        self.assertTrue(any(r['level_check']=='unknown' for a in team['analyses'] for s in a['stages'] if s['step']['activity']=='decide' for r in s['contributions']))

    def test_missing_metric_blocks_without_inventing_default(self):
        raw=inputs();raw['config']['execution']['member_metrics']=[r for r in raw['config']['execution']['member_metrics'] if r['activity']!='decide']
        result=run(raw)
        self.assertEqual(result['status'],'blocked_missing_execution_inputs');self.assertIsNone(result['team_report'])
        self.assertTrue(result['identity_trace']['diagnostics']);self.assertEqual(verify(result)['status'],'passed')

    def test_failed_control_and_unknown_communication_are_not_routes(self):
        for missing in (False,True):
            raw=inputs()
            if missing:raw['physical_links']=[r for r in raw['physical_links'] if r['from']==r['to']]
            else:raw['physical_links'][-1]['controls']=False
            result=run(raw);team=result['team_report'];self.assertFalse(team['candidates'])
            if missing:self.assertFalse(team['candidate_search_complete'])
            else:self.assertTrue(any('NO_CONTROL' in key for a in team['analyses'] for key in a['rejected_chains']))

    def test_rehashed_identity_or_metric_tampering_rejected(self):
        result=deepcopy(self.result);result['compiled_input']['scene']['artifacts'][0]['attributes']['physical_id']='fake-equipment'
        result['result_sha256']=digest({k:v for k,v in result.items() if k!='result_sha256'})
        with self.assertRaises(ValueError):verify(result)


if __name__=='__main__':unittest.main()

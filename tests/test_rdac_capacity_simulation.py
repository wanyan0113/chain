"""Synthetic RDAC concurrency experiments; no production data and no mocks.

Exercise actual native generation, materialization, verification and joint search.
An analytical five-work timeline is the independent oracle. OWL inference and
the formal time/accuracy/cost evaluator are outside this capacity experiment.
"""
from copy import deepcopy
from itertools import product
import hashlib
import json
import os
from pathlib import Path
import random
import unittest
import zipfile

from design.engine import validate_document
from design.plans import resource_conflicts
from task_flow.capacity_execution import conflicts as new_conflicts
from task_flow.capacity_reference import reference_evaluate
from task_flow.joint_network import optimize
from task_flow.team_execution import materialize, prepare_execution, verify_execution, execution_context
from task_flow.team_feasibility import Budget, generate_chains


ROLE_NAMES = {'R':'insight', 'D':'coordination', 'A':'manifestation', 'C':'coordination'}
ALIASES = {r:'sim-'+r for r in 'RDAC'}


def scenario(name, *, caps=None, total=8, shared=8, starts=(0,0), route='direct',
             cross_uid=False, cooldown=0, patterns=None):
    return dict(name=name, caps=caps or dict(R=2,D=3,A=2,C=2), total=total, shared=shared,
                starts=list(starts), route=route, cross_uid=cross_uid, cooldown=cooldown,
                patterns=patterns or [('DD' if route=='direct' else 'RR' if route=='relay' else 'ZZ')]*len(starts))


def fixtures(case, choices=False):
    owners={r:('sim-unit-'+r if case['cross_uid'] else 'sim-unit-1') for r in 'RDAC'}
    artifacts=[dict(id=ALIASES[r], role=ROLE_NAMES[r], available=True,
        attributes={'physical_id':owners[r], 'source_role':r}, metrics=None,
        capacity=case['total'], consumable=False, inventory=0,
        cooldown_s=case['cooldown']/1000, source_refs=['synthetic-rdac'], blocking_issue_ids=[])
        for r in 'RDAC']
    tasks=[dict(id=case['name']+'-task-'+str(i),target='sim-target-'+str(i),start_s=t/1000,
                attributes={},source_refs=['synthetic-rdac'],blocking_issue_ids=[])
           for i,t in enumerate(case['starts'])]
    resources,rules=[],[]
    for uid in sorted(set(owners.values())):
        roles=sorted(r for r in owners if owners[r]==uid)
        specs=[(uid+'/slots','work_slots',roles,case['total'])]
        specs += [(uid+'/role/'+r,'role',[r],case['caps'][r]) for r in roles]
        non_d=[r for r in roles if r!='D']
        if non_d:specs.append((uid+'/shared-RAC','shared_group',non_d,case['shared']))
        for rid,kind,selected,limit in specs:
            resources.append(dict(resource_id=rid,uid=uid,kind=kind,unit='slot',limit=limit,
                aggregation='count_distinct_work',policy_version='communication-endpoints-v1'))
            rules.append(dict(resource_id=rid,roles=selected,functions=['execute','send','receive','relay'],
                group_by='work',amount=1,cooldown_ms=case['cooldown']))
    scene=dict(format_version='1.0',scope='Explicit synthetic RDAC capacity experiment; not formal case data',
        tasks=tasks,artifacts=artifacts,contexts=[],task_rules=[],artifact_rules=[],resource_groups=[],dependencies=[],
        links=[dict(**{'from':ALIASES['D'],'to':ALIASES['A']},communicates=True,controls=True,
                    distance={'value':0,'unit':'declared-link'},max_distance={'value':1,'unit':'declared-link'},
                    source_refs=['synthetic-rdac'],blocking_issue_ids=[])],
        weights=dict(time=.3,accuracy=.3,cost=.4),
        policies=dict(equal_metric_score=.5,cost_unit='synthetic-credit',article_table10=False,
            physical_resource_mode='shared_equipment_v1',network_search_method='exhaustive',
            max_chain_combinations=10000,max_network_combinations=10000,max_network_search_nodes=10000,
            multi_role_capacity=dict(format_version='multi-role-capacity-1.0',
                occupancy_policy='communication-endpoints-v1',role_codes={ALIASES[r]:r for r in 'RDAC'},
                resources=resources,rules=rules)))
    path_direct=dict(via=[],latency_s=.5,source_refs=['synthetic-rdac'])
    path_relay=dict(via=[ALIASES['C']],source_refs=['synthetic-rdac'])
    path_zero=dict(via=[],latency_s=0,source_refs=['synthetic-rdac'])
    paths=[path_direct,path_relay] if choices else ([path_zero] if case['route']=='zero' else
          [path_direct] if case['route']=='direct' else [path_relay])
    config=dict(format_version='task-flow-team-config-1.0',max_members=1,
        internal_policy='member_to_hub_routes',control_policy='all_contributing_controllers_to_all_executors_direct',
        schedules={},budgets=dict(flows_per_task=10,flow_analyses=10,team_nodes=1000,plans_per_stage=100,
            chain_nodes=10000,chains_per_task=100,network_nodes=10000,networks=1000),
        execution=dict(format_version='team-execution-1.0',timing_policy='serial_member_timed',
            allow_adjacent_reuse=True,declared_routes_only=True,
            member_metrics=[dict(artifact=ALIASES[r],activity=a,duration_s=1,accuracy=.9,
                cost={'value':1,'unit':'synthetic-credit'},source_refs=['synthetic-rdac'])
                for r,a in [('R','observe'),('D','decide'),('A','act')]],
            fusion_metrics=[dict(activity=a,duration_s=0,cost={'value':0,'unit':'synthetic-credit'},
                source_refs=['synthetic-rdac']) for a in ['observe','decide','act']],
            relay_metrics=[dict(artifact=ALIASES['C'],duration_s=1,cost={'value':.1,'unit':'synthetic-credit'},
                source_refs=['synthetic-rdac'])],
            routing=dict(closed_world=True,direct_latency_s=.5,routes=[
                dict(**{'from':ALIASES['R'],'to':ALIASES['D']},paths=deepcopy(paths)),
                dict(**{'from':ALIASES['D'],'to':ALIASES['A']},paths=deepcopy(paths))]),
            source_refs=['synthetic-rdac']))
    template=dict(allow_nonadjacent_reuse=True,steps=[dict(id='s'+str(i+1),activity=a,role=ROLE_NAMES[r],
        capabilities=['urn:synthetic:'+r],min_level=0,**({'incoming_relation':rel} if rel else {}))
        for i,(r,a,rel) in enumerate([('R','observe',None),('D','decide','communication'),('A','act','control')])])
    steps=[dict(step_instance_id=s['id'],activity=s['activity'],role=s['role'],
        required_capabilities=s['capabilities'],min_level=0,members=[ALIASES[r]],hub=ALIASES[r],
        capability_assignments={s['capabilities'][0]:ALIASES[r]},internal_connections=[])
        for s,r in zip(template['steps'],'RDA')]
    validate_document(scene);prepare_execution(scene,config)
    return scene,config,template,steps


def raw_chain(case,index,pattern,scene,config,steps):
    task=scene['tasks'][index]
    options=config['execution']['routing']['routes']
    chosen=[[]]
    for i,char in enumerate(pattern):
        path=next(p for p in options[i]['paths'] if bool(p['via'])==(char=='R') and
                  (char!='Z' or p.get('latency_s')==0))
        chosen.append([deepcopy(path)])
    execution,usage=materialize(task,steps,chosen,scene,config,[None,'communication','control','directed'])
    return dict(id=task['id']+'-'+pattern,task=task['id'],candidate_id=task['id']+'-'+pattern,
        plan=dict(steps=deepcopy(steps),resource_usage=usage),execution=execution,
        start_s=task['start_s'],end_s=execution['schedule'][-1]['end_s'],
        metrics=dict(time=execution['elapsed_s'],accuracy=.9**3,cost=3+execution['relay_cost'],cost_unit='synthetic-credit'),
        score=pattern.count('R')/2)


def analytical_oracle(case, patterns=None, subset=None):
    """Five works with known 1s processing and 0/.5/1s handovers; no ledger reads."""
    patterns=patterns or case['patterns'];indices=list(range(len(patterns))) if subset is None else subset
    works=[]
    for index in indices:
        start=case['starts'][index];pat=patterns[index]
        first={'D':500,'R':1000,'Z':0}[pat[0]];second={'D':500,'R':1000,'Z':0}[pat[1]]
        t1=start+1000;t2=t1+first;t3=t2+1000;t4=t3+second;t5=t4+1000
        sequence=[(start,t1,{'R'}),(t1,t2,{'R','D'}|({'C'} if pat[0]=='R' else set())),
                  (t2,t3,{'D'}),(t3,t4,{'D','A'}|({'C'} if pat[1]=='R' else set())),(t4,t5,{'A'})]
        for action,(left,right,roles) in enumerate(sequence):
            if left==right:continue
            owners={('sim-unit-'+r if case['cross_uid'] else 'sim-unit-1') for r in roles}
            for uid in owners:
                actual={r for r in roles if ('sim-unit-'+r if case['cross_uid'] else 'sim-unit-1')==uid}
                works.append((index,action,uid,left,right+case['cooldown'],actual))
    peaks={};conflict_spans={}
    uids={('sim-unit-'+r if case['cross_uid'] else 'sim-unit-1') for r in 'RDAC'}
    for uid in sorted(uids):
        relevant=[w for w in works if w[2]==uid]
        points=sorted({t for w in relevant for t in [w[3],w[4]]})
        roles=[r for r in 'RDAC' if ('sim-unit-'+r if case['cross_uid'] else 'sim-unit-1')==uid]
        limits={'slots':case['total'],**{'role/'+r:case['caps'][r] for r in roles}}
        if set(roles)&{'R','A','C'}:limits['shared-RAC']=case['shared']
        for name,limit in limits.items():
            rid=uid+'/'+name;peak=0;bad=[]
            for left,right in zip(points,points[1:]):
                active=[w for w in relevant if w[3]<=left<w[4]]
                count=sum(1 for w in active if name=='slots' or
                    (name=='shared-RAC' and bool(w[5]&{'R','A','C'})) or
                    (name.startswith('role/') and name[5:] in w[5]))
                peak=max(peak,count)
                if count>limit:bad.append([left,right,count])
            peaks[rid]=peak
            if bad:conflict_spans[rid]=bad
    return dict(feasible=not conflict_spans,peaks=peaks,conflicts=conflict_spans)


def cases():
    result=[]
    for role in 'RDAC':
        for cap in [2,3,4]:
            for mode in (['relay'] if role=='C' else ['direct','relay']):
                for n in [cap,cap+1]:
                    limits=dict.fromkeys('RDAC',5);limits[role]=cap
                    result.append(scenario(f'{role}-{mode}-cap{cap}-load{n}',caps=limits,starts=[0]*n,route=mode))
    for cap in [2,4]:result.append(scenario(f'C-unused-direct-cap{cap}',caps=dict(R=4,D=4,A=4,C=cap),starts=[0]*3))
    for cap in [2,3]:
        result.append(scenario(f'shared-cap{cap}-load3',caps=dict.fromkeys('RDAC',4),shared=cap,starts=[0]*3))
        result.append(scenario(f'partner-cap{cap}-load3',caps=dict.fromkeys('RDAC',4),total=cap,starts=[0]*3))
    for cap in [1,2]:result.append(scenario(f'shared-R-A-stagger-cap{cap}',caps=dict.fromkeys('RDAC',3),shared=cap,starts=[0,2500]))
    result += [scenario('nonoverlap-boundary-reuse',starts=[0,4000]),scenario('zero-internal-handoff',route='zero'),
               scenario('cooldown-multicap-pass',caps=dict.fromkeys('RDAC',4),cooldown=200),
               scenario('cooldown-R-overload',caps=dict(R=2,D=4,A=4,C=4),cooldown=200)]
    for n in [2,3]:result.append(scenario(f'cross-UID-direct-load{n}',cross_uid=True,caps=dict.fromkeys('RDAC',2),starts=[0]*n))
    rng=random.Random(20261212)
    for i in range(100):
        count=rng.randint(1,4)
        result.append(scenario(f'seeded-{i:03}',caps={r:rng.randint(2,4) for r in 'RDAC'},
            total=rng.randint(2,8),shared=rng.randint(1,6),starts=[rng.choice([0,250,1000,4000]) for _ in range(count)],
            route='choices',cross_uid=bool(rng.getrandbits(1)),cooldown=rng.choice([0,200]),
            patterns=[''.join(rng.choice('DR') for _ in range(2)) for _ in range(count)]))
    return result


class RDACSimulationTests(unittest.TestCase):
    results=[];evidence=[]

    @classmethod
    def setUpClass(cls):
        cls.results=[];cls.evidence=[]

    def test_capacity_matrix_against_analytical_oracle(self):
        for case in cases():
            with self.subTest(case=case['name']):
                scene,config,template,steps=fixtures(case,choices=case['route']=='choices')
                chains=[raw_chain(case,i,pattern,scene,config,steps) for i,pattern in enumerate(case['patterns'])]
                expected=analytical_oracle(case)
                actual=not resource_conflicts(chains,scene)
                independent=not new_conflicts(chains,scene,reference=True)
                works=[w for c in chains for w in c['execution']['capacity_ledger']['works']]
                demands=[d for c in chains for d in c['execution']['capacity_ledger']['demands']]
                reference=reference_evaluate(scene['policies']['multi_role_capacity']['resources'],works,demands)
                peaks={r['resource_id']:int(r['peak']) for r in reference['resources']}
                row=dict(name=case['name'],expected_feasible=expected['feasible'],production_feasible=actual,
                         reference_feasible=independent,expected_peaks=expected['peaks'],actual_peaks=peaks,
                         expected_conflicts=expected['conflicts'],production_conflicts=resource_conflicts(chains,scene))
                row['passed']=False
                row['capacity_results_match_oracle']=actual==independent==expected['feasible'] and peaks==expected['peaks']
                self.results.append(row)
                self.evidence.append(dict(case=case,scene=scene,config=config,template=template,chains=chains,oracle=expected))
                self.assertEqual(actual,expected['feasible']);self.assertEqual(independent,expected['feasible'])
                self.assertEqual(peaks,expected['peaks'])
                possible=['DD','DR','RD','RR'] if case['route']=='choices' else [case['patterns'][0]]
                for i,task in enumerate(scene['tasks']):
                    allowed=sum(analytical_oracle(case,[p]*len(case['starts']),subset=[i])['feasible'] for p in possible)
                    pool,_=generate_chains(task,'synthetic-flow',template,[[s] for s in steps],scene,config,
                        dict(communication_model='directed',**execution_context(config)),Budget(config['budgets']),100)
                    self.assertEqual(len(pool),allowed)
                    for c in pool:verify_execution(c,task,template,scene,config,'directed')
                    row.setdefault('generated_candidates_per_task',[]).append(len(pool))
                row['native_generation_and_verification_passed']=True
                row['passed']=True

    def test_joint_choice_of_direct_or_relay_matches_exhaustive_oracle(self):
        case=scenario('joint-mixed-routes',caps=dict(R=3,D=3,A=3,C=2),shared=6,starts=[0,0,0],route='choices',patterns=['RR']*3)
        scene,config,template,steps=fixtures(case,choices=True)
        patterns=['DD','DR','RD','RR'];groups=[]
        for i,task in enumerate(scene['tasks']):
            pool,_=generate_chains(task,'synthetic-flow',template,[[s] for s in steps],scene,config,
                dict(communication_model='directed',**execution_context(config)),Budget(config['budgets']),100)
            self.assertEqual(len(pool),4)
            group=[]
            for chain in pool:
                p=''.join('R' if msg['route']['via'] else 'D' for msg in chain['execution']['messages'])
                verify_execution(chain,task,template,scene,config,'directed')
                chain.update(id=chain['candidate_id'],score=p.count('R')/2)
                group.append(chain)
            groups.append(group)
        best,stats=optimize(groups,scene,{'communication_model':'directed'})
        enumerated=[(sum(p.count('R')/2 for p in pp)/3,pp) for pp in product(patterns,repeat=3)
                    if analytical_oracle(case,list(pp))['feasible']]
        reference_best=max(score for score,_ in enumerated)
        self.assertIsNotNone(best);self.assertTrue(stats['search_complete'])
        self.assertEqual(stats['evaluated'],64);self.assertEqual(stats['feasible'],len(enumerated))
        self.assertAlmostEqual(reference_best,2/3);self.assertAlmostEqual(best[2],reference_best)
        chosen=[''.join('R' if m['route']['via'] else 'D' for m in c['execution']['messages']) for c in best[1]]
        self.assertTrue(analytical_oracle(case,chosen)['feasible']);self.assertTrue(any('D' in p for p in chosen))
        row=dict(name=case['name'],passed=True,scope='Synthetic routing score = relay-message fraction; not formal evaluator',
                 oracle_combinations=64,oracle_feasible=len(enumerated),oracle_best_score=reference_best,
                 selected_patterns=chosen,production_score=best[2],search=stats)
        self.results.append(row);self.evidence.append(dict(case=case,scene=scene,config=config,groups=groups,selected=[c['id'] for c in best[1]]))

    @classmethod
    def tearDownClass(cls):
        destination=os.environ.get('RDAC_CAPACITY_REPORT_DIR')
        if not destination:return
        out=Path(destination);out.mkdir(parents=True,exist_ok=True)
        report=dict(format_version='synthetic-rdac-capacity-experiment-1.0',data_origin='synthetic_assumption',
            seed=20261212,case_count=len(cls.results),expected_case_count=len(cases())+1,
            all_expected_cases_completed=len(cls.results)==len(cases())+1,
            all_recorded_cases_passed=len(cls.results)==len(cases())+1 and all(r['passed'] for r in cls.results),
            scope='Capacity, native generation/execution verification and bounded synthetic joint routing; no OWL inference or formal-data acceptance',results=cls.results)
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        (out/'cases.json').write_text(json.dumps(cases(),ensure_ascii=False,indent=2),encoding='utf-8')
        with zipfile.ZipFile(out/'evidence.zip','w',compression=zipfile.ZIP_DEFLATED) as z:
            manifest={}
            for item in cls.evidence:
                content=json.dumps(item,ensure_ascii=False,indent=2).encode('utf-8');name=item['case']['name']+'.json'
                z.writestr(name,content);manifest[name]=hashlib.sha256(content).hexdigest()
            z.writestr('_sha256.json',json.dumps(manifest,indent=2))


if __name__=='__main__':unittest.main()

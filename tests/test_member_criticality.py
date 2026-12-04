"""Analytic probabilities, independent typed-path oracle and source integration."""
from copy import deepcopy
from itertools import permutations, product
import math
import tempfile
from pathlib import Path
import unittest

from task_flow.contracts import ContractError
from task_flow.member_network import VERSION, compile_selected_network
from task_flow.member_criticality import (analyze, draft_config, search_chains, resolve_probabilities,
                                         validate_config, PAPER_TEMPLATES)


def small_graph():
    graph=dict(format_version=VERSION,nodes=[],edges=[],tasks=[],members=[
        dict(id=m,role_ids=[m]) for m in ['shared_sensor','shared_processor','other_sensor','executor']],executable_chains=[])
    def node(task,name,kind,member=None):
        identifier=task+':'+name
        graph['nodes'].append(dict(id=identifier,type=kind,task_id=task,physical_id=member,role_id=member))
        return identifier
    def edge(a,b,kind='certain',group=None):
        identifier=a+'->'+b
        by_id={n['id']:n for n in graph['nodes']}
        required=sorted({by_id[n]['physical_id'] for n in (a,b)}-{None})
        graph['edges'].append(dict(id=identifier,**{'from':a,'to':b},kind=kind,
            draw_group=group or identifier,required_members=required,source_refs=['test-analytic-graph']))
        return identifier
    for task in ['a','b']:
        source=node(task,'source','T_source');sink=node(task,'sink','T_sink')
        s=node(task,'s','S','shared_sensor');d=node(task,'d','D','shared_processor')
        i=node(task,'i','I','shared_processor' if task=='a' else 'executor')
        graph['tasks'].append(dict(id=task,source=source,sink=sink))
        ns=[source,s,d,i,sink];es=[edge(source,s),edge(s,d,'uncertain','same-persistent-role-link'),edge(d,i),edge(i,sink)]
        graph['executable_chains'].append(dict(id='selected-'+task,task_id=task,node_ids=ns,edge_ids=es,validation='source_selected_joint_constraints'))
        if task=='a':
            alternate=node(task,'alternate','S','other_sensor')
            edge(source,alternate);edge(alternate,d,'uncertain')
    return graph


def config(graph,method='exact'):
    doc=draft_config(graph);doc['source_refs']=['explicit-test-assumption']
    doc['task_weights']={t['id']:1/len(graph['tasks']) for t in graph['tasks']}
    for kind in doc['probabilities']['by_type']:
        doc['probabilities']['by_type'][kind]=dict(value=.5 if kind=='uncertain' else 1,
            origin='synthetic_assumption',source_refs=['analytic-probability'])
    doc['sampling'].update(method=method,samples=2000)
    return doc


def permutation_oracle(graph,templates):
    """No refinement or DFS: enumerate all typed injective tuple mappings."""
    nodes=graph['nodes'];pairs={(e['from'],e['to']) for e in graph['edges']};result=set()
    for task in graph['tasks']:
        middle=[n for n in nodes if n['task_id']==task['id'] and n['type'] in ('S','D','I')]
        for template in templates:
            for path in permutations(middle,len(template['roles'])):
                if [n['type'] for n in path]!=template['roles']:continue
                ids=(task['source'],)+tuple(n['id'] for n in path)+(task['sink'],)
                if all(pair in pairs for pair in zip(ids,ids[1:])):result.add((task['id'],ids))
    return result


class MemberCriticalityTests(unittest.TestCase):
    def test_search_matches_independent_permutation_oracle(self):
        graph=small_graph();cfg=config(graph)
        found=search_chains(graph,PAPER_TEMPLATES,cfg['limits'])
        self.assertTrue(found['complete']);self.assertEqual(len(found['chains']),3)
        self.assertEqual({(c['task_id'],tuple(c['node_ids'])) for c in found['chains']},permutation_oracle(graph,PAPER_TEMPLATES))

    def test_exact_expectation_shared_relation_and_unique_physical_count(self):
        report=analyze(small_graph(),config(small_graph()))
        self.assertEqual(report['sampling']['stochastic_group_count'],2)
        self.assertEqual(report['sampling']['realized_states'],4)
        self.assertAlmostEqual(report['baseline']['paper_structure']['weighted_target_effectiveness'],.625)
        self.assertAlmostEqual(report['baseline']['frozen_execution']['weighted_target_effectiveness'],.5)
        self.assertAlmostEqual(report['baseline']['paper_structure']['all_tasks_completion_probability'],.5)
        self.assertAlmostEqual(report['baseline']['paper_structure']['member_R']['shared_processor'],.75)
        self.assertAlmostEqual(report['baseline']['frozen_execution']['member_R']['shared_processor'],.5)
        removed=report['removals']['shared_processor']
        self.assertEqual(removed['all_relations_available']['affected_tasks'],['a','b'])
        self.assertEqual(len(removed['affected_activity_nodes']),3)
        self.assertAlmostEqual(removed['expected_loss']['frozen_execution']['effectiveness_loss'],.5)
        self.assertEqual(report['baseline']['paper_structure']['member_R']['shared_sensor'],.5)

    def test_monte_carlo_reproducible_and_probability_endpoints(self):
        graph=small_graph();cfg=config(graph,'monte_carlo')
        first=analyze(graph,cfg);self.assertEqual(first,analyze(graph,cfg))
        self.assertAlmostEqual(first['baseline']['paper_structure']['weighted_target_effectiveness'],.625,delta=.04)
        for p,expected in [(0,0),(1,1)]:
            cfg['probabilities']['by_type']['uncertain']['value']=p
            self.assertAlmostEqual(analyze(graph,cfg)['baseline']['frozen_execution']['weighted_target_effectiveness'],expected)

    def test_missing_nonfinite_and_conflicting_probabilities_rejected(self):
        graph=small_graph()
        for value in [None,float('nan'),True,-.1,1.1]:
            cfg=config(graph);cfg['probabilities']['by_type']['uncertain']['value']=value
            with self.subTest(value=value),self.assertRaises(ContractError):analyze(graph,cfg)
        cfg=config(graph);cfg['probabilities']['by_type'].pop('uncertain')
        with self.assertRaises(ContractError):analyze(graph,cfg)
        cfg=config(graph);shared=[e for e in graph['edges'] if e['draw_group']=='same-persistent-role-link']
        cfg['probabilities']['by_edge'][shared[0]['id']]=dict(value=.2,origin='synthetic_assumption',source_refs=['override'])
        with self.assertRaises(ContractError):analyze(graph,cfg)
        cfg=config(graph);cfg['task_weights']['a']=.8
        with self.assertRaises(ContractError):analyze(graph,cfg)

    def test_limits_are_honest_and_uncovered_templates_do_not_erase_execution(self):
        graph=small_graph();cfg=config(graph);cfg['limits']['max_search_states']=1
        report=analyze(graph,cfg)
        self.assertEqual(report['status'],'structural_search_incomplete')
        self.assertFalse(report['search']['complete'])
        self.assertAlmostEqual(report['baseline']['frozen_execution']['weighted_target_effectiveness'],.5)
        cfg=config(graph);cfg['templates']=[dict(id='uncovered',roles=['S','S','S','D','I'])]
        report=analyze(graph,cfg)
        self.assertEqual(report['structural_chains'],[])
        self.assertAlmostEqual(report['baseline']['frozen_execution']['weighted_target_effectiveness'],.5)
        cfg=config(graph);cfg['sampling']['max_exact_groups']=1
        with self.assertRaises(ContractError):analyze(graph,cfg)
        cfg=config(graph);cfg['limits']['max_chain_state_checks']=1
        with self.assertRaises(ContractError):analyze(graph,cfg)

    def test_degree_comparison_curves_monotone_and_source_not_mutated(self):
        graph=small_graph();before=deepcopy(graph);report=analyze(graph,config(graph))
        self.assertEqual(before,graph)
        for curve in report['deletion_curves'].values():
            values=[p['frozen_execution'] for p in curve]
            self.assertEqual(values,sorted(values,reverse=True));self.assertAlmostEqual(values[-1],0)

    def test_relay_resource_counts_and_fails_without_becoming_an_activity(self):
        graph=small_graph();graph['members'].append(dict(id='relay',role_ids=['relay-role']))
        edge=next(e for e in graph['edges'] if e['id']=='a:s->a:d')
        edge['draw_group']=edge['id'];edge['required_members'].append('relay');edge['relay_roles']=['relay-role']
        report=analyze(graph,config(graph))
        self.assertEqual(report['removals']['relay']['affected_activity_nodes'],[])
        self.assertEqual(report['removals']['relay']['all_relations_available']['affected_tasks'],['a'])
        self.assertGreater(report['baseline']['paper_structure']['member_R']['relay'],0)

    def test_independent_audit_detects_arithmetic_and_structural_tampering(self):
        from task_flow.member_analysis_verify import verify_member_analysis
        from task_flow.joint_identity import sha
        graph=small_graph();report=analyze(graph,config(graph))
        audit=verify_member_analysis(graph,report)
        self.assertEqual(audit['status'],'passed',audit)
        self.assertTrue(audit['structural_search_exhaustion_verified'])
        for mutate in [lambda r:r['baseline']['paper_structure']['member_R'].__setitem__('shared_processor',9),
                       lambda r:r['structural_chains'].pop(),
                       lambda r:r['templates'].pop(),
                       lambda r:r.__setitem__('status','structural_search_incomplete'),
                       lambda r:r['state_ledger']['states'][0].__setitem__('weight',.9)]:
            altered=deepcopy(report);mutate(altered)
            altered['result_hash']=sha({k:v for k,v in altered.items() if k!='result_hash'})
            self.assertEqual(verify_member_analysis(graph,altered)['status'],'failed')
        limited=verify_member_analysis(graph,report,max_reference_mappings=1)
        self.assertEqual(limited['status'],'passed');self.assertFalse(limited['structural_pool_verified'])

    def test_closed_target_mapping_does_not_join_different_tasks(self):
        graph=small_graph();cfg=config(graph)
        graph['edges'].append(dict(id='bad',**{'from':'a:d','to':'b:i'},kind='certain',draw_group='bad',required_members=['shared_processor','executor'],source_refs=['bad']))
        with self.assertRaises(ContractError):analyze(graph,cfg)

    def test_task_dependencies_remain_constraints_not_random_edges(self):
        from task_flow.member_analysis_verify import verify_member_analysis
        graph=small_graph();node=next(n for n in graph['nodes'] if n['id']=='a:i')
        node.update(physical_id='other_sensor',role_id='other_sensor')
        for e in graph['edges']:
            by_id={n['id']:n for n in graph['nodes']}
            e['required_members']=sorted({by_id[n]['physical_id'] for n in [e['from'],e['to']]}-{None})
        graph['constraints']={'dependencies':[{'before':'a','after':'b','gap_s':0}]}
        cfg=config(graph)
        for p in cfg['probabilities']['by_type'].values():p['value']=1
        result=analyze(graph,cfg)
        self.assertEqual(result['removals']['other_sensor']['all_relations_available']['affected_tasks'],['a','b'])
        self.assertEqual(verify_member_analysis(graph,result)['status'],'passed')

    def test_actual_joint_multistage_report_and_explicit_template_extension(self):
        from zipfile import ZipFile
        import json
        with ZipFile('docs/task-flow/observatory-attribute/evidence/full-run.zip') as archive:
            normal=json.loads(archive.read('network/joint_report.json'))
        graph=compile_selected_network(normal,interaction_scope='activity_instance')
        cfg=config(graph);cfg['sampling'].update(method='monte_carlo',samples=10)
        result=analyze(graph,cfg)
        self.assertEqual(len(result['frozen_execution_chains']),3)
        self.assertEqual(len(result['structural_chains']),1)
        by_id={n['id']:n for n in graph['nodes']}
        sequences={tuple(by_id[n]['type'] for n in c['node_ids'][1:-1]) for c in graph['executable_chains']}
        cfg['templates']=[dict(id='declared-'+str(i),roles=list(roles)) for i,roles in enumerate(sorted(sequences))]
        extended=analyze(graph,cfg)
        self.assertEqual(len(extended['structural_chains']),3)

    def test_real_primary_selected_report_projection(self):
        from task_flow.contracts import read_report_json
        path=Path('formation_generator/selected_small_case/runs/declared-work-optimization-v1/team_optimization.json')
        report=read_report_json(path)
        graph=compile_selected_network(report,interaction_scope='role_pair')
        self.assertEqual(len(graph['executable_chains']),3)
        self.assertEqual(len(graph['nodes']),15)
        physical=next(m for m in graph['members'] if 'D101' in m['role_ids'])
        self.assertIn('A68',physical['role_ids'])
        cfg=config(graph);cfg['sampling']['method']='monte_carlo';cfg['sampling']['samples']=50
        cfg['probabilities']['by_type']={k:dict(value=1,origin='synthetic_assumption',source_refs=['test-deterministic']) for k in cfg['probabilities']['by_type']}
        result=analyze(graph,cfg)
        self.assertEqual(len(result['structural_chains']),3)
        self.assertEqual(len(result['removals'][physical['id']]['affected_activity_nodes']),2)
        self.assertEqual(result['removals'][physical['id']]['all_relations_available']['affected_tasks'],['job-T14'])
        self.assertAlmostEqual(result['baseline']['paper_structure']['weighted_target_effectiveness'],1)


if __name__=='__main__':unittest.main()

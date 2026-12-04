"""Independent arithmetic/state replay and bounded permutation chain oracle."""
from itertools import permutations
import math
import random

from .contracts import require
from .joint_identity import sha


def verify_member_analysis(graph, report, *, max_reference_mappings=100000):
    try:
        return _verify(graph, report, max_reference_mappings)
    except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
        return dict(status='failed', reason=str(exc))


def _verify(graph, report, budget):
    require(type(budget) is int and budget > 0, 'invalid reference mapping limit')
    require(report['graph_hash'] == sha(graph), 'source graph changed')
    require(report['result_hash'] == sha({k:v for k,v in report.items() if k not in ('result_hash','independent_verification')}), 'analysis result hash changed')
    nodes={n['id']:n for n in graph['nodes']};edges={e['id']:e for e in graph['edges']}
    config=report['config'];weights=config['task_weights'];members=report['used_members']
    # Share only input-contract validation, not the search or metric algorithm.
    from .member_criticality import validate_graph, validate_config
    validate_graph(graph)
    declared_templates=validate_config(config,{t['id']:t for t in graph['tasks']})
    require(report['templates']==declared_templates,'search templates differ from declared configuration')
    require(all(report['sampling'][key]==value for key,value in config['sampling'].items()),'sampling metadata differs from configuration')
    require((report['status']=='complete')==report['search']['complete'],'search completion status changed')
    actual_members=sorted(({n.get('physical_id') for n in nodes.values()}-{None}) |
                          {m for e in edges.values() for m in e['required_members']})
    require(members==actual_members,'used-member coverage changed')
    probability={}
    for row in report['resolved_probabilities']:
        edge=edges[row['edge_id']]
        expected=config['probabilities']['by_edge'].get(edge['id'],config['probabilities']['by_type'].get(edge['kind']))
        require(expected is not None and all(row[k]==expected[k] for k in ('value','origin','source_refs')), 'probability assignment changed')
        require(row['draw_group']==edge['draw_group'] and row['kind']==edge['kind'], 'probability edge mapping changed')
        require(edge['draw_group'] not in probability or probability[edge['draw_group']]==row['value'], 'inconsistent shared probability')
        probability[edge['draw_group']]=row['value']
    require({r['edge_id'] for r in report['resolved_probabilities']}==set(edges) and len(report['resolved_probabilities'])==len(edges),'resolved edge coverage changed')
    ledger=report['state_ledger'];order=ledger['group_order'];states=ledger['states']
    require(order==sorted(probability), 'sampling group order changed')
    require(len(states)==report['sampling']['realized_states'], 'sample ledger count changed')
    if config['sampling']['method']=='monte_carlo':
        require(len(states)==config['sampling']['samples'], 'sample count changed')
        rng=random.Random(config['sampling']['seed'])
        for row in states:
            expected=''.join('1' if rng.random()<probability[g] else '0' for g in order)
            require(row['bits']==expected and row['weight']==1/len(states), 'seed/state ledger changed')
    else:
        variable=[g for g in order if 0<probability[g]<1]
        require(len(states)==2**len(variable), 'exact state coverage changed')
        patterns=set()
        for row in states:
            require(len(row['bits'])==len(order) and set(row['bits'])<={'0','1'}, 'invalid exact state bits')
            require(row['bits'] not in patterns,'duplicated exact state');patterns.add(row['bits'])
            expected=math.prod(probability[g] if bit=='1' else 1-probability[g] for g,bit in zip(order,row['bits']))
            require(math.isclose(row['weight'],expected,rel_tol=0,abs_tol=1e-14),'exact state probability changed')
            require(all((bit=='1')==(probability[g]==1) for g,bit in zip(order,row['bits']) if probability[g] in (0,1)), 'deterministic edge state changed')
    require(math.isclose(math.fsum(r['weight'] for r in states),1,rel_tol=0,abs_tol=1e-10), 'state mass is not one')

    pairs={(e['from'],e['to']):e['id'] for e in edges.values()}
    actual={(c['task_id'],tuple(c['node_ids'])) for c in report['structural_chains']}
    require(len(actual)==len(report['structural_chains']), 'duplicate structural mapping')
    reference=set();visited=0;reference_complete=True
    for task in graph['tasks']:
        available=[n for n in graph['nodes'] if n['task_id']==task['id'] and n['type'] in ('S','D','I')]
        for template in report['templates']:
            length=len(template['roles'])
            if length>len(available):continue
            for mapping in permutations(available,length):
                if visited>=budget:reference_complete=False;break
                visited+=1
                if [n['type'] for n in mapping]!=template['roles']:continue
                ns=(task['source'],)+tuple(n['id'] for n in mapping)+(task['sink'],)
                if all((a,b) in pairs for a,b in zip(ns,ns[1:])):reference.add((task['id'],ns))
            if not reference_complete:break
        if not reference_complete:break
    if reference_complete:
        require(actual==reference if report['search']['complete'] else actual<=reference, 'structural chain set differs from independent permutation oracle')
    # Rebuild memberships from graph references, never trust supplied caches.
    pools={}
    for label,chains in [('paper_structure',report['structural_chains']),('frozen_execution',report['frozen_execution_chains'])]:
        compiled=[]
        for c in chains:
            es=[pairs[a,b] for a,b in zip(c['node_ids'],c['node_ids'][1:])]
            require(es==c['edge_ids'],'chain edge sequence changed')
            owners={nodes[n].get('physical_id') for n in c['node_ids']}-{None}
            owners.update(m for e in es for m in edges[e]['required_members'])
            groups={edges[e]['draw_group'] for e in es}
            require(set(c['physical_members'])==owners and set(c['draw_groups'])==groups,'cached chain resources changed')
            compiled.append((c['task_id'],owners,groups))
        pools[label]=compiled
    require([{k:c[k] for k in ('id','task_id','node_ids','edge_ids')} for c in report['frozen_execution_chains']]==
            [{k:c[k] for k in ('id','task_id','node_ids','edge_ids')} for c in graph['executable_chains']], 'frozen execution pool changed')
    def reference_metrics(pool,removed,label):
        r={m:0. for m in members};parts={m:{t:0. for t in weights} for m in members}
        tasks={t:dict(expected_chain_count=0.,completion_probability=0.) for t in weights};joint=0.
        for state in states:
            alive={g for g,bit in zip(order,state['bits']) if bit=='1'};mass=state['weight'];counts={t:0 for t in weights}
            surviving=[]
            for task,people,needed in pool:
                if people.isdisjoint(removed) and needed<=alive:
                    counts[task]+=1;surviving.append((task,people))
            if label=='frozen_execution':
                # At most |tasks| passes suffice on a DAG; separate oracle.
                for _ in weights:
                    for d in graph.get('constraints',{}).get('dependencies',[]):
                        if counts[d['before']]==0:counts[d['after']]=0
            for task,people in surviving:
                if counts[task]:
                    for m in people:r[m]+=mass*weights[task];parts[m][task]+=mass*weights[task]
            for t in weights:
                tasks[t]['expected_chain_count']+=mass*counts[t]
                tasks[t]['completion_probability']+=mass*(counts[t]>0)
            joint+=mass*all(counts[t]>0 for t in weights)
        return dict(weighted_target_effectiveness=sum(weights[t]*tasks[t]['completion_probability'] for t in weights),
                    all_tasks_completion_probability=joint,per_task=tasks,member_R=r,member_R_by_task=parts)
    def close(a,b):
        if isinstance(a,dict):
            require(set(a)==set(b),'reference metric fields changed')
            for key in a:close(a[key],b[key])
        else:require(math.isclose(a,b,rel_tol=0,abs_tol=1e-9),'independent metric arithmetic differs')
    for label,pool in pools.items():
        baseline=reference_metrics(pool,set(),label);close(baseline,report['baseline'][label])
        for m in members:
            after=reference_metrics(pool,{m},label);saved=report['removals'][m]['expected_loss'][label]
            close(after['per_task'],saved['per_task']);close(after['weighted_target_effectiveness'],saved['weighted_target_effectiveness'])
            close(baseline['weighted_target_effectiveness']-after['weighted_target_effectiveness'],saved['effectiveness_loss'])
        for curve in report['deletion_curves'].values():
            for point in curve:close(reference_metrics(pool,set(point['removed_members']),label)['weighted_target_effectiveness'],point[label])
    # Explicit all-relations-available failure cross-check, independent of MC.
    for m in members:
        possible={task for task,people,_ in pools['frozen_execution'] if m not in people}
        for _ in weights:
            for d in graph.get('constraints',{}).get('dependencies',[]):
                if d['before'] not in possible:possible.discard(d['after'])
        row=report['removals'][m]['all_relations_available']
        require(row['completed_tasks']==sorted(possible) and row['affected_tasks']==sorted(set(weights)-possible), 'physical removal task coverage changed')
    for key,values in [('paper_member_R',report['baseline']['paper_structure']['member_R']),
                       ('frozen_execution_member_R',report['baseline']['frozen_execution']['member_R']),
                       ('fixed_execution_loss',{m:report['removals'][m]['expected_loss']['frozen_execution']['effectiveness_loss'] for m in members})]:
        rows=report['rankings'][key];require([r['member'] for r in rows]==sorted(values,key=lambda m:(-values[m],m)),'ranking order changed')
        rank=0;previous=None
        for i,row in enumerate(rows):
            close(row['value'],values[row['member']])
            if previous is None or not math.isclose(row['value'],previous,rel_tol=0,abs_tol=1e-12):rank=i+1
            require(row['rank']==rank,'tie rank changed');previous=row['value']
    centrality_reference=None
    if 'structural_comparison' in report:
        from .member_centrality import project,verify,METHODS
        comparison=report['structural_comparison']
        require(comparison['projection']==project(graph,report['resolved_probabilities']),'structural projection changed')
        if len(comparison['projection']['nodes'])<=30:
            centrality_reference=verify(comparison)
        else:
            centrality_reference=dict(status='not_run',reason='independent path oracle limited to 30 projected vertices')
        for key in METHODS+('simple_cycle_share',):
            if key not in comparison['values'] or key not in report['rankings']:continue  # historical 1.0 reports
            values=comparison['values'][key];rows=report['rankings'][key]
            require([r['member'] for r in rows]==sorted(values,key=lambda m:(-values[m],m)),'centrality ranking changed')
            rank=0;previous=None
            for i,row in enumerate(rows):
                close(row['value'],values[row['member']])
                if previous is None or not math.isclose(row['value'],previous,rel_tol=0,abs_tol=1e-12):rank=i+1
                require(row['rank']==rank,'centrality tie changed');previous=row['value']
            curve=report['deletion_curves'][key]
            require(len(curve)==len(members)+1,'centrality curve length changed')
            for i,point in enumerate(curve):
                require(point['removed_members']==sorted(r['member'] for r in rows[:i]),'curve does not follow its initial ranking')
    return dict(status='passed',scope='independent_state_and_arithmetic_replay_with_bounded_permutation_search',
                structural_comparison_reference=centrality_reference,
                reference_mapping_count=visited,reference_search_complete=reference_complete,
                structural_pool_verified=reference_complete,
                structural_search_exhaustion_verified=reference_complete and report['search']['complete'],
                physical_member_aggregation_verified=True,real_system_validity_verified=False)

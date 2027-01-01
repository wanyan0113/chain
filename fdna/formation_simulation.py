"""Structured synthetic SE for approved task outputs, using NetworkGenerator.

Fixed role profiles and designed impairment cases dominate the data. Small,
bounded seeded perturbations are recorded separately; no FDNA parameters enter
generation. This module neither fits parameters nor changes execution capacity.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import math
from pathlib import Path
import platform

import numpy as np

from .formation_source import parse, file_hash, require, within, POLICY
from .formation_task_outputs import load_checked_projection, compile_review
from .generation_network import NetworkGenerator
from .structure import digest
from .workflow_common import dumps, write_bundle

VERSION='formation-structured-se-1.0'
ROLES=('insight','coordination','manifestation')


def _rng(seed,*key):
    raw=digest([seed,*key])
    return np.random.Generator(np.random.PCG64(int(raw[:32],16)))


def _ordered_tasks(nodes):
    return sorted({n['task_id'] for n in nodes})


def environment_groups(levels):
    require(isinstance(levels,(list,tuple)) and len(levels)==3
            and all(type(v) in (int,float) and 0<=v<=1 for v in levels)
            and levels[0]<levels[1]<levels[2], '环境强度须在 0 至 1 之间且严格递增')
    return dict(zip(('normal','environment_mild','environment_hard'),map(float,levels)))


def configuration(network, sidecar, seed=20261212, repetitions=4, levels=(0,.4,.8)):
    require(type(seed) is int and 0<=seed<=2**32-1,'invalid simulation seed')
    require(type(repetitions) is int and 1<=repetitions<=20,'invalid replicate count')
    require(sidecar['node_semantics']=='task_conditioned_outputs','task-output sidecar required')
    require(sidecar['relay_policy']==POLICY,'unexpected relay semantics')
    nodes=sidecar['outputs'];lookup={n['id']:n for n in nodes}
    require(len(lookup)==len(nodes) and set(lookup)==set(network['nodes']),'node coverage mismatch')
    tasks=_ordered_tasks(nodes)
    for task in tasks:
        own=[n for n in nodes if n['task_id']==task]
        require(len(own)==3 and {n['role'] for n in own}==set(ROLES),'requires one R/D/A output per task')
    parents=defaultdict(list)
    for edge in network['edges']:
        a,b=lookup[edge['feeder']],lookup[edge['receiver']]
        require(a['task_id']==b['task_id'],'cross-task dependency not allowed in this experiment')
        require((a['role'],b['role']) in ((ROLES[0],ROLES[1]),(ROLES[1],ROLES[2])),'unexpected supply direction')
        parents[b['id']].append(a['id'])
    require(len(network['edges'])==2*len(tasks),'requires exactly R->D->A per task')
    require(all(len(parents[n['id']])==(0 if n['role']=='insight' else 1) for n in nodes),'invalid stage indegree')
    profiles={}
    for role in ROLES:
        owners=sorted({n['physical_id'] for n in nodes if n['role']==role})
        for index,owner in enumerate(owners):
            tier=index%3
            profiles[owner,role]=dict(tier=('higher','middle','lower')[tier],root_se=(92.,84.,76.)[tier],
                                      intrinsic_condition=(.96,.86,.76)[tier])
    conditions={task:(.96,.90,.84)[i%3] for i,task in enumerate(tasks)}
    node_configs={};registry=[]
    for n in sorted(nodes,key=lambda n:n['id']):
        profile=profiles[n['physical_id'],n['role']]
        registry.append(dict(node_id=n['id'],task_id=n['task_id'],physical_id=n['physical_id'],role=n['role'],
                             profile=profile,task_condition=conditions[n['task_id']]))
        if n['role']=='insight':continue
        node_configs[n['id']]=dict(node_id=n['id'],parent_nodes=parents[n['id']],mechanism_type='weighted',
            weights={parents[n['id']][0]:1.},configuration_source='manual',
            condition_function=dict(type='product_conditions',values=dict(C=profile['intrinsic_condition'],M=conditions[n['task_id']],E=0.),
                capability_base=.75,capability_gain=.25,task_base=.90,task_gain=.10,
                environment_penalty=.08 if n['role']=='coordination' else .12))
    return dict(format_version=VERSION,seed=seed,repetitions=repetitions,
        source_network_content_sha256=digest(network),source_sidecar_content_sha256=digest(sidecar),
        node_profiles=registry,condition_groups=environment_groups(levels),
        bounded_noise=dict(root_jitter_se=.15,shared_observation_se=.10,individual_observation_se=.10,process_noise_se=0.),
        mechanism=dict(format_version='1.0',id='formation_continuous_mechanisms',
            basis='Designed task-output simulation; profile tiers are experimental settings, not original scores or FDNA alpha/beta.',
            nodes=node_configs),
        split_policy='whole_base_case_across_all_replicates_and_environments',
        common_partner_condition='same physical UID and role share fixed intrinsic profile; task conditions stay task-local',
        capacity_effect='unchanged_within_all_capacity_constraints',relay_degradation=False,
        profile_assignment='lexically sorted physical IDs per role, cyclic higher/middle/lower; experimental balancing only')


def cases(roots):
    """Designed profiles, not unrestricted random draws; unique base IDs."""
    roots=sorted(roots);result=[]
    def add(family,targets,retention,pattern):
        spec=dict(family=family,target_roots=list(targets),retention=retention,pattern=pattern)
        result.append(dict(base_case_id='B_'+digest(spec)[:20],**spec))
    # Different normal root-condition patterns remain distinct base experiments.
    for pattern in range(15):add('normal',[],1.,pattern)
    for root in roots:
        for retention in (.25,.50,.75):add('single_information',[root],retention,0)
    if len(roots)>1:
        pairs={tuple(sorted((root,roots[(i+1)%len(roots)]))) for i,root in enumerate(roots)}
        for pair in sorted(pairs):
            for retention in (.35,.65):add('double_information',pair,retention,0)
    for retention in (.20,.32,.44,.56,.68,.80):
        for pattern in range(5):add('all_information',roots,retention,pattern)
    require(len({r['base_case_id'] for r in result})==len(result),'base case ID collision')
    return result


def run(network,sidecar,config):
    levels=[config['condition_groups'][k] for k in ('normal','environment_mild','environment_hard')]
    require(config==configuration(network,sidecar,config['seed'],config['repetitions'],levels), 'simulation configuration differs from declared version')
    generator_network=dict(format_version='1.0',basis='Approved task-local supply assumptions; no communication degradation.',**network)
    generator=NetworkGenerator(generator_network,config['mechanism'])
    lookup={n['id']:n for n in sidecar['outputs']}
    profiles={n['node_id']:n for n in config['node_profiles']}
    designed=cases(generator.roots)
    # Split entire condition/impairment case first. All reps/env versions follow it.
    training=set()
    for family in sorted({r['family'] for r in designed}):
        own=sorted(r['base_case_id'] for r in designed if r['family']==family)
        count=max(1,min(len(own)-1,round(.75*len(own))))
        indices=_rng(config['seed'],'split',family).permutation(len(own))[:count]
        training.update(own[int(i)] for i in indices)
    rows=[];case_rows=[];summaries=defaultdict(list);deficits=defaultdict(list)
    clean_by_run={}
    for case in designed:
        split='train' if case['base_case_id'] in training else 'holdout'
        case_rows.append(dict(**case,split=split))
        for rep in range(config['repetitions']):
            base_roots={}
            for i,node in enumerate(generator.roots):
                # Deterministic +/-2.4 SE profile pattern; tiny bounded jitter.
                offset=(((i*3+case['pattern'])%7)-3)*.8
                jitter=float(_rng(config['seed'],'root_jitter',case['base_case_id'],rep,node).uniform(-.15,.15))
                retained=case['retention'] if node in case['target_roots'] else 1.
                base_roots[node]=(profiles[node]['profile']['root_se']+offset+jitter)*retained
            for group,environment in sorted(config['condition_groups'].items()):
                roots={n:v*(1-.06*environment) for n,v in base_roots.items()}
                conditions={n:dict(C=profiles[n]['profile']['intrinsic_condition'],M=profiles[n]['task_condition'],E=environment)
                            for n in generator.receivers}
                generated=generator.evaluate(roots,condition_values_by_node=conditions)
                clean=generated['node_values_clean'];observed={}
                for n in generator.nodes:
                    owner=lookup[n]['physical_id'];role=lookup[n]['role']
                    shared=float(_rng(config['seed'],'shared_measurement',case['base_case_id'],rep,group,owner,role).uniform(-.10,.10))
                    individual=float(_rng(config['seed'],'individual_measurement',case['base_case_id'],rep,group,n).uniform(-.10,.10))
                    observed[n]=min(100.,max(0.,clean[n]+shared+individual))
                    summaries[group,n].append(clean[n])
                sample_id=group+':'+case['base_case_id']+':r'+str(rep)
                rows.append(dict(sample_id=sample_id,base_case_id=case['base_case_id'],scenario_id=group,
                    fit_group=group,split=split,node_values=observed,predictor_values=clean))
                clean_by_run[case['base_case_id'],rep,group]=clean
                for edge in network['edges']:
                    deficits[group,edge['receiver']].append(max(0.,clean[edge['feeder']]-clean[edge['receiver']]))
    # Nominal SE is an explicitly chosen noise-free reference, not a fitted result.
    root_baseline={n:profiles[n]['profile']['root_se'] for n in generator.roots}
    baseline=generator.evaluate(root_baseline)['node_values_clean']
    audit_rows=[]
    for (group,n),values in sorted(summaries.items()):
        audit_rows.append(dict(group=group,node_id=n,task_id=lookup[n]['task_id'],role=lookup[n]['role'],
            clean_min=min(values),clean_max=max(values),clean_mean=math.fsum(values)/len(values),
            below_parent_fraction=(sum(v>1e-10 for v in deficits[group,n])/len(deficits[group,n])) if deficits[group,n] else None,
            base_fdna_rmse_lower_bound=(math.sqrt(math.fsum(v*v for v in deficits[group,n])/len(deficits[group,n]))) if deficits[group,n] else None))
    monotone=all(all(clean_by_run[b['base_case_id'],rep,'environment_hard'][n] <=
                          clean_by_run[b['base_case_id'],rep,'environment_mild'][n]+1e-10 <=
                          clean_by_run[b['base_case_id'],rep,'normal'][n]+2e-10 for n in generator.nodes)
                 for b in designed for rep in range(config['repetitions']))
    task_isolation=True
    for root in generator.roots:
        roots=dict(root_baseline);roots[root]*=.5
        changed=generator.evaluate(roots)['node_values_clean']
        task=lookup[root]['task_id']
        task_isolation &= all(changed[n]==baseline[n] for n in generator.nodes if lookup[n]['task_id']!=task)
    checks=dict(values_in_range=all(math.isfinite(v) and 0<=v<=100 for r in rows for field in ('node_values','predictor_values') for v in r[field].values()),
        observation_noise_bounded=all(abs(r['node_values'][n]-r['predictor_values'][n])<=.200000001 for r in rows for n in generator.nodes),
        unique_samples=len({r['sample_id'] for r in rows})==len(rows),
        split_consistent=all(r['split']==('train' if r['base_case_id'] in training else 'holdout') for r in rows),
        task_local_interventions=bool(task_isolation),clean_environment_monotone=monotone,
        no_process_noise=True,observation_noise_not_propagated=True)
    require(all(checks.values()),'synthetic data audit failed')
    report=dict(format_version=VERSION,status='synthetic_samples_ready',checks=checks,
        counts=dict(nodes=len(network['nodes']),edges=len(network['edges']),base_cases=len(designed),
                    replicates=config['repetitions'],environment_groups=len(config['condition_groups']),samples=len(rows),
                    train_samples=sum(r['split']=='train' for r in rows),holdout_samples=sum(r['split']=='holdout' for r in rows)),
        base_case_families=dict(Counter(r['family'] for r in designed)),
        split_unit=config['split_policy'],node_summaries=audit_rows,
        formulas='Existing NetworkGenerator single-parent weighted support times explicit own-capability/task/environment condition; no FDNA alpha/beta used.',
        reference_target='predictor_values are noise-free normalized SE; node_values are bounded-noise observations',
        random_control=dict(seed=config['seed'],algorithm='PCG64',stream_keys='SHA256 of seed and explicit purpose/base/repetition/node or physical-role key',
                            numpy=np.__version__,python=platform.python_version()),
        limitations=['Fully synthetic experimental profiles, not measured probabilities or original precision/time/cost.',
            'Single-parent base FDNA cannot predict below-parent outputs; lower bounds are diagnostics, not changed formulas.',
            'Receiver intrinsic profiles are fixed within this experiment; no receiver-role or relay degradation is simulated.',
            'Fit parameters, identifiability, fitted intervention effects and full FDNA acceptance remain unassessed.'])
    return dict(rows=rows,base_cases=case_rows,baseline=baseline,report=report)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--structure',type=Path,required=True)
    p.add_argument('--projection',type=Path,required=True)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--workspace',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--config-output',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--seed',type=int,default=20261212)
    p.add_argument('--repetitions',type=int,default=4)
    p.add_argument('--production-fast',action='store_true',help='Use the published task structure without replaying its source')
    p.add_argument('--environment',type=float,nargs=3,default=(0,.4,.8))
    args=p.parse_args()
    require(not args.config_output.exists() and not args.output.exists(),'outputs must be new')
    structure=args.structure.resolve()
    for out in (args.output.resolve(),args.config_output.resolve()):
        require(not out.is_relative_to(structure) and not structure.is_relative_to(out),'outputs must be separate from structure')
    network=parse((structure/'network.json').read_bytes());side=parse((structure/'sidecar.json').read_bytes())
    manifest=parse((structure/'manifest.json').read_bytes())
    require({'network.json','model_template.json','sidecar.json','review.json'}<=set(manifest),'compiled structure manifest incomplete')
    require(all(file_hash(within(structure,name))==value for name,value in manifest.items()),'compiled structure manifest mismatch')
    require(side['review_gate']['status']=='approved_assumption','structure assumptions not approved')
    source_checks=[]
    projection=load_checked_projection(args.projection,args.source,args.workspace,
        verification_records=source_checks,consumer='se_generation',production_fast=args.production_fast)
    if not args.production_fast:
        original_network,original_model,original_side=compile_review(projection,parse((structure/'review.json').read_bytes()))
        require(network==original_network and side==original_side and parse((structure/'model_template.json').read_bytes())==original_model,
                'compiled structure differs from current approved source')
    config=configuration(network,side,args.seed,args.repetitions,args.environment)
    generated=run(network,side,config)
    binding=dict(structure_path=str(args.structure),network_sha256=file_hash(structure/'network.json'),
                 sidecar_sha256=file_hash(structure/'sidecar.json'),config_content_sha256=digest(config),
                 generator_sha256=file_hash(Path(__file__)),core_generator_sha256=file_hash(Path(__file__).with_name('generation.py')),
                 network_generator_sha256=file_hash(Path(__file__).with_name('generation_network.py')))
    write_bundle(args.config_output,{'simulation_config.json':dumps(config),'source_binding.json':dumps(binding)})
    write_bundle(args.output,{'samples.json':dumps(generated['rows']),'base_cases.json':dumps(generated['base_cases']),
        'baseline_se.json':dumps(dict(basis='explicit noise-free nominal experiment, not selected by prediction quality',node_values=generated['baseline'])),
        'generation_report.json':dumps(generated['report']),'source_binding.json':dumps(binding),
        'source_consumer_verification.json':dumps(source_checks[0])})
    print(dumps(dict(status=generated['report']['status'],counts=generated['report']['counts'])))
    return 0


if __name__=='__main__':
    raise SystemExit(main())

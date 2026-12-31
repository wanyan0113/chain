"""Explicit task-conditioned output review and gated compilation.

Different tasks may share a physical partner, but never feed an averaged output
back into another task. This is a new output-state contract, not capability-state
identity with silently duplicated nodes. All metrics/dependencies start pending.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path

from .formation_source import load_bundle, capacity_binding, parse, file_hash, require, POLICY
from .formation_source_verify import verify_projection
from .structure import digest
from .workflow_common import make_model, write_bundle, dumps
from .model import validate_model

VERSION = 'formation-task-output-review-1.0'
METRICS = {
    'insight': '本任务所需侦察信息的有效满足程度（模拟效能指标）',
    'coordination': '给定本任务上游信息与自身条件，决策产出的有效程度（模拟效能指标）',
    'manifestation': '给定本任务上游决策与自身条件，预定执行效果的达成程度（模拟效能指标）',
}


def output_id(scenario, chain, step, physical, capability):
    return 'P_' + digest([scenario, chain, step, physical, capability])[:24]


def draft(projection):
    require(projection.get('status') == 'candidate_graph_review_pending', 'requires passed stage-one candidate projection')
    require(projection['independent_verification']['status'] == 'passed' or
            (projection.get('_fast_consumer') and projection['independent_verification']['status']=='skipped'), 'stage-one reference audit did not pass')
    facts = projection['facts']
    require(not facts['issues'] and all(s['status'] == 'complete' for s in facts['stages']), 'incomplete stage facts')
    require(projection['relay_policy'] == POLICY, 'relay policy changed')
    scenario = projection['scenario']
    nodes, stages, sharing = {}, {}, defaultdict(list)
    for stage in facts['stages']:
        key = stage['chain_id'], stage['step_id']
        require(key not in stages, 'duplicate source stage')
        own = []
        for cap in stage['capabilities']:
            identity = [scenario, stage['chain_id'], stage['step_id'], cap['physical_id'], cap['capability_uri']]
            n = output_id(*identity)
            require(n not in nodes, 'output ID collision or duplicate source assignment')
            require(stage['role'] in METRICS, 'unsupported stage role')
            nodes[n] = dict(id=n, identity=identity, state_kind='task_capability_output',
                scenario=scenario, chain_id=stage['chain_id'], task_id=stage['task_id'],
                step_id=stage['step_id'], activity_id=stage['activity_id'], role=stage['role'],
                physical_id=cap['physical_id'], artifact_id=cap['artifact_id'], capability_uri=cap['capability_uri'],
                shared_capability_candidate_id=cap['node_id'], source=deepcopy(stage['source']),
                ontology_evidence=deepcopy(cap['ontology_evidence']), review_status='pending', review_note='',
                metric=dict(definition=METRICS[stage['role']], raw_range=[0,1], direction='higher_is_better', normalization='100*x',
                            status='pending', note='Only an indicator proposal; numerical generation mechanism is not defined.'))
            own.append(n)
            sharing[cap['physical_id'], cap['capability_uri']].append(n)
        stages[key] = own
    edges = []
    for msg in facts['communications']:
        require(msg['classification'] in ('direct', 'relayed', 'internal_handoff'), 'unresolved communication path')
        chain_stages = [s for s in facts['stages'] if s['chain_id'] == msg['chain_id']]
        index = msg['execution']['stage_index']
        require(type(index) is int and 0 < index < len(chain_stages), 'unsupported intra-stage or invalid communication')
        a,b = chain_stages[index-1], chain_stages[index]
        left = [n for n in stages[a['chain_id'], a['step_id']] if nodes[n]['artifact_id'] == msg['execution']['from_member']]
        right = [n for n in stages[b['chain_id'], b['step_id']] if nodes[n]['artifact_id'] == msg['execution']['to_member']]
        require(left and right, 'communication endpoint has no selected capability output')
        for feeder in left:
            for receiver in right:
                edges.append(dict(id='E_'+digest([feeder,receiver,msg['message_index']])[:24],
                    feeder=feeder, receiver=receiver, task_id=msg['task_id'], chain_id=msg['chain_id'],
                    message_index=msg['message_index'], classification=msg['classification'],
                    path=deepcopy(msg['path']), physical_path=deepcopy(msg['physical_path']),
                    source=deepcopy(msg['source']), review_status='pending', review_note='',
                    proposed_meaning='The receiver consumes this task output; subject to explicit assumption review.'))
    require(len({e['id'] for e in edges}) == len(edges), 'edge review ID collision')
    return dict(format_version=VERSION, source_projection_content_sha256=digest(projection),
        scenario=scenario, node_identity_policy='scenario_chain_stage_physical_capability',
        node_semantics='task_conditioned_outputs', relay_policy=deepcopy(POLICY),
        capacity_scope='original selected-network capacities remain unchanged',
        nodes=sorted(nodes.values(), key=lambda n:n['id']), edges=sorted(edges,key=lambda e:e['id']),
        shared_partners=[dict(physical_id=p, capability_uri=c, output_ids=sorted(ids),
                             mode='task_conditioned_outputs', coupling_status='pending_generation_configuration')
                         for (p,c),ids in sorted(sharing.items()) if len(ids)>1],
        review_gate=dict(status='pending', reviewed_by='', note='Node identity direction selected by user; metrics and supply assumptions still require review.'))


def _immutable(row, mutable):
    return {k:v for k,v in row.items() if k not in mutable}


def check_review(projection, review):
    """Check every source binding even for a pending review; no implicit approvals."""
    from .formation_rules import VERSION as RULE_VERSION, checked_instance
    if review.get('format_version') == RULE_VERSION:
        return check_review(projection, checked_instance(projection, review))
    expected = draft(projection)
    require(set(review) == set(expected), 'review root fields changed')
    for key in set(expected)-{'nodes','edges','review_gate'}:
        require(review[key] == expected[key], 'review source or policy changed: '+key)
    for kind, mutable in [('nodes', {'review_status','review_note','metric'}), ('edges', {'review_status','review_note'})]:
        require(isinstance(review[kind],list), 'review rows must be lists')
        actual = {r['id']:r for r in review[kind]}
        original = {r['id']:r for r in expected[kind]}
        require(len(actual) == len(review[kind]) and set(actual) == set(original), kind+' coverage changed')
        for key,row in actual.items():
            require(set(row) == set(original[key]), 'unknown/missing review fields')
            require(_immutable(row,mutable) == _immutable(original[key],mutable), 'immutable source identity/evidence changed')
            require(row['review_status'] in ('pending','approved_assumption','rejected'), 'unsupported review status')
            require(isinstance(row['review_note'],str), 'review note must be text')
            if row['review_status'] != 'pending':
                require(row['review_note'].strip(), 'review decision requires basis')
            if kind == 'nodes':
                m = row['metric']
                require(set(m) == set(original[key]['metric']), 'metric contract changed')
                require(m['raw_range'] == [0,1] and m['direction'] == 'higher_is_better' and m['normalization'] == '100*x', 'unsupported SE normalization')
                require(m['status'] in ('pending','approved_assumption'), 'unknown metric status')
                require(isinstance(m['definition'],str) and m['definition'].strip(), 'missing metric definition')
                require(isinstance(m['note'],str), 'metric basis must be text')
                if m['status'] == 'approved_assumption':
                    require(m['note'].strip(), 'approved metric requires basis')
    gate=review['review_gate']
    require(set(gate) == {'status','reviewed_by','note'}, 'review gate contract changed')
    require(gate['status'] in ('pending','approved_assumption'), 'unknown gate status')
    require(isinstance(gate['reviewed_by'],str) and isinstance(gate['note'],str), 'invalid gate review metadata')
    pending_nodes=[r['id'] for r in review['nodes'] if r['review_status']!='approved_assumption' or r['metric']['status']!='approved_assumption']
    pending_edges=[r['id'] for r in review['edges'] if r['review_status']=='pending']
    ready=(gate['status']=='approved_assumption' and not pending_nodes and not pending_edges)
    if gate['status']=='approved_assumption':
        require(gate['reviewed_by'].strip() and gate['note'].strip(), 'approval requires reviewer and basis')
    return dict(status='reviewed_structure_ready' if ready else 'graph_review_pending',
                pending_nodes_or_metrics=pending_nodes, pending_edges=pending_edges,
                rejected_edges=[e['id'] for e in review['edges'] if e['review_status']=='rejected'],
                structural_compilation_available=ready, se_samples_available=False,
                fitted_parameters_available=False, numerical_fdna_ready=False)


def compile_review(projection, review):
    from .formation_rules import VERSION as RULE_VERSION, checked_instance
    if review.get('format_version') == RULE_VERSION:
        network, model, side = compile_review(projection, checked_instance(projection, review))
        side['rule_approval'] = {k:deepcopy(review[k]) for k in ('rule','rule_content_sha256','fact_verification')}
        return network, model, side
    audit=check_review(projection,review)
    require(audit['structural_compilation_available'], 'node/metric/dependency approval is incomplete')
    pairs=[dict(feeder=e['feeder'],receiver=e['receiver']) for e in review['edges'] if e['review_status']=='approved_assumption']
    require(len({(e['feeder'],e['receiver']) for e in pairs})==len(pairs), 'duplicate approved dependency pair')
    network=dict(id='formation_outputs_'+digest([review['scenario'],review['source_projection_content_sha256']])[:16],
                 nodes=sorted(n['id'] for n in review['nodes']),edges=sorted(pairs,key=lambda e:(e['receiver'],e['feeder'])))
    model=make_model(network)
    lookup={n['id']:n for n in review['nodes']}
    subjects={n['physical_id']:'M_'+digest(n['physical_id'])[:24] for n in review['nodes']}
    model['subjects']=[dict(id=subjects[p],label=p,source_refs=['equations:eq1_eq2']) for p in sorted(subjects)]
    for n in model['nodes']:
        source=lookup[n['id']]
        n.update(subject=subjects[source['physical_id']],role=source['role'],
                 label=source['task_id']+' / '+source['artifact_id']+' / '+source['activity_id'])
        # Core model consumes already normalized SE; raw normalization lives in
        # the reviewed sidecar. Its schema intentionally allows no converter.
        n['indicator'].update(label=source['metric']['definition'],direction='benefit',normalization=None)
    model['label']='Task-conditioned capability outputs of the fixed selected network'
    model['scope']='Approved simulation assumptions; task output states retain shared physical identities. No SE or fitted parameters supplied.'
    validate_model(model)
    side=dict(format_version='formation-task-output-sidecar-1.0',source_projection_content_sha256=digest(projection),
        review_content_sha256=digest(review),node_semantics='task_conditioned_outputs',
        relay_policy=deepcopy(review['relay_policy']),outputs=deepcopy(review['nodes']),
        dependency_reviews=deepcopy(review['edges']),shared_partners=deepcopy(review['shared_partners']),
        capacity_binding=deepcopy(projection['capacity_binding']),review_gate=deepcopy(review['review_gate']),
        empirical_dependencies_established=False)
    return network, model, side


def load_checked_projection(path, source, workspace, *, verification_records=None, consumer='task_output_structure',
                            production_fast=False):
    path=Path(path)
    projection=parse(path.read_bytes())
    projection.pop('_fast_consumer',None)
    if production_fast:
        # The projection producer already read the source. Bind its published input
        # to this run without unpacking every chain again in each consumer.
        origin=projection['source_consumer_verification']
        publication=file_hash(Path(source)/'publication_manifest.json')
        require(origin['status']=='reused' and origin['consumer']=='capability_facts'
                and projection['independent_verification']['status']=='skipped'
                and origin['source_publication_sha256']==publication,'projection source binding differs')
        if verification_records is not None:
            verification_records.append(dict(status='skipped',consumer=consumer,
                source_publication_sha256=publication,projection_file_sha256=file_hash(path),
                scope='production_fast: published projection used without source, capacity or projection replay'))
        projection['_fast_consumer']=True
        return projection
    bundle=load_bundle(source,workspace,progress=lambda s:print(s,flush=True))
    capacity=capacity_binding(bundle)
    require(capacity==projection['capacity_binding'], 'projection capacity binding differs from actual source')
    audit=verify_projection(bundle,projection)
    require(audit['status']=='passed', 'projection no longer matches independent native-source reference')
    for name,value in projection['implementation_hashes'].items():
        require(file_hash(Path(__file__).with_name(name))==value, 'projection implementation version changed')
    if verification_records is not None:
        from .formation_source import consumer_verification
        record=consumer_verification(bundle,source,consumer)
        record.update(projection_file_sha256=file_hash(path),projection_verification=audit,
            projection_capacity_binding_matched=True)
        verification_records.append(record)
    return projection


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['draft','check','compile'])
    p.add_argument('--projection',type=Path,required=True)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--workspace',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--review',type=Path)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    if args.command!='draft' and args.review is None:p.error('--review is required')
    require(not args.output.exists(), 'output must be new')
    output=args.output.resolve()
    for protected in (args.source.resolve(),args.projection.resolve().parent):
        require(not output.is_relative_to(protected) and not protected.is_relative_to(output), 'output must be separate from source evidence')
    projection=load_checked_projection(args.projection,args.source,args.workspace)
    review=draft(projection) if args.command=='draft' else parse(args.review.read_bytes())
    audit=check_review(projection,review)
    files={'review.json':dumps(review),'review_status.json':dumps(audit),
           'source_binding.json':dumps(dict(projection_file_sha256=file_hash(args.projection),
               projection_content_sha256=digest(projection), adapter_sha256=file_hash(Path(__file__))))}
    if args.command=='compile':
        try:
            network,model,side=compile_review(projection,review)
        except ValueError as exc:
            audit.update(status='compile_blocked',reason=str(exc),structural_compilation_available=False)
            files['review_status.json']=dumps(audit)
        else:
            files.update({'network.json':dumps(network),'model_template.json':dumps(model),'sidecar.json':dumps(side)})
    write_bundle(output,files)
    print(json.dumps(audit,ensure_ascii=False))
    return 2 if audit['status']=='compile_blocked' else 0


if __name__=='__main__':
    raise SystemExit(main())

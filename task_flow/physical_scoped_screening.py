"""Scoped evidence -> original business screening and edge/metric checks.

No chain search, scoring or primary/standby selection is performed here.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from design.capability_identity import capability_binding, load_capability_ontology
from design.knowledge import knowledge_context, read_knowledge_json
from design.ontology_inference import prepare_artifacts
from design.owl_scene import scene_uri
from design.sequences import ACTIVITY_ROLES
from design.vocabulary import CAPABILITY_TYPES
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from .contracts import require, prepare_problem
from .design_bridge import compile_tuple
from .planner import SearchSession
from .team_contracts import prepare, edge_requests
from .team_execution import metric, prepare_execution
from .team_feasibility import contributions, checked_edges
from .physical_scoped_owl import example as owl_example, run as owl_run

VERSION = 'physical-scoped-screening-request-1.0'


def example():
    request = owl_example()
    rows = request['scope_request']['source']['scene']['artifacts']
    ids = sorted({r['attributes']['physical_id'] for r in rows})
    return dict(format_version=VERSION, owl_request=request, max_transition_checks=10000,
                physical_states=[dict(physical_id=pid, available=True, origin='synthetic_assumption',
                    source_refs=['scoped-migration-normal-baseline-v1'],
                    basis='Explicit comparison scenario: all physical equipment healthy; retain original component enablement. Not measured health.') for pid in ids])


def validate_states(rows, equipment):
    require(isinstance(rows, list), '物理状态须逐装备登记')
    result = {}
    for row in rows:
        require(isinstance(row, dict) and set(row) == {'physical_id', 'available', 'origin', 'source_refs', 'basis'}, '物理状态字段错误')
        pid = row['physical_id']
        require(isinstance(pid, str) and pid not in result and pid in equipment, '物理状态身份重复或未知')
        require(row['available'] is None or type(row['available']) is bool, '物理状态须为true、false或null')
        require(row['origin'] in ('unassigned', 'synthetic_assumption', 'expert_assumption', 'measured'), '物理状态来源无效')
        require(isinstance(row['source_refs'], list) and all(isinstance(s, str) and s.strip() for s in row['source_refs'])
                and isinstance(row['basis'], str), '物理状态依据无效')
        require((row['available'] is None and row['origin'] == 'unassigned') or
                (row['available'] is not None and row['origin'] != 'unassigned' and row['source_refs'] and row['basis'].strip()),
                '已赋值物理状态须有明确来源和依据；未知不得伪装为已登记')
        result[pid] = deepcopy(row)
    require(set(result) == set(equipment), '物理状态必须恰好覆盖本次装备，缺失请显式登记null')
    return result


def view_id(component, role):
    return 'scoped-role-' + digest([component, role])[:24]


def _project(evidence, physical_states, max_checks):
    scoped = evidence['scoped_report']['scoped_input']
    source = evidence['input_snapshot']['scope_request']['source']
    states = validate_states(physical_states, {e['id'] for e in scoped['equipment']})
    original = source['scene']
    by_component = {c['id']: (e, c) for e in scoped['equipment'] for c in e['components']}
    views, owners, aliases = [], {}, defaultdict(list)
    with knowledge_context(original):
        graph = load_capability_ontology()
        for row in evidence['components']:
            grouped = defaultdict(list)
            for cap in row['proven_capabilities']:
                roles = [r for r in CAPABILITY_TYPES if capability_binding(r, cap, ontology=graph)['status'] == 'mapped']
                require(len(roles) == 1, '能力须能确定唯一候选角色，不按旧标签生成：' + cap)
                grouped[roles[0]].append(cap)
            equipment, component = by_component[row['component_id']]
            for role, caps in sorted(grouped.items()):
                cid = view_id(component['id'], role)
                owners[cid] = dict(component_id=component['id'], physical_id=equipment['id'], role=role)
                aliases[component['id']].append(cid)
                views.append(dict(id=cid, role=role, available=component['enabled'],
                    attributes={**deepcopy(equipment['attributes']), **deepcopy(component['attributes']), 'physical_id': equipment['id']},
                    metrics=None, **deepcopy(equipment['resources']),
                    source_refs=deepcopy(component['legacy_metadata']['source_refs']),
                    blocking_issue_ids=deepcopy(component['legacy_metadata']['blocking_issue_ids']),
                    proven_capabilities=sorted(caps)))
    # The candidate role is an assignment choice derived from a capability's
    # canonical category. It is never fed back into the neutral OWL input.
    doc = deepcopy(original)
    doc['artifacts'] = views
    doc['contexts'] = [dict(deepcopy(c), artifact=cid) for c in original.get('contexts', []) for cid in aliases[c['artifact']]]
    projected_types = [dict(artifact=v['id'], input_kind='scoped_component_HermiT_evidence',
        inferred_types=evidence['owl_reasoning']['types'].get(str(scene_uri('artifact', owners[v['id']]['component_id'])), []),
        evidence_subject=str(scene_uri('artifact', owners[v['id']]['component_id'])),
        source_report_sha256=evidence['result_sha256'], role=v['role'], role_basis='canonical_capability_category') for v in views]
    inference = dict(engine='projection_of_actual_scoped_HermiT_results', artifacts=projected_types,
                     relations=dict(capabilities={v['id']: v['proven_capabilities'] for v in views}))
    owl = deepcopy(evidence['owl_reasoning'])
    owl['source_refs'] = list(dict.fromkeys(original['knowledge']['source_refs'] + scoped['scoping_policy']['source_refs']))
    owl['data_projection'] = [dict(deepcopy(p), owner=cid, source_component=p['owner']) if p['kind'] == 'artifact' else deepcopy(p)
                             for p in owl['data_projection'] for cid in (aliases[p['owner']] if p['kind'] == 'artifact' else [None])]
    config = deepcopy(source['config'])
    prepare_execution(original, config)
    original_metrics = config['execution']['member_metrics']
    config['execution']['member_metrics'] = [dict(deepcopy(m), artifact=cid) for m in original_metrics
        for cid in aliases[m['artifact']] if owners[cid]['role'] == ACTIVITY_ROLES[m['activity']]]
    link_trace, links, unassigned_links = [], [], []
    for link in scoped['component_links']:
        projected = 0
        for a in aliases[link['from']]:
            for b in aliases[link['to']]:
                # Original permissions were authored in a role/component scope.
                # New roles need an explicit permission review, not inheritance.
                if any(owners[cid]['role'] != by_component[owners[cid]['component_id']][1]['legacy_metadata']['role'] for cid in (a, b)):
                    continue
                links.append(dict(deepcopy(link), **{'from': a, 'to': b}))
                link_trace.append(dict(candidate_from=a, candidate_to=b, component_from=link['from'], component_to=link['to'],
                                       source_link=deepcopy(link)))
                projected += 1
        if not projected:
            unassigned_links.append(deepcopy(link))
    require(not config['execution']['relay_metrics'] and not config['execution']['routing']['routes']
            and not config['execution'].get('local_handoffs'), '本步只适配原案例显式直连及原直接时延策略')
    doc['links'] = links
    # Keep the declared old zero/direct delay as source evidence, rather than
    # guessing a new latency from shared identity or geometry.
    latency_basis = deepcopy(config['execution']['routing'])
    legacy_mapping, _ = prepare(source['mapping'], source['config'])
    with knowledge_context(original):
        legacy_doc, legacy_inference = prepare_artifacts(original, owl_result=evidence['legacy_owl_reasoning'])
    tasks = {t['id']: t for t in original['tasks']}
    stages, comparisons, planning, transitions = [], [], [], []
    checks, transition_complete = 0, True
    for job in source['jobs']:
        request = deepcopy(job['request'])
        request['search']['mode'] = 'enumerate_bounded'
        problem = prepare_problem(job['catalog'], request)
        search = SearchSession(problem).run(max_candidates=config['budgets']['flows_per_task'])
        planning.append(dict(task=job['task_id'], search_status=search['search_status'],
                             unknown_conditions_seen=search['unknown_conditions_seen'], flow_count=len(search['candidates'])))
        for flow in search['candidates']:
            compiled, trace = compile_tuple([job], [flow], original, legacy_mapping)
            require(compiled is not None, '实际流程无法适配原环节规则：' + str(trace))
            template = compiled['knowledge']['sequences_inline']['templates'][0]
            previous = None
            for step in template['steps']:
                caps = step['capabilities']
                with knowledge_context(original):
                    rows = contributions(tasks[job['task_id']], step, caps, doc, inference, owl)
                    old_rows = contributions(tasks[job['task_id']], step, caps, legacy_doc, legacy_inference, evidence['legacy_owl_reasoning'])
                enriched, ready = [], []
                for row in rows:
                    cid = row['artifact']
                    owner, state = owners[cid], states[owners[cid]['physical_id']]
                    business = ('fail' if any(s == 'fail' for s in row['capabilities'].values()) else
                                'pass' if row['capabilities'] and all(s == 'pass' for s in row['capabilities'].values()) else 'unknown')
                    metric_result, metric_issue = None, None
                    if business == 'pass':
                        try:
                            stage = dict(activity=step['activity'], required_capabilities=caps)
                            metric_result = dict(member=metric(config, stage, cid, include_accuracy=True), fusion=metric(config, stage))
                        except ValueError as exc:
                            metric_issue = str(exc)
                    status = ('fail' if business == 'fail' or state['available'] is False else
                              'unknown' if business == 'unknown' or state['available'] is None or metric_issue else 'pass')
                    enriched.append(dict(candidate_id=cid, **owner, business_status=business, readiness_status=status,
                                         physical_state=state, metrics=metric_result, metric_issue=metric_issue, business_evidence=row))
                    if status == 'pass':
                        ready.append(cid)
                key = dict(task=job['task_id'], flow=flow['candidate_id'], step=step['id'], activity=step['activity'], role=step['role'])
                new_pass = sorted({r['component_id'] for r in enriched if r['business_status'] == 'pass'})
                old_pass = sorted(r['artifact'] for r in old_rows if r['capabilities'] and all(s == 'pass' for s in r['capabilities'].values()))
                comparisons.append(dict(**key, original_component_domain=old_pass, new_component_domain=new_pass,
                                        added=sorted(set(new_pass)-set(old_pass)), removed=sorted(set(old_pass)-set(new_pass))))
                stage_record = dict(**key, required_capabilities=caps, rows=enriched, ready_candidates=ready)
                stages.append(stage_record)
                if previous is not None:
                    for a in previous['ready_candidates']:
                        for b in ready:
                            if checks >= max_checks:
                                transition_complete = False
                                continue
                            checks += 1
                            plans = [dict(hub=cid, members=[cid]) for cid in (a, b)]
                            requests = edge_requests(plans[0], plans[1], step['incoming_relation'])
                            edges = checked_edges(requests, {(l['from'], l['to']): l for l in links},
                                                  source['mapping']['communication_model'], config['execution'])
                            status = 'fail' if any(e['status'] == 'fail' for e in edges) else 'unknown' if any(e['status'] == 'unknown' for e in edges) else 'pass'
                            transitions.append(dict(task=job['task_id'], flow=flow['candidate_id'],
                                from_step=previous['step'], to_step=step['id'], candidate_from=a, candidate_to=b,
                                component_from=owners[a]['component_id'], component_to=owners[b]['component_id'],
                                incoming_relation=step['incoming_relation'], status=status, evidence=edges))
                previous = stage_record
    return dict(role_views=views, candidate_identity=owners, stages=stages, domain_comparison=comparisons,
                planning=planning, adapted_member_metrics=config['execution']['member_metrics'],
                link_trace=link_trace, unassigned_links=unassigned_links, transitions=transitions,
                transition_checks=checks, transition_checks_complete=transition_complete,
                direct_latency_basis=latency_basis, physical_states=states,
                preserved_constraints={k: deepcopy(original.get(k)) for k in ('contexts', 'resource_groups', 'dependencies')})


def run(payload):
    require(isinstance(payload, dict) and set(payload) == {'format_version', 'owl_request', 'physical_states', 'max_transition_checks'}
            and payload['format_version'] == VERSION, '筛选适配请求字段或版本错误')
    require(type(payload['max_transition_checks']) is int and 1 <= payload['max_transition_checks'] <= 100000, '关系检查预算须在1到100000之间')
    digest(payload)
    evidence = owl_run(payload['owl_request'])
    projection = _project(evidence, payload['physical_states'], payload['max_transition_checks'])
    rows = [r for s in projection['stages'] for r in s['rows']]
    result = dict(format_version='physical-scoped-screening-report-1.0', status='screening_compared', executable=False,
                  input_snapshot=deepcopy(payload), owl_evidence=evidence, projection=projection,
                  summary=dict(role_views=len(projection['role_views']), stages=len(projection['stages']), screening_rows=len(rows),
                               flow_search_complete=all(p['search_status'] == 'exhausted' and not p['unknown_conditions_seen'] for p in projection['planning']),
                               readiness_counts=dict(Counter(r['readiness_status'] for r in rows)),
                               domain_differences=sum(bool(c['added'] or c['removed']) for c in projection['domain_comparison']),
                               projected_links=len(projection['link_trace']), adapted_member_metrics=len(projection['adapted_member_metrics']),
                               transition_status_counts=dict(Counter(t['status'] for t in projection['transitions']))),
                  comparison=dict(business_domains_match=not any(c['added'] or c['removed'] for c in projection['domain_comparison']),
                                  chain_comparison='not_run', score_comparison='not_run', primary_standby_comparison='not_run'),
                  limitations=['Business domains compare component enablement and original rules; final readiness also checks explicit physical states and metrics.',
                               'Only individual adjacent pairs are checked; not a complete chain or network resource feasibility proof.',
                               'Original role-scoped permissions are not extended to newly derived roles; missing permissions remain unproven.'])
    result['result_sha256'] = digest(result)
    return result


def verify(result):
    require(digest({k:v for k,v in result.items() if k!='result_sha256'}) == result['result_sha256'], '筛选报告摘要不一致')
    require(run(result['input_snapshot']) == result, '实际推理及原筛选器重放与报告不一致')
    return dict(status='passed', method='fresh_HermiT_and_existing_screening_replay', chain_verification='not_run', scoring='not_run')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    require(not args.output_dir.exists(), '请使用新输出目录')
    payload = example() if args.input is None else read_knowledge_json(args.input.read_text(encoding='utf8'))
    result = run(payload)
    check = verify(result)
    write_bundle(args.output_dir, {'request.json': dumps(payload), 'report.json': dumps(result), 'verification.json': dumps(check)})
    print(dumps(dict(summary=result['summary'], comparison=result['comparison'], verification=check)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

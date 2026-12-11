"""Opt-in fifteen-case normal-chain and primary/standby migration comparison.

Reuses original feasibility, scoring, joint selection and static standby code.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from design.engine import validate_document
from design.plans import reuse_identities, PHYSICAL_RESOURCE_MODE
from design.vocabulary import ARTIFACT_TYPES, KW
from design.knowledge import read_knowledge_json
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from .contracts import require
from .physical_scoped_screening import example as screening_example, run as screening_run
from .team_feasibility import run_teams
from .team_verify import verify_teams
from .team_optimization import run_team_optimization
from .team_optimization_verify import verify_team_optimization
from .physical_chains import resource_audit

VERSION = 'physical-scoped-migration-request-1.0'


def example():
    return dict(format_version=VERSION, screening_request=screening_example(), mode='optimize',
                max_network_nodes=1000000, max_reference_combinations=100000)


def compile_inputs(screening):
    source = screening['input_snapshot']['owl_request']['scope_request']['source']
    projection = screening['projection']
    unknown = [dict(task=s['task'], step=s['step'], component=r['component_id'], reason=r['metric_issue'] or 'unknown_physical_or_business_input')
               for s in projection['stages'] for r in s['rows'] if r['readiness_status'] == 'unknown']
    if unknown:
        return None, None, unknown
    require(screening['summary']['flow_search_complete'], '流程搜索未完成声明范围，先解决覆盖问题再进行迁移对照')
    old = deepcopy(source)
    states = projection['physical_states']
    for a in old['scene']['artifacts']:
        state = states[a['attributes']['physical_id']]['available']
        if state is False:
            a['available'] = False
    scene = deepcopy(source['scene'])
    scene['scope'] = 'Explicit scoped component evidence -> role assignments; normal primary/standby migration experiment'
    owners = projection['candidate_identity']
    aliases = defaultdict(list)
    artifacts, relations = [], []
    for raw in projection['role_views']:
        row = deepcopy(raw)
        owner = owners[row['id']]
        require(not {'source_component_id', 'physical_proven_capabilities'} & set(row['attributes']), '迁移保留字段冲突')
        caps = row.pop('proven_capabilities')
        row['attributes'].update(source_component_id=owner['component_id'], physical_proven_capabilities=caps)
        row['ontology_types'] = [str(ARTIFACT_TYPES[row['role']])]
        row['available'] = row['available'] and states[owner['physical_id']]['available'] is True
        aliases[owner['component_id']].append(row['id'])
        artifacts.append(row)
        for cap in caps:
            relations.append(dict(subject=dict(kind='artifact', id=row['id']), predicate=str(KW.hasCapability),
                                  object=dict(kind='capability', id=cap), blocking_issue_ids=[],
                                  source_refs=['scoped-HermiT-evidence:' + screening['owl_evidence']['result_sha256']]))
    scene.update(artifacts=artifacts, ontology_relations=relations,
                 contexts=[dict(deepcopy(c), artifact=cid) for c in source['scene'].get('contexts', []) for cid in aliases[c['artifact']]],
                 links=[dict(deepcopy(row['source_link']), **{'from': row['candidate_from'], 'to': row['candidate_to']}) for row in projection['link_trace']])
    scene['resource_groups'] = []
    for group in source['scene'].get('resource_groups', []):
        mapped = [cid for component in group['artifacts'] for cid in aliases[component]]
        if mapped:
            scene['resource_groups'].append(dict(deepcopy(group), artifacts=mapped))
    physical = defaultdict(list)
    for a in artifacts:
        physical[a['attributes']['physical_id']].append(a['id'])
    for pid, ids in physical.items():
        if len(ids) > 1 and not any(set(ids) <= set(g['artifacts']) for g in scene['resource_groups']):
            capacity = next(a['capacity'] for a in artifacts if a['id'] == ids[0])
            scene['resource_groups'].append(dict(id='scoped-physical-' + digest(pid)[:20], artifacts=ids, capacity=capacity))
    scene['policies'].update(physical_resource_mode=PHYSICAL_RESOURCE_MODE,
                             role_capability_projection='physical_evidence_v1', reuse_identity_scope='component')
    config = deepcopy(source['config'])
    config['execution']['member_metrics'] = deepcopy(projection['adapted_member_metrics'])
    # Original flags retain their original component/role-entry scope; resource
    # capacity, inventory and cooldown still belong to the physical equipment.
    reuse_identities(scene, [a['id'] for a in artifacts])
    validate_document(scene)
    return dict(jobs=deepcopy(source['jobs']), scene=scene, mapping=deepcopy(source['mapping']), config=config), old, []


def component_owners(team):
    return {a['id']: a['attributes'].get('source_component_id', a['id']) for a in team['input_snapshot']['scene']['artifacts']}


def normalize(value, owners):
    if isinstance(value, str):
        return owners.get(value, value)
    if isinstance(value, list):
        return [normalize(v, owners) for v in value]
    if isinstance(value, dict):
        return {owners.get(k, k): normalize(v, owners) for k, v in value.items()}
    return value


def chain_records(team):
    owners = component_owners(team)
    result = {}
    for cid, chain in team['candidates'].items():
        signature = dict(task=chain['task'], flow=chain['flow_id'], stages=[{
            k: normalize(stage[k], owners) for k in ('step_instance_id', 'activity', 'role', 'required_capabilities', 'members', 'capability_assignments', 'hub')
        } for stage in chain['plan']['steps']])
        key = digest(signature)
        require(key not in result, '出现同一组件执行链的多个未区分路由，需扩展比较签名')
        result[key] = dict(candidate_id=cid, signature=signature,
                           start_s=chain['start_s'], end_s=chain['end_s'],
                           schedule=deepcopy(chain['execution']['schedule']),
                           resource_usage=normalize(chain['plan']['resource_usage'], owners),
                           elapsed_s=chain['execution']['elapsed_s'])
    return result


def compare_chains(new, old):
    a, b = chain_records(new), chain_records(old)
    common = set(a) & set(b)
    mismatches = [key for key in sorted(common) if {k:v for k,v in a[key].items() if k!='candidate_id'} !=
                  {k:v for k,v in b[key].items() if k!='candidate_id'}]
    def networks(team, records):
        by_id = {r['candidate_id']: key for key, r in records.items()}
        return {tuple(sorted(by_id[cid] for cid in ids)) for ids in team['feasible_networks']}
    an, bn = networks(new, a), networks(old, b)
    return dict(new_counts=dict(Counter(c['task'] for c in new['candidates'].values())),
                old_counts=dict(Counter(c['task'] for c in old['candidates'].values())),
                added=sorted(set(a)-set(b)), removed=sorted(set(b)-set(a)), arithmetic_mismatches=mismatches,
                new_feasible_networks=len(an), old_feasible_networks=len(bn),
                added_networks=len(an-bn), removed_networks=len(bn-an),
                candidate_coverage_complete=new['candidate_search_complete'] and old['candidate_search_complete'],
                network_coverage_complete=new['network_search_complete'] and old['network_search_complete'],
                same_chain_set=set(a)==set(b), same_feasible_network_set=an==bn)


def compare_scores(new, old):
    a, b = chain_records(new['source_report']), chain_records(old['source_report'])
    rows = []
    for key in sorted(set(a) & set(b)):
        ai, bi = a[key]['candidate_id'], b[key]['candidate_id']
        rows.append(dict(chain_key=key, task=a[key]['signature']['task'],
                         new_metrics=new['raw_metrics'][ai]['metrics'], old_metrics=old['raw_metrics'][bi]['metrics'],
                         new_score=new['evaluation']['candidates'][ai]['score'], old_score=old['evaluation']['candidates'][bi]['score']))
    selected = lambda report, records: sorted(key for key, row in records.items() if row['candidate_id'] in report['selected_candidate_ids'])
    # Full static-standby records retain original IDs/hashes; compare candidates'
    # physical members separately, not those implementation identifiers.
    backup_summary = lambda report: [dict(task=s['task_id'], stage=s['stage_index'],
        primary=s['primary']['physical_id'], standby=sorted(r['physical_id'] for r in s['standby']), complete=s['complete'])
        for s in report.get('primary_standby', {}).get('stages', [])]
    bounds=lambda report:{p['task_id']:dict(candidate_count=len(p['candidate_ids']),extrema=p['extrema']) for p in report['evaluation']['pools']}
    return dict(rows=rows, common_chain_count=len(rows), same_metric_pool_members=set(a)==set(b),
                same_frozen_bounds=bounds(new)==bounds(old), new_frozen_bounds=bounds(new), old_frozen_bounds=bounds(old),
                same_weights=new['weights']==old['weights'], same_raw_metrics=all(r['new_metrics']==r['old_metrics'] for r in rows),
                max_chain_score_difference=max((abs(r['new_score']-r['old_score']) for r in rows), default=0),
                same_selected_component_chains=selected(new,a)==selected(old,b),
                new_network_score=new['network']['score'] if new['network'] else None,
                old_network_score=old['network']['score'] if old['network'] else None,
                new_primary_standby=backup_summary(new), old_primary_standby=backup_summary(old),
                same_static_standby_physical_options=backup_summary(new)==backup_summary(old),
                interpretation='Tie-breaking IDs may differ; compare physical/component assignments and objective values. Static standby is not recovery.')


def retain_rejection_sample(team, limit=100):
    """Keep every chain/feasible set; bound only repetitive failed-set logs."""
    rejected=team['network_rejections']
    team['network_rejection_retention']=dict(total=len(rejected), retained=min(limit,len(rejected)),
        complete_record_sha256=digest(rejected), policy='first_records_only; search and independent exhaustive reference unchanged')
    team['network_rejections']=rejected[:limit]


def run(payload, *, observer=None):
    require(isinstance(payload, dict) and set(payload) == {'format_version', 'screening_request', 'mode', 'max_network_nodes', 'max_reference_combinations'}
            and payload['format_version'] == VERSION and payload['mode'] in ('chains', 'optimize'), '迁移对照输入字段或模式错误')
    for k, limit in [('max_network_nodes',1000000), ('max_reference_combinations',100000)]:
        require(type(payload[k]) is int and 1 <= payload[k] <= limit, '迁移对照预算无效：' + k)
    if observer:observer('scoped_screening')
    screening = screening_run(payload['screening_request'])
    new_input, old_input, blockers = compile_inputs(screening)
    result = dict(format_version='physical-scoped-migration-report-1.0', input_snapshot=deepcopy(payload), screening=screening,
                  status='blocked' if blockers else 'chains_compared', blockers=blockers,
                  new_team=None, old_team=None, chain_comparison=None,
                  new_optimization=None, old_optimization=None, score_comparison=None,
                  verification={}, recovery_fdna='not_run', global_optimality='not_proven')
    if not blockers:
        require(new_input['config'].get('organization_mode') == 'primary_standby', '本对照入口要求明确保留原主备用语义')
        if observer:observer('new_chains_and_resources')
        new = run_teams(**new_input);retain_rejection_sample(new)
        if observer:observer('legacy_chains_and_resources')
        old = run_teams(**{k:old_input[k] for k in ('jobs','scene','mapping','config')});retain_rejection_sample(old)
        if observer:observer('independent_chain_verification')
        checks = dict(new=verify_teams(new), old=verify_teams(old))
        require(all(v['status']=='passed' for v in checks.values()), '新旧完整链独立核验失败：'+str(checks))
        result.update(new_team=new, old_team=old, chain_comparison=compare_chains(new,old), verification=dict(chains=checks,physical_resources=resource_audit(new)))
        if payload['mode'] == 'optimize' and new['candidates'] and old['candidates']:
            if observer:observer('new_scoring_and_joint_selection')
            no = run_team_optimization(new, max_network_nodes=payload['max_network_nodes'])
            if observer:observer('legacy_scoring_and_joint_selection')
            oo = run_team_optimization(old, max_network_nodes=payload['max_network_nodes'])
            if observer:observer('independent_score_and_optimum_reference')
            checks = dict(new=verify_team_optimization(no,max_reference_combinations=payload['max_reference_combinations']),
                          old=verify_team_optimization(oo,max_reference_combinations=payload['max_reference_combinations']))
            require(all(v['status']=='passed' for v in checks.values()), '新旧评分独立核验失败：'+str(checks))
            result.update(status='optimization_compared', new_optimization=no, old_optimization=oo)
            result['verification']['optimization'] = checks
            if 'evaluation' in no and 'evaluation' in oo:
                result['score_comparison'] = compare_scores(no,oo)
    result['result_sha256'] = digest(result)
    return result


def verify(result):
    require(digest({k:v for k,v in result.items() if k!='result_sha256'}) == result['result_sha256'], '迁移报告摘要不一致')
    require(result['format_version']=='physical-scoped-migration-report-1.0' and result['global_optimality']=='not_proven'
            and result['recovery_fdna']=='not_run', '迁移报告范围或结论错误')
    if result['input_snapshot']['mode']=='chains':
        require(result['new_optimization'] is None and result['old_optimization'] is None and result['score_comparison'] is None, '仅成链模式不能声称已评分')
    fresh = screening_run(result['input_snapshot']['screening_request'])
    require(fresh == result['screening'], '前置实际能力及筛选证据不一致')
    ni, oi, blockers = compile_inputs(fresh)
    require(blockers == result['blockers'], '输入阻塞条件不一致')
    if blockers:
        require(result['status']=='blocked' and all(result[k] is None for k in ('new_team','old_team','new_optimization','old_optimization','chain_comparison','score_comparison')), '未知输入不能生成已通过链或分数')
        return dict(status='passed', scope='blocked_input_only')
    require(result['new_team']['input_snapshot']==ni and result['old_team']['input_snapshot']=={k:oi[k] for k in ('jobs','scene','mapping','config')}, '链输入没有绑定实际组件证据或原场景')
    checks={}
    for name,team in [('new',result['new_team']),('old',result['old_team'])]:
        check=verify_teams(team);require(check['status']=='passed', '完整链重建核验失败：'+str(check));checks[name]=check
        retention=team['network_rejection_retention']
        require(retention['retained']==len(team['network_rejections'])==min(100,retention['total']), '拒绝记录保留计数错误')
    require(result['verification']['chains']==checks and result['verification']['physical_resources']==resource_audit(result['new_team']), '独立链或物理台账核验记录不一致')
    require(result['chain_comparison']==compare_chains(result['new_team'],result['old_team']), '完整链／资源可行网对照不一致')
    optimization_checks={}
    for key,team_key,name in [('new_optimization','new_team','new'),('old_optimization','old_team','old')]:
        if result[key] is not None:
            require(result[key]['source_report']==result[team_key], '评分未绑定本次可行链')
            check=verify_team_optimization(result[key],max_reference_combinations=result['input_snapshot']['max_reference_combinations'])
            require(check['status']=='passed','评分／联合选择重建核验失败：'+str(check))
            require(result[key]['weights']==result[team_key]['input_snapshot']['scene']['weights'] and
                    result[key]['search_scene']['policies']['max_network_search_nodes']==result['input_snapshot']['max_network_nodes'], '评分权重或搜索预算未绑定请求')
            optimization_checks[name]=check
    if optimization_checks:require(result['verification']['optimization']==optimization_checks,'评分核验记录不一致')
    if result['input_snapshot']['mode']=='chains':
        require(result['status']=='chains_compared' and result['new_optimization'] is None and result['old_optimization'] is None and result['score_comparison'] is None, '仅成链模式不能声称已评分')
    elif result['new_team']['candidates'] and result['old_team']['candidates']:
        require(result['status']=='optimization_compared' and result['new_optimization'] is not None and result['old_optimization'] is not None, '评分模式未生成对应评分记录')
    if result['score_comparison'] is not None:
        require(result['score_comparison']==compare_scores(result['new_optimization'],result['old_optimization']), '评分对照不一致')
    return dict(status='passed', scope='actual_scoped_evidence_binding_and_original_independent_chain_score_verifiers',
                static_standby_not_recovery=True, recovery_fdna='not_run')


def public_view(result):
    """Small browser view; full evidence is exported as a separate artifact."""
    team, optimized=result['new_team'], result['new_optimization']
    rows=[]
    if team is not None:
        artifacts={a['id']:a for a in team['input_snapshot']['scene']['artifacts']}
        scored=(optimized or {}).get('evaluation',{}).get('candidates',{})
        raw=(optimized or {}).get('raw_metrics',{})
        selected=set((optimized or {}).get('selected_candidate_ids',[]))
        for cid,c in team['candidates'].items():
            rows.append(dict(candidate_id=cid,task=c['task'],
                stages=[dict(activity=s['activity'],components=[artifacts[n]['attributes']['source_component_id'] for n in s['members']],
                             physical=[artifacts[n]['attributes']['physical_id'] for n in s['members']]) for s in c['plan']['steps']],
                start_s=c['start_s'],end_s=c['end_s'],metrics=raw.get(cid,{}).get('metrics'),
                score=scored.get(cid,{}).get('score'),selected=cid in selected))
        rows.sort(key=lambda r:(r['task'],-r['score'] if r['score'] is not None else 0,r['candidate_id']))
    return dict(format_version='physical-scoped-migration-web-1.0',status=result['status'],
                report_sha256=result['result_sha256'],blockers=result['blockers'],
                chain_comparison=result['chain_comparison'],
                score_comparison={k:v for k,v in (result['score_comparison'] or {}).items() if k!='rows'} or None,
                chains=rows,network=(optimized or {}).get('network'),
                optimality=(optimized or {}).get('optimality','not_run'),global_optimality=result['global_optimality'],
                verification=result['verification'],recovery_fdna=result['recovery_fdna'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path);parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();require(not args.output_dir.exists(),'请使用新输出目录')
    payload=example() if args.input is None else read_knowledge_json(args.input.read_text(encoding='utf8'))
    result=run(payload,observer=lambda stage:print(stage,flush=True))
    print('binding_and_final_verification',flush=True);check=verify(result)
    write_bundle(args.output_dir,{'request.json':dumps(payload),'report.json':dumps(result),'verification.json':dumps(check)})
    print(dumps(dict(status=result['status'],chains=result['chain_comparison'],scores={k:v for k,v in (result['score_comparison'] or {}).items() if k!='rows'},verification=check)))
    return 0


if __name__=='__main__':raise SystemExit(main())

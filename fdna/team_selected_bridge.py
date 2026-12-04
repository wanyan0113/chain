"""Adapt a verified selected team plan with exactly one member per stage.

This changes report shape only. The existing explicit product mapping review
is still required before any capability dependency can be exported.
"""
from copy import deepcopy

from .model import ModelError
from .structure import digest


def selected_team_report(report):
    from task_flow.team_optimization_verify import verify_team_optimization
    audit = verify_team_optimization(report)
    if audit.get('status') != 'passed':
        raise ModelError('上游成员计划独立核验失败：'+str(audit))
    selected=report.get('selected_candidate_ids', [])
    if not selected or set(selected)!=set(report.get('network',{}).get('chains',[])) or len(selected)!=len(set(selected)):
        raise ModelError('最终选中链与网络不一致')
    source=report['source_report']; tasks={}
    for cid in selected:
        chain=source['candidates'][cid];plan=chain['plan'];steps=[];members={r:[] for r in ('insight','coordination','manifestation')}
        for step in plan['steps']:
            own=step['members'];role=step['role']
            if len(own)!=1 or role not in members or step.get('internal_connections'):
                raise ModelError('仅适配每环节一个成员，不支持同环节多成员融合')
            subject=own[0]
            steps.append(dict(id=step['step_instance_id'],activity=step['activity'],role=role,artifact=subject))
            if subject not in members[role]:members[role].append(subject)
        connections=[];evidence=[]
        for a,b in zip(steps,steps[1:]):
            if a['artifact']==b['artifact']:raise ModelError('相邻环节同一成员需要另行建模')
            links=[e for e in plan['connections'] if e['from_member']==a['artifact'] and e['to_member']==b['artifact'] and e['status']=='pass' and e['relation']=='communication']
            if not links:raise ModelError('相邻环节缺少已验证通信证据')
            # Routed communication must not silently become a direct dependency channel.
            messages=[m for m in chain.get('execution',{}).get('messages',[]) if m['from_member']==a['artifact'] and m['to_member']==b['artifact']]
            if any(m['route'].get('via') for m in messages):raise ModelError('本适配器暂不将中继路径转成直接连接')
            connections.append(dict(**{'from':a['artifact'],'to':b['artifact']},relation='communication'))
            evidence.append(dict(**{'from':a['artifact'],'to':b['artifact']},communicates=True,blocking_issue_ids=[],source_refs=['verified_team_plan'],original_evidence=deepcopy(links)))
        converted=dict(id=cid,artifacts={s['id']:s['artifact'] for s in steps},
                       plan=dict(mode='ordered_steps',steps=steps,members=members,connections=connections),link_evidence=evidence)
        tasks.setdefault(chain['task'],[]).append(converted)
    return dict(status='complete',network=dict(chains=list(selected)),tasks=[dict(task=t,chains=cs) for t,cs in sorted(tasks.items())],
                provenance=dict(source_kind='verified_team_optimization_single_member_stages',source_sha256=digest(report),
                                source_verification=audit,knowledge_engine=source.get('knowledge',{}).get('engine'),
                                mapping_review_required=True,empirical_dependencies_established=False))

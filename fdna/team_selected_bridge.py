"""Adapt a verified selected team plan with exactly one member per stage.

This changes report shape only. Optional capability evidence comes from the
selected stage's verified ontology analysis, never from role-name guesses.
Explicit dependency review is still required before export.
"""
from copy import deepcopy

from .model import ModelError
from .structure import digest


def selected_team_report(report, *, capability_evidence=False, physical_identity=False):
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
        if capability_evidence:
            analyses=[a for a in source['analyses'] if cid in a['candidate_ids']]
            if len(analyses)!=1 or analyses[0]['owl_reasoning']['status']!='passed':
                raise ModelError('已选链缺少唯一且通过推理的本体分析')
            analysis=analyses[0]; selection=[]
            for step,original in zip(steps,plan['steps']):
                stages=[s for s in analysis['stages'] if s['step']['id']==step['id']]
                if len(stages)!=1 or stages[0]['required_capabilities']!=original['required_capabilities']:
                    raise ModelError('环节能力需求与本体分析不一致')
                caps=original['required_capabilities']
                rows=[r for r in stages[0]['contributions'] if r['artifact']==step['artifact']]
                available=analysis['ontology_inference']['relations']['capabilities'].get(step['artifact'],[])
                if len(rows)!=1 or not caps or any(rows[0]['capabilities'].get(c)!='pass' or c not in available for c in caps):
                    raise ModelError('已选成员缺少通过筛选的本体能力证据')
                step['required_capabilities']=deepcopy(caps)
                selection.append(dict(step=step['id'],artifact=step['artifact'],accepted=True,
                                      ontology_capabilities=deepcopy(available),
                                      ontology_evidence=deepcopy(rows[0]['ontology_evidence'])))
        converted=dict(id=cid,artifacts={s['id']:s['artifact'] for s in steps},
                       plan=dict(mode='ordered_steps',steps=steps,members=members,connections=connections),link_evidence=evidence)
        tasks.setdefault(chain['task'],[]).append(converted)
        if capability_evidence:
            converted['capability_selection']=selection
    result=dict(status='complete',network=dict(chains=list(selected)),tasks=[dict(task=t,chains=cs) for t,cs in sorted(tasks.items())],
                provenance=dict(source_kind='verified_team_optimization_single_member_stages',source_sha256=digest(report),
                                source_verification=audit,knowledge_engine=source.get('knowledge',{}).get('engine'),
                                mapping_review_required=True,empirical_dependencies_established=False))
    if capability_evidence:
        for task in result['tasks']:
            task['selection']=[row for chain in task['chains'] for row in chain.pop('capability_selection')]
        result['provenance']['capability_evidence']='selected_stage_requirements_and_passed_ontology_contributions'
    if physical_identity:
        from task_flow.physical_identity import registry
        result['physical_identity'] = registry(report['search_scene'])
    return result

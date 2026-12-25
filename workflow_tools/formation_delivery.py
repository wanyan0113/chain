"""Read-only v1.1 delivery snapshot. Never acquire a writer lock or publish."""
import argparse
import json
from pathlib import Path

from .formation_runtime import parse, file_hash, within, verify, require
from .formation_readiness import launch_readiness
from .score_audit_controller import business_scope, identity, pointer
from . import score_audit as audit


def read(path):
    return parse(path.read_bytes())


def stage(root, commit, name):
    row = commit['stages'][name]
    folder = within(root, row['revision'])
    require(folder.parent == root/'stages'/name, 'wrong revision')
    require(file_hash(folder/'publication_manifest.json') == row['publication_sha256'],
            'publication digest changed')
    verify(folder, ['acceptance.json', *row['required']])
    receipt = read(folder/'acceptance.json')
    require(receipt['stage']==name and receipt['run_id']==commit['run_id'] and
            row['status'] in ('completed','completed_with_warnings') and
            all(receipt[k]==row[k] for k in ('revision','signature','required','status','warnings')),
            'stage acceptance differs')
    for parent, ref in row['signature']['parents'].items():
        require(ref==pointer(commit['stages'][parent]),'parent revision changed')
    return folder


def payload(commit, folders, name, file):
    key = 'payload/'+file+'.json'
    require(key in commit['stages'][name]['required'],'unbound '+key)
    return read(folders[name]/key)


def audit_state(root, commit, config, folders, reasons):
    if 'score_audit' not in commit:
        require('score_audit' not in commit['stages'] and not (root/'audit-v1.1').exists()
                and all('audit_plan' not in row['signature']['inputs'] for row in commit['stages'].values()),
                'audit plan missing')
        return 'not_requested'
    state = commit['score_audit']
    plan = state['plan']
    tasks = config['tasks']
    require(plan['version']=='score-audit-1.1' and plan['tasks']==tasks and plan['run_id']==commit['run_id'] and
            plan['checks']==['S-11','S-12'] and plan['config_hash']==audit.fingerprint(config),
            'audit scope differs')
    if state['pending'] is not None:
        reasons.append('unsettled_reservation')
        return 'incomplete'
    bindings, events, revisions = {}, {}, {}
    for task in tasks:
        parent, score = f'task/{task}/native', f'task/{task}/score'
        if score not in commit['stages']:
            reasons.append('score_pending:'+task)
            continue
        for name in (parent,score):
            revisions[name]=pointer(commit['stages'][name])
        digest = file_hash(folders[parent]/'payload/team_report.json')
        bindings[task]=dict(revision=revisions[parent]['revision'],sha256=digest)
        signature=commit['stages'][score]['signature']
        require(signature['parents'].get(parent)==revisions[parent] and
                signature['inputs']['audit_plan']==audit.fingerprint(plan) and
                signature['inputs']['source']==bindings[task] and
                payload(commit,folders,score,'source_binding')['native_report_sha256']==digest,
                'source binding differs:'+task)
        if 'payload/audit_events.json' not in commit['stages'][score]['required']:
            reasons.append('missing_events:'+task)
            continue
        event=payload(commit,folders,score,'audit_events')
        require(event==dict(task=task,revision=revisions[score]['revision'],native_sha256=digest,
                run_id=commit['run_id'],code=plan['code'],spans=event['spans']),'event identity differs')
        events[task]=event['spans']
    if not state['ledger']:
        require('score_audit' not in commit['stages'] and not (root/'audit-v1.1').exists(),
                'ledger binding missing')
        if set(bindings)!=set(tasks):
            return 'blocked'
        if len(events)==len(tasks):
            reasons.append('audit_pending')
        return 'incomplete'
    work=root/'audit-v1.1'
    ledger=work/'ledger.json'
    require(file_hash(ledger)==state['ledger'],'ledger digest changed')
    book=read(ledger)
    contract=book['contract']
    require(contract['config_hash']==audit.fingerprint(plan) and contract['inputs']==bindings
            and contract['business_revisions']==revisions and contract['limits']==plan['limits']
            and len(events)==len(tasks),
            'ledger bindings differ')
    if book['reservation'] is not None:
        reasons.append('unsettled_reservation')
        return 'incomplete'
    gate=audit.delivery(work,contract,'passed')['audit']
    if gate!='passed':
        reasons.extend(r['task']+':'+r['reason'] for r in book['attempts'] if r['status']!='passed')
        return gate
    if 'score_audit' not in folders:
        reasons.append('audit_uncommitted')
        return 'incomplete'
    row=commit['stages']['score_audit']
    snapshot=dict(plan=plan,inputs=bindings,stages=revisions)
    require('evidence.json' in row['required'] and row['signature']['inputs']==snapshot and
            row['signature']['parents']==revisions and read(folders['score_audit']/'evidence.json')==
            dict(snapshot=snapshot,ledger_sha256=state['ledger'],attempts=book['attempts']),
            'unbound audit evidence')
    latest={r['task']:r for r in book['attempts']}
    require(set(events)==set(tasks),'diagnostic coverage differs')
    for task in tasks:
        name=f'task/{task}/score'
        row=latest[task]
        require(row['events']==events[task] and row['active_processes']==row['exit_code']==0 and
                row['official_hash']==audit.fingerprint(dict(
                    registry=payload(commit,folders,name,'member-metrics'),
                    raw_metrics=payload(commit,folders,name,'raw_metrics'),
                    evaluation=payload(commit,folders,name,'evaluation'))),'score evidence differs:'+task)
    return 'passed'


def check_final(root, commit, expected, scope):
    final=commit['final']
    target=within(root,final['path'])
    require(target.parent==root and target.name.startswith('run_manifest-') and
            file_hash(target)==final['sha256'],'final manifest digest differs')
    report=read(target)
    integrity=report['execution_integrity']
    require(report['format_version']=='formation-run-manifest-1.0' and
            report['run_id']==commit['run_id'] and report['stages']==commit['stages'] and
            set(report['stages'])==expected and integrity['status'] in ('completed','completed_with_warnings')
            and integrity['required_stages_complete'] is True and integrity['evidence_verified'] is True
            and not integrity['blockers'],'final coverage differs')
    require({item['stage']:set(item['parents']) for item in report['plan']}==
            {n:set(r['signature']['parents']) for n,r in report['stages'].items()} and
            len(report['plan'])==len(expected) and all(len(item['parents'])==len(set(item['parents']))
            for item in report['plan']),'manifest parent coverage differs')
    if scope=='joint_network':
        require(report['research_conclusion']['requested_scope']=='through_joint_network','endpoint differs')
    return True


def summary(directory):
    root=Path(directory).resolve()
    authority=root/'commit.json'
    reasons=[]
    result=dict(business='incomplete',audit='incomplete',scoring='incomplete',published=False,final_valid=False,
                recovery='manual_review',committed_stages=[],blockers=reasons)
    errors=(OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,ArithmeticError)
    try:
        blob=authority.read_bytes()
        commit=parse(blob)
        require(commit['format_version']=='formation-run-commit-1.0','unsupported authority version')
        stages=commit['stages']
        definition=commit['experiment_definition']
        scope=definition.get('until') or ('interactive_point' if 'interactive_query' in definition else 'full')
        audited='score_audit' in commit
        result.update(run_id=commit['run_id'],endpoint=scope,
                      mode='development_audit' if audited else 'production',
                      committed_stages=sorted(stages),final_present=commit['final'] is not None)
        folders={}
        for name in stages:
            try:
                folders[name]=stage(root,commit,name)
            except errors as exc:
                reasons.append(f'invalid_stage:{name}:{exc}')
        result['verified_stages']=sorted(folders)
        cfg=payload(commit,folders,'input_preflight','effective_config')
        require(cfg['tasks'] and len(set(cfg['tasks']))==len(cfg['tasks']) and
                cfg['tasks']==definition['tasks'] and cfg['experiment_id']==commit['experiment_id'],
                'configuration differs')
        if audited:
            require(commit['score_audit']['plan']['endpoint']==scope,'requested audit endpoint differs')
        result['scheduler']=definition['task_scheduler']
        result['task_count']=len(cfg['tasks'])
        required=business_scope(cfg,definition.get('until'))
        result['missing_stages']=sorted(required-stages.keys())
        scores=[f'task/{t}/score' for t in cfg['tasks']]
        reviews={s:payload(commit,folders,s,'verification')['status'] for s in scores if s in folders}
        result['scores_passed']=[s for s,v in reviews.items() if v=='passed']
        result['scoring']='passed' if len(result['scores_passed'])==len(scores) else 'incomplete'
        if 'failed' in reviews.values():
            result['scoring']='failed'
            result['business']='failed'
            reasons.append('score_failed')
        elif set(folders) >= required:
            joint=payload(commit,folders,'joint_network','verification')
            result['business']='passed' if (result['scoring']=='passed' and joint['status']=='passed'
                and joint['selected_task_coverage'] is True and joint['capacity_reference_match'] is True) else 'failed'
            result['search_optimality']=joint['network_search']['optimality']
            if result['business']=='failed':
                reasons.append('joint_verification_failed')
        elif required-stages.keys():
            reasons.append('business_scope_incomplete')
        else:
            result['business']='evidence_invalid'
        if 'score_audit' in stages and 'score_audit' not in folders:
            result['audit']='evidence_invalid'
        elif audited and any(name in stages and name not in folders for name in scores):
            result['audit']='evidence_invalid'
        else:
            try:
                result['audit']=audit_state(root,commit,cfg,folders,reasons)
            except errors as exc:
                result['audit']='evidence_invalid'
                reasons.append('invalid_audit:'+str(exc))
        if result['audit']=='failed':
            result['business']='review_required'
        if audited:
            required.add('score_audit')
        result['missing_stages']=sorted(required-stages.keys())
        if not result['final_present']:
            reasons.append('no_final')
        elif result['business']=='passed' and result['audit']==('passed' if audited else 'not_requested') and not reasons:
            try:
                result['final_valid']=check_final(root,commit,required,scope)
            except errors as exc:
                reasons.append('invalid_final:'+str(exc))
        else:
            reasons.append('invalid_final')
        result['published']=result['final_valid']
        ready=launch_readiness(cfg,root,resume=True)
        recovery=list(ready['blockers'])
        if audited:
            state=commit['score_audit']
            if state['plan']['code']!=identity():
                recovery.append('code_changed')
            if state['ledger'] and 'score_audit' not in stages:
                book=read(root/'audit-v1.1/ledger.json')
                limits=state['plan']['limits']
                if (len(book['attempts'])>=limits['attempts'] or
                        sum(r['seconds'] for r in book['attempts'])>=limits['seconds']):
                    recovery.append('review_remaining_budget')
        if any(s.startswith(('invalid_','missing_events:','unsettled_')) for s in reasons):
            recovery.append('inspect_evidence_or_budget')
        result['recovery_blockers']=recovery
        if result['published']:
            result['recovery']='not_needed'
        elif not recovery and result['audit']!='failed' and result['business']!='failed':
            result['recovery']='precheck_only'
        require(authority.read_bytes()==blob,'authority changed during inspection')
    except errors as exc:
        reasons.append('snapshot_unavailable:'+str(exc))
        result.update(published=False,final_valid=False,recovery='manual_review')
        if 'authority changed during inspection' in str(exc):
            return dict(business='incomplete',scoring='incomplete',audit='incomplete',
                        committed_stages=[],verified_stages=[],recovery='manual_review',
                        published=False,final_valid=False,blockers=['authority_changed'])
    return result


def explain(code):
    key,_,detail=code.partition(':')
    meanings={
        'missing_events':'评分诊断事件缺失，任务',
        'authority_changed':'读取中权威提交发生变化，请稍后重查',
        'audit_pending':'审计尚未开始',
        'audit_uncommitted':'审计证据尚未提交',
        'invalid_stage':'已提交阶段的证据校验失败',
        'invalid_final':'最终清单无效',
        'invalid_audit':'审计证据核对失败',
        'audit_gate':'附加审计未通过',
        'unsettled_reservation':'审计预算预留未结算',
        'business_scope_incomplete':'尚未完成请求范围内的业务阶段',
        'score_pending':'评分阶段尚未提交',
        'score_failed':'业务评分核验失败',
        'no_final':'权威提交没有最终指针',
        'snapshot_unavailable':'无法取得可信快照',
        'inspect_evidence_or_budget':'需检查证据或预算',
        'code_changed':'代码身份变化',
        'writer_or_child_process_state_uncertain':'写入者或子进程状态不确定',
        'unresolved_child_process_journal':'存在未确认退出的进程记录',
        'review_remaining_budget':'检查剩余审计预算',
    }
    return meanings.get(key,key)+('：'+detail if detail else '')


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('run',type=Path)
    cli.add_argument('--json',action='store_true',help='machine-readable snapshot')
    args=cli.parse_args()
    row=summary(args.run)
    if args.json:
        print(json.dumps(row,ensure_ascii=False,indent=2))
    else:
        labels=dict(passed='通过',incomplete='未完成',failed='失败',blocked='前置受阻',
                    evidence_invalid='证据失效',not_requested='未请求',review_required='待核查',
                    manual_review='需人工检查，禁止自动接管',not_needed='已交付，无需恢复',
                    precheck_only='只读预检未见阻断，恢复仍需总控复核',
                    joint_network='截至联合选网',full='全流程',interactive_point='交互单点',
                    production='生产',development_audit='开发审计')
        for key,title in [('mode','模式'),('endpoint','请求范围'),('scoring','任务评分'),
                          ('business','请求范围内业务'),('audit','附加审计'),('recovery','恢复')]:
            value=row.get(key,'未知')
            print(title+'：'+labels.get(value,value))
        print('已提交阶段（'+str(len(row['committed_stages']))+'）：'+', '.join(row['committed_stages']))
        if row.get('missing_stages'):
            print('尚未提交：'+', '.join(row['missing_stages']))
        if row.get('search_optimality'):
            print('选网证明状态：'+row['search_optimality'])
        print('最终发布：'+('有效 final' if row['published'] else
              '指针存在，未通过复核' if row.get('final_present') else
              '未发布，final 为空' if 'final_present' in row else '无法确认'))
        print('阻断原因：'+('；'.join(map(explain,row['blockers'])) or '无'))
        if row.get('recovery_blockers'):
            print('恢复限制：'+'；'.join(map(explain,row['recovery_blockers'])))
    return 0 if row['published'] else 2


if __name__=='__main__':
    raise SystemExit(main())

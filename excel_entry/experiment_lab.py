"""Local experiment presentation; orchestration only, existing engines do all reasoning."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import json
import math
import re
import subprocess
import sys
import time
import uuid
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / 'generated' / 'experiment-lab'
PRIMARY = ROOT / 'formation_generator/selected_small_case'
MULTI = ROOT / 'task_flow/examples/observatory_attribute'
ARCHIVE = ROOT / 'docs/task-flow/observatory-attribute/evidence/full-run.zip'
PRECISION = ROOT / 'task_flow/examples/precision_routes'
PRECISION_ARCHIVE = ROOT / 'docs/task-flow/precision-routes/evidence/full-run.zip'
PROCESSES = {}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save(path, value):
    path = Path(path)
    tmp = path.with_suffix('.writing')
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False)+'\n', encoding='utf-8')
    tmp.replace(path)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def expand_member_roles(artifacts, identifiers):
    """A UI member disable affects every role of its physical member."""
    chosen = set(identifiers)
    physical = {a['attributes'].get('physical_id', a['id']) for a in artifacts if a['id'] in chosen}
    return [a['id'] for a in artifacts if a['attributes'].get('physical_id', a['id']) in physical]


def validate(payload):
    check(isinstance(payload, dict), '请求必须为对象')
    mode = payload.get('mode')
    if mode == 'capability_structure':
        from .capability_structure_lab import validate_request
        return validate_request(payload)
    if mode == 'edge_analysis':
        from .edge_analysis_lab import validate_request
        return validate_request(payload)
    if mode == 'member_analysis':
        from .member_analysis_lab import validate_request
        return validate_request(payload)
    allowed = {'planning': {'mode', 'scenario', 'conditions', 'weights', 'member_changes', 'capacity_changes', 'disabled'},
               'primary': {'mode', 'disabled', 'weights'},
               'recovery': {'mode', 'normal_job', 'failed', 'observed_at_s', 'switch_time_s', 'switch_cost', 'pending_policy', 'weights'}}
    check(type(mode) is str and mode in allowed and set(payload) <= allowed[mode], '未知实验或参数')
    p = deepcopy(payload)
    weights = p.setdefault('weights', dict(time=.3, accuracy=.3, cost=.4))
    check(isinstance(weights, dict) and set(weights) == {'time', 'accuracy', 'cost'} and
          all(type(x) in (float, int) and math.isfinite(x) and 0 <= x <= 1 for x in weights.values()) and
          math.isclose(sum(weights.values()), 1, abs_tol=1e-9), '三个权重须非负且总和为1')
    if mode == 'planning':
        scenario=p.setdefault('scenario','observatory')
        check(scenario in ('observatory','precision'),'未知规划案例')
        conditions = p.setdefault('conditions', {})
        check(isinstance(conditions, dict) and set(conditions) <= {'T1', 'T2', 'T3'}, '未知任务')
        for row in conditions.values():
            check(isinstance(row, dict) and set(row) <= {'needs_analysis', 'needs_tune', 'needs_audit'} and
                  all(type(x) is bool for x in row.values()), '条件必须为布尔值')
        if scenario=='precision':check(not any(conditions.values()),'长短流程案例保持任务条件固定')
        changes=p.setdefault('member_changes',{})
        check(isinstance(changes,dict) and len(changes)<=20,'成员属性修改无效')
        members={a['id']:a for a in read((PRECISION if scenario=='precision' else MULTI)/'scene.json')['artifacts']}
        editable={'detection_range','measurement_error','max_tracks','processing_rate','analysis_error',
                  'response_latency','command_channels','calibration_resolution','inspection_channels','inspection_error','max_range','resonance',
                  'field_of_view','review_channels'}
        for name,values in changes.items():
            check(name in members and isinstance(values,dict) and set(values)<=editable,'未知成员或不可修改属性')
            for field,value in values.items():
                check(field in members[name]['attributes'],'该成员未提供此项属性')
                check(type(value)in(int,float) and math.isfinite(value) and 0<=value<=100000,'属性值必须是有效非负数')
                if field in ('max_tracks','command_channels','inspection_channels','review_channels'):
                    check(int(value)==value and (field!='max_tracks' or value>0),'数量字段须为整数，标记容量须大于零')
        capacities=p.setdefault('capacity_changes',{})
        check(isinstance(capacities,dict) and all(name in members and type(value)is int and 1<=value<=100 for name,value in capacities.items()),'并发容量须为1～100的整数')
        disabled=p.setdefault('disabled',[])
        check(isinstance(disabled,list) and all(type(name)is str and name in members for name in disabled) and len(disabled)==len(set(disabled)),'停用成员列表无效')
        p['disabled'] = expand_member_roles(list(members.values()), disabled)
    elif mode == 'primary':
        disabled = p.setdefault('disabled', [])
        ids = {a['id'] for a in read(PRIMARY/'declared_work_inputs/scene.json')['artifacts']}
        check(isinstance(disabled, list) and all(type(x) is str and x in ids for x in disabled) and
              len(disabled) == len(set(disabled)), '停用成员列表无效')
        p['disabled'] = expand_member_roles(read(PRIMARY/'declared_work_inputs/scene.json')['artifacts'], disabled)
    else:
        check(type(p.get('normal_job', 'baseline')) is str and
              (p.get('normal_job', 'baseline') == 'baseline' or re.fullmatch('[0-9a-f]{32}', p['normal_job'])), '正常方案编号无效')
        failed = p.get('failed')
        ids = {a['id'] for a in read(PRIMARY/'declared_work_inputs/scene.json')['artifacts']}
        check(isinstance(failed, list) and 0 < len(failed) <= len(ids) and
              all(type(x) is str and x in ids for x in failed) and len(set(failed)) == len(failed), '请选择故障成员')
        from task_flow.team_execution import milliseconds
        for key, default in [('observed_at_s', 10), ('switch_time_s', .2), ('switch_cost', .5)]:
            v = p.setdefault(key, default)
            check(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 100000, '时间或成本无效')
            if key != 'switch_cost':
                milliseconds(v)
        check(p.setdefault('pending_policy', 'failed_only') in ('failed_only', 'reoptimize_pending'), '恢复策略无效')
    return p


def stage_view(steps, schedule=None):
    return [dict(index=i, activity=s['activity'], name=s.get('id', s.get('step_instance_id', '')),
                 members=s.get('members', [s.get('artifact')]), capabilities=s.get('required_capabilities', []),
                 start_s=(schedule[i]['start_s'] if schedule else s.get('start_s')),
                 end_s=(schedule[i]['end_s'] if schedule else s.get('end_s')))
            for i, s in enumerate(steps)]


def summarize(report, mode, origin, job_id=None):
    from task_flow.joint_identity import sha
    result = dict(mode=mode, origin=origin, job_id=job_id, source_hash=sha(report),
                  execution_confirmed=False, synthetic=True, candidates=[], tasks=[], selected=[], evidence=[],
                  cost_display=dict(scale=1000,unit='模拟元',meaning='原费用数值×1000，仅展示换算，非真实报价'))
    if mode == 'planning':
        snap = report['input_snapshot']
        result['scenario']='precision' if snap['jobs'][0]['catalog']['catalog_id']=='precision-routes-v1' else 'observatory'
        design=report.get('design_report') or next((b['report'] for b in report.get('generation_batches',[]) if 'report'in b),{})
        result.update(status=report['integration_status'], optimality=report['network_optimality'],
                      verification=report.get('verification', {}), network=(report.get('design_report') or {}).get('network'),
                      search=report.get('network_search', (report.get('design_report') or {}).get('network_search', {})))
        for j in snap['jobs']:
            task = next(t for t in snap['scene']['tasks'] if t['id'] == j['task_id'])
            result['tasks'].append(dict(id=j['task_id'], target=task['target'], attributes=deepcopy(task['attributes']),
                start_s=task['start_s'], conditions=j['request']['static_facts'],
                initial=j['request']['initial_state'], goal=j['request']['goal'], rules=j['catalog']['activities']))
        for cid, c in report['candidates'].items():
            chain = c['chain']
            stages=stage_view(chain['plan']['steps'])
            for stage,activity in zip(stages,c['identity_payload']['activity_instance_sequence']):
                stage['activity_id']=activity['activity_id']
            result['candidates'].append(dict(id=cid, task=c['task_id'], flow=c['flow_id'],
                stages=stages, metrics=chain['metrics'],
                **report.get('evaluation', {}).get('candidates', {}).get(cid, {})))
        owl = design.get('owl_reasoning') or {}
        result['evidence'] = [dict(task=t['task'],owl_status=owl.get('status'),facts=owl.get('facts',[]),
            required_capabilities=t['required_capabilities'],selections=t.get('selection',[]))
            for t in design.get('tasks',[])]
        from .reasoning_trace import trace
        result['reasoning']=trace(report['base_knowledge_snapshot'],owl,snap['scene'])
    elif mode == 'primary':
        source = report['source_report']
        result.update(status=report['status'], optimality=report['optimality'], verification=report.get('independent_verification', {}),
                      network=report.get('network'), search=report.get('network_search', {}),
                      standby=(report.get('primary_standby') or {}).get('stages', []))
        result['tasks'] = [dict(id=t['id'], target=t['target'], attributes=t['attributes'], start_s=t['start_s']) for t in source['input_snapshot']['scene']['tasks']]
        for cid, c in source['candidates'].items():
            result['candidates'].append(dict(id=cid, task=c['task'], flow=c['flow_id'],
                stages=stage_view(c['plan']['steps'], c['execution']['schedule']),
                metrics=report.get('raw_metrics', {}).get(cid, {}).get('metrics'),
                **report.get('evaluation', {}).get('candidates', {}).get(cid, {})))
        for a in source['analyses']:
            result['evidence'].append(dict(task=a['task_id'], owl_status=a['owl_reasoning']['status'],
                facts=a['owl_reasoning']['facts'], stages=a['stages'], requirements=a['task_requirements']))
        result['feasible_network_count'] = len(source['feasible_networks'])
    else:
        result.update(status=report['status'], optimality=report['optimality'], verification=report.get('independent_verification', {}),
            event=report['input_snapshot']['event'], search=report['search'], options=report['stage_recovery_options'],
            failed=report['expanded_failed_artifacts'], recovery=report['ranked_plans'],
            state=report['simulation_state'])
        return result
    selected = set(report.get('selected_candidate_ids', []))
    result['selected'] = [c for c in result['candidates'] if c['id'] in selected]
    for task in result['tasks']:
        pool=[c for c in result['candidates'] if c['task']==task['id']]
        task['candidate_stage_counts']=sorted({len(c['stages'])for c in pool})
        task['candidate_count']=len(pool)
        task['flow_count']=len({c['flow']for c in pool})
    from design.plans import resource_conflicts
    if mode == 'planning':
        actual = {cid: c['chain'] for cid, c in report['candidates'].items()}
        scene = snap['scene']
        roles = {a['artifact']: a['role'] for a in design.get('ontology_inference', {}).get('artifacts', [])}
        member_metrics = []
    else:
        actual = report['source_report']['candidates']
        scene = report['search_scene']
        roles = {}
        member_metrics = source['input_snapshot']['config'].get('execution', {}).get('member_metrics', [])
    result['members'] = [dict(id=a['id'], role=a.get('role', roles.get(a['id'])), attributes=deepcopy(a['attributes']),
        available=a['available'], capacity=a['capacity'], inventory=a['inventory'], consumable=a['consumable'],
        cooldown_s=a['cooldown_s'], ontology_types=a.get('ontology_types', []),
        activity_metrics=deepcopy(a.get('activity_metrics', {})),
        execution_metrics=[m for m in member_metrics if m['artifact'] == a['id']]) for a in scene['artifacts']]
    for member in result['members']:
        member['reasoning']=result.get('reasoning',{}).get('members',{}).get(member['id'])
    chosen = result['selected']
    for c in result['candidates']:
        others = [actual[x['id']] for x in chosen if x['task'] != c['task']]
        c['replacement_conflicts'] = resource_conflicts(others+[actual[c['id']]], scene)
    result['weights'] = report.get('weights', snap['scene']['weights'] if mode == 'planning' else {})
    return result


@lru_cache(maxsize=3)
def baseline(mode):
    if mode == 'precision':
        with ZipFile(PRECISION_ARCHIVE) as archive:
            report=json.loads(archive.read('joint_report.json'))
        return summarize(report,'planning','已保存的验证结果：同任务三环节／五环节联合选网')
    if mode == 'planning':
        with ZipFile(ARCHIVE) as archive:
            report = json.loads(archive.read('network/joint_report.json'))
        return summarize(report, mode, '已保存的验证结果：观测站属性推理实验（新版）')
    check(mode == 'primary', '未知案例')
    path = PRIMARY/'runs/declared-work-optimization-v1/team_optimization.json'
    check(path.is_file(), '尚无十五实体正常结果，请先点击重新计算正常网')
    return summarize(read(path), mode, '已保存的验证结果：十五实体正常网')


def job_path(job_id):
    check(type(job_id) is str and re.fullmatch('[0-9a-f]{32}', job_id), '实验编号无效')
    path = STORE/job_id
    check((path/'request.json').is_file(), '没有找到该实验')
    return path


def job_state(job_id):
    path = job_path(job_id)
    p = PROCESSES.get(job_id)
    state = read(path/'status.json')
    if p is not None and p.poll() is not None and state['status'] == 'running':
        state.update(status='failed', message='计算进程退出，请查看该实验日志')
        save(path/'status.json', state)
    if state['status'] == 'completed':
        state['result'] = read(path/'summary.json')
    return state


def start(payload):
    p = validate(payload)
    check(not any(x.poll() is None for x in PROCESSES.values()), '已有计算进行中，请等待完成')
    job_id = uuid.uuid4().hex
    path = STORE/job_id
    path.mkdir(parents=True)
    save(path/'request.json', p)
    save(path/'status.json', dict(id=job_id, status='running', phase='等待工作进程', started_at=time.time()))
    with (path/'worker.log').open('wb') as log:
        process = subprocess.Popen([sys.executable, '-B', '-m', 'excel_entry.experiment_lab', '--worker', job_id],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    PROCESSES[job_id] = process
    return dict(id=job_id, status='running')


def worker(job_id):
    path = job_path(job_id)
    request = validate(read(path/'request.json'))
    def phase(name):
        state = read(path/'status.json'); state['phase'] = name; save(path/'status.json', state)
    try:
        mode = request['mode']
        if mode == 'capability_structure':
            from .capability_structure_lab import run_job
            result=run_job(request,path,phase)
            save(path/'summary.json',result)
            state=read(path/'status.json');state.update(status='completed',phase='无权结构分析及独立核验完成',finished_at=time.time())
            save(path/'status.json',state)
            return
        if mode == 'edge_analysis':
            from .edge_analysis_lab import run_job
            result=run_job(request,path,phase)
            save(path/'summary.json',result)
            state=read(path/'status.json');state.update(status='completed',phase='能力依赖分析及独立核验完成',finished_at=time.time())
            save(path/'status.json',state)
            return
        if mode == 'member_analysis':
            from .member_analysis_lab import run_job
            result=run_job(request,path,phase)
            save(path/'summary.json',result)
            state=read(path/'status.json');state.update(status='completed',phase='关键成员分析及验证完成',finished_at=time.time())
            save(path/'status.json',state)
            return
        base = (PRECISION if request.get('scenario')=='precision' else MULTI) if mode == 'planning' else PRIMARY/'declared_work_inputs'
        if mode == 'recovery':
            from task_flow.failure_recovery import run_failure_recovery
            from task_flow.failure_recovery_verify import verify_failure_recovery
            normal_id = request.get('normal_job', 'baseline')
            normal_path = PRIMARY/'runs/declared-work-optimization-v1/team_optimization.json' if normal_id == 'baseline' else job_path(normal_id)/'report.json'
            normal = read(normal_path)
            check(normal.get('organization_mode') == 'primary_standby', '恢复来源必须为正常主备网络')
            event = dict(format_version='failure-event-1.0', event_id='web-'+job_id, kind='resource_unavailable',
                observed_at_s=request['observed_at_s'], failed_artifacts=request['failed'], source_refs=['web-declared-event'])
            policy = dict(format_version='failure-recovery-policy-1.0', pending_assignment_policy=request['pending_policy'],
                in_progress_policy='retain_healthy_restart_failed', charge_policy='full_cost_on_start',
                task_priority='dependency_then_task_id', switch_time_s=request['switch_time_s'],
                switch_cost=dict(value=request['switch_cost'], unit=normal['search_scene']['policies']['cost_unit']),
                max_variants_per_task=1000, max_networks=10000, max_schedule_checks=100000, top_k=5,
                weights=request['weights'], source_refs=['web-declared-recovery-policy'])
            phase('验证正常来源，检查故障范围并搜索恢复网')
            report = run_failure_recovery(normal, event, policy)
            phase('独立核验恢复动作、资源占用与排序')
            report['independent_verification'] = verify_failure_recovery(report)
            check(report['independent_verification']['status'] == 'passed', '恢复独立验证未通过')
        else:
            manifest = read(base/'jobs.json')
            jobs = [dict(task_id=j['task_id'], catalog=read(base/j['catalog_file']), request=read(base/j['request_file'])) for j in manifest['jobs']]
            scene, mapping = read(base/'scene.json'), read(base/'mapping.json')
            scene['weights'] = request['weights']
            if mode == 'planning':
                from task_flow.joint import run_joint
                from task_flow.joint_verify import verify_joint
                for member in scene['artifacts']:
                    for field,value in request.get('member_changes',{}).get(member['id'],{}).items():
                        check(field in member['attributes'],'该成员未提供此项属性')
                        member['attributes'][field]['value']=value
                    if member['id']in request['capacity_changes']:member['capacity']=request['capacity_changes'][member['id']]
                    if member['id']in request['disabled']:member['available']=False
                for j in jobs:
                    for row in j['request']['static_facts']:
                        pred = row['fact']['predicate']
                        if pred in request['conditions'].get(j['task_id'], {}):
                            row['value'] = request['conditions'][j['task_id']][pred]
                        task=next(t for t in scene['tasks'] if t['id']==j['task_id'])
                        if pred in task['attributes']:
                            task['attributes'][pred]=row['value']
                phase('搜索活动流程，执行真实 HermiT，生成成员链并联合选网')
                report = run_joint(jobs, scene, mapping)
                phase('独立验证候选、评分与网络选择')
                if report.get('selected_candidate_ids'):
                    report['verification'] = verify_joint(report)
                    check(report['verification']['status'] == 'passed', '规划网络独立验证未通过')
                else:
                    # The selected-network verifier requires an actual selection.
                    # Preserve the engine's status; no independent infeasibility
                    # proof or candidate validation is claimed here.
                    report['verification'] = dict(status='not_applicable',
                        reason='no_selected_network',
                        scope='selected_network_verifier_requires_selection',
                        candidates_independently_verified=False)
            else:
                from task_flow.team_feasibility import run_teams
                from task_flow.team_verify import verify_teams
                from task_flow.team_optimization import run_team_optimization
                from task_flow.team_optimization_verify import verify_team_optimization
                for a in scene['artifacts']:
                    if a['id'] in request['disabled']: a['available'] = False
                phase('执行真实 HermiT、筛选成员并生成候选链网')
                source = run_teams(jobs, scene, mapping, read(base/'config.json'))
                phase('独立核验本体及候选，再评分选取正常网')
                source['independent_verification'] = verify_teams(source)
                check(source['independent_verification']['status'] == 'passed', '可行性独立验证未通过')
                report = run_team_optimization(source)
                report['independent_verification'] = verify_team_optimization(report)
                check(report['independent_verification']['status'] == 'passed', '优化独立验证未通过')
            save(path/'inputs.json', dict(jobs=jobs, scene=scene, mapping=mapping))
        save(path/'report.json', report)
        save(path/'summary.json', summarize(report, mode, '本次实际重新计算', job_id))
        state = read(path/'status.json'); state.update(status='completed', phase='计算及验证完成', finished_at=time.time())
        save(path/'status.json', state)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        state = read(path/'status.json'); state.update(status='failed', message=str(exc), finished_at=time.time())
        save(path/'status.json', state)


def get(path):
    """Return a fixed-route response; never accept filesystem paths from browsers."""
    prefix = '/experiment-lab'
    weekly_files={prefix+'/weekly-analysis':('weekly_analysis.html','text/html; charset=utf-8'),
                  prefix+'/weekly-analysis/app.js':('weekly_analysis.js','text/javascript; charset=utf-8'),
                  prefix+'/weekly-analysis/style.css':('weekly_analysis.css','text/css; charset=utf-8')}
    if path in weekly_files:
        name,mime=weekly_files[path]
        return 200,(ROOT/'excel_entry'/name).read_bytes(),mime
    if path == prefix+'/edge-analysis' or path.startswith(prefix+'/edge-analysis/'):
        from . import edge_analysis_lab
        return edge_analysis_lab.get(path)
    if path == prefix+'/member-analysis' or path.startswith(prefix+'/member-analysis/'):
        from . import member_analysis_lab
        return member_analysis_lab.get(path)
    if path in (prefix, prefix+'/'):
        return 200, (ROOT/'excel_entry/experiment_lab.html').read_bytes(), 'text/html; charset=utf-8'
    if path == prefix+'/lab.js':
        return 200, (ROOT/'excel_entry/experiment_lab.js').read_bytes(), 'text/javascript; charset=utf-8'
    if path == prefix+'/graph.js':
        return 200, (ROOT/'excel_entry/experiment_graph.js').read_bytes(), 'text/javascript; charset=utf-8'
    if path == prefix+'/lab.css':
        return 200, (ROOT/'excel_entry/experiment_lab.css').read_bytes(), 'text/css; charset=utf-8'
    if path == prefix+'/guide':
        return 200, (ROOT/'docs/experiment-lab-demo.md').read_bytes(), 'text/plain; charset=utf-8'
    if path.startswith(prefix+'/api/baseline/'):
        return 200, json.dumps(baseline(path.rsplit('/', 1)[-1]), ensure_ascii=False).encode(), 'application/json; charset=utf-8'
    if path.startswith(prefix+'/api/jobs/'):
        return 200, json.dumps(job_state(path.rsplit('/', 1)[-1]), ensure_ascii=False).encode(), 'application/json; charset=utf-8'
    if path.startswith(prefix+'/api/report/'):
        job_id = path.rsplit('/', 1)[-1]
        root = job_path(job_id)
        check(read(root/'status.json')['status'] == 'completed', '报告尚未完成')
        return 200, (root/'report.json').read_bytes(), 'application/json; charset=utf-8'
    return 404, b'Not found', 'text/plain'


if __name__ == '__main__':
    check(len(sys.argv) == 3 and sys.argv[1] == '--worker', 'only internal worker invocation is supported')
    worker(sys.argv[2])

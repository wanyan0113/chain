"""Exclusive flat-equipment or declared-member planning entry.

The declared-member branch never calls automatic member generation.
"""
import argparse
from copy import deepcopy
from pathlib import Path

from design.engine import validate_document
from design.knowledge import read_knowledge_json
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from .contracts import require
from .physical_identity import registry
from .team_contracts import prepare
from .team_execution import prepare_execution
from .team_feasibility import run_teams
from .team_verify import verify_teams
from .team_optimization import run_team_optimization
from .team_optimization_verify import verify_team_optimization
from .physical_scoped_migration import retain_rejection_sample

ROOT=Path(__file__).resolve().parents[1]
VERSION='planning-input-1.0'
MODES=('equipment_only','equipment_members')
AUTO_VERSIONS=dict(preview='physical-candidate-input-1.0',chains='physical-chain-input-1.0',optimization='physical-optimization-input-1.0')


def example(mode,operation):
    require(mode in MODES and operation in AUTO_VERSIONS,'未知输入方式或分析操作')
    if mode=='equipment_only':
        name=dict(preview='step1',chains='step2',optimization='step3')[operation]
        return read_knowledge_json((ROOT/'data/physical_candidates'/name/'input.json').read_text(encoding='utf8'))
    require(operation!='preview','人工成员模式不执行自动拆分预览')
    from .physical_intake_audit import example as original_example
    source=original_example()
    ids=sorted({a['attributes']['physical_id'] for a in source['scene']['artifacts']})
    return dict(format_version='declared-members-input-1.0',
                equipment=[dict(id=p,available=True,source_refs=['explicit-normal-equipment-state-simulation']) for p in ids],
                **{k:source[k] for k in ('jobs','scene','mapping','config')},
                max_network_nodes=1000000,max_reference_combinations=100000,metrics=None)


def validate_request(payload):
    require(isinstance(payload,dict) and set(payload)=={'format_version','input_mode','operation','data'}
            and payload['format_version']==VERSION,'入口须且仅须提供一种输入数据')
    require(payload['input_mode'] in MODES and payload['operation'] in AUTO_VERSIONS,'未知输入方式或分析操作')
    require(isinstance(payload['data'],dict),'所选方式的输入须为JSON对象')
    expected=((AUTO_VERSIONS[payload['operation']],'flat-native-input-1.0','flat-native-task-input-1.0','flat-native-task-input-1.1','flat-native-task-input-1.2') if payload['input_mode']=='equipment_only' else 'declared-members-input-1.0')
    require(payload['data'].get('format_version') in ((expected,) if isinstance(expected,str) else expected),'输入格式与当前选择不一致，请切换方式或加载对应输入；不会自动混用另一种数据')
    require(payload['input_mode']!='equipment_members' or payload['operation']!='preview','人工成员模式不自动拆分成员')
    require(payload['data'].get('format_version') not in ('flat-native-task-input-1.0','flat-native-task-input-1.1','flat-native-task-input-1.2') or payload['operation']!='optimization',
        'task-scoped joint optimization is not enabled')
    digest(payload)


def _resolve_declared_metrics(scene, config):
    from .equipment_activity_metrics import _PARAMETER_ROW, _apply_distance_model
    from jsonschema import Draft202012Validator

    execution = config.get('execution', {})
    rows = execution.get('member_metrics', [])
    if not any(isinstance(row, dict) and 'distance_model' in row for row in rows):
        return
    validator = Draft202012Validator(_PARAMETER_ROW)
    resolved = []
    for row in rows:
        if 'distance_model' not in row:
            resolved.append(row)
            continue
        require(validator.is_valid(row), 'invalid declared member distance model')
        contexts = [c for c in scene['contexts'] if c['artifact'] == row['artifact']]
        require(contexts, 'missing member distance context')
        for context in contexts:
            distance = context['attributes'].get('target_distance')
            require(isinstance(distance, dict) and type(distance.get('value')) in (int, float),
                    'missing or invalid target_distance')
            metric = _apply_distance_model(row, distance)
            metric['task_id'] = context['task']
            resolved.append(metric)
    execution['member_metrics'] = resolved


def compile_members(data):
    require(set(data)=={'format_version','equipment','jobs','scene','mapping','config','max_network_nodes','max_reference_combinations','metrics'},'人工成员输入字段缺失或未知')
    require(isinstance(data['equipment'],list) and data['equipment'],'请提供装备身份及状态登记')
    equipment={}
    for row in data['equipment']:
        require(isinstance(row,dict) and set(row)=={'id','available','source_refs'},'装备登记须提供id、available及source_refs；成员属性在scene.artifacts中提供')
        pid=row['id']
        require(isinstance(pid,str) and pid.strip()==pid and pid and pid not in equipment,'装备ID为空或重复')
        require(type(row['available']) is bool and isinstance(row['source_refs'],list) and row['source_refs']
                and all(isinstance(s,str) and s.strip() for s in row['source_refs']),'装备状态或来源未明确登记')
        equipment[pid]=row
    for key,limit in [('max_network_nodes',1000000),('max_reference_combinations',100000)]:
        require(type(data[key]) is int and 1<=data[key]<=limit,'搜索或独立参考预算无效')
    scene=deepcopy(data['scene'])
    validate_document(scene)
    identity=registry(scene,mode='formal')
    require(set(identity['equipment'])<=set(equipment),'成员引用了未登记的物理装备')
    for member in scene['artifacts']:
        owner=member['attributes']['physical_id']
        # Preserve all supplied IDs, roles and attributes. This is a state gate,
        # not a new role splitter or a merge of equipment/member properties.
        member['available']=member['available'] and equipment[owner]['available']
    config = deepcopy(data['config'])
    _resolve_declared_metrics(scene, config)
    prepare(data['mapping'],config)
    if 'execution' in config:prepare_execution(scene,config)
    return dict(jobs=deepcopy(data['jobs']),scene=scene,mapping=deepcopy(data['mapping']),config=config)


def native_reports(result):
    report=result['engine_report'];mode=result['input_mode'];op=result['operation']
    if report.get('format_version')=='flat-native-report-1.0':
        return report['team_report'],report['optimization_report']
    if report.get('format_version')=='flat-native-task-report-1.0':return None,None
    if mode=='equipment_members':
        return (report['source_report'],report) if op=='optimization' else (report,None)
    if op=='preview':return None,None
    if op=='chains':return report['team_report'],None
    optimized=report['optimization_report']
    return report['source_report']['team_report'],optimized


def run(payload):
    return _run(payload)


def _run(payload,*,capability_check=None,compilation_check=None):
    validate_request(payload)
    mode,op,data=payload['input_mode'],payload['operation'],payload['data']
    if mode=='equipment_only':
        if data['format_version'] in ('flat-native-task-input-1.0','flat-native-task-input-1.1','flat-native-task-input-1.2'):
            from .task_scoped_input import run as compute,verify as check
            if capability_check is not None and data['format_version']=='flat-native-task-input-1.2' and op=='preview':
                from .task_scoped_input import _run as compute_checked,_verify as check_checked
                report=compute_checked(data,op,capability_check=capability_check,compilation_check=compilation_check)
                audit=check_checked(report,capability_check=capability_check,compilation_check=compilation_check)
            else:report=compute(data,op);audit=check(report)
        elif data['format_version']=='flat-native-input-1.0':
            from .flat_native_input import run as compute,verify as check
            report=compute(data,op);audit=check(report)
        elif op=='preview':
            from .physical_candidates import infer as compute,verify as check
        elif op=='chains':
            from .physical_chains import run as compute,verify as check
        else:
            from .physical_optimization import run as compute,verify as check
        if data['format_version'] not in ('flat-native-input-1.0','flat-native-task-input-1.0','flat-native-task-input-1.1','flat-native-task-input-1.2'):report=compute(data);audit=check(report)
    else:
        inputs=compile_members(data)
        source=run_teams(**inputs);retain_rejection_sample(source)
        source_check=verify_teams(source)
        require(source_check['status']=='passed','人工成员原成链核验失败：'+str(source_check))
        if op=='chains':report,audit=source,source_check
        else:
            require(data['config'].get('organization_mode')=='primary_standby' or data['metrics'] is not None,
                    '非主备用模式需显式提供原评分指标登记metrics，不自动编造质量')
            report=run_team_optimization(source,data['metrics'],max_network_nodes=data['max_network_nodes'])
            audit=verify_team_optimization(report,max_reference_combinations=data['max_reference_combinations'])
    require(audit['status']=='passed','所选输入方式核验失败：'+str(audit))
    result=dict(format_version='planning-input-report-1.0',input_snapshot=deepcopy(payload),input_sha256=digest(payload),
                input_mode=mode,operation=op,automatic_member_generation=mode!='equipment_members',
                engine_report=report,verification=audit,physical_identity=None)
    team,_=native_reports(result)
    if team is not None:result['physical_identity']=registry(team['input_snapshot']['scene'],mode='formal')
    result['result_sha256']=digest(result)
    return result


def verify(result):
    return _verify(result)


def _verify(result,*,capability_check=None,compilation_check=None):
    require(result.get('format_version')=='planning-input-report-1.0' and
            result['result_sha256']==digest({k:v for k,v in result.items() if k!='result_sha256'}),'入口报告摘要错误')
    p=result['input_snapshot'];validate_request(p)
    require(result['input_sha256']==digest(p) and result['input_mode']==p['input_mode'] and result['operation']==p['operation']
            and result['automatic_member_generation']==(p['input_mode']!='equipment_members'),'输入方式与本轮结果不一致')
    report=result['engine_report'];team,optimized=native_reports(result)
    if p['input_mode']=='equipment_only':
        if p['data']['format_version'] in ('flat-native-task-input-1.0','flat-native-task-input-1.1','flat-native-task-input-1.2'):from .task_scoped_input import verify as check
        elif p['data']['format_version']=='flat-native-input-1.0':from .flat_native_input import verify as check
        elif p['operation']=='preview':from .physical_candidates import verify as check
        elif p['operation']=='chains':from .physical_chains import verify as check
        else:from .physical_optimization import verify as check
        require(report['input_snapshot']==p['data'],'自动输入结果与本轮输入不一致')
        if p['data']['format_version'] in ('flat-native-input-1.0','flat-native-task-input-1.0','flat-native-task-input-1.1','flat-native-task-input-1.2'):require(report['operation']==p['operation'],'扁平报告操作不一致')
        if capability_check is not None and p['data']['format_version']=='flat-native-task-input-1.2' and p['operation']=='preview':
            from .task_scoped_input import _verify as check_checked
            audit=check_checked(report,capability_check=capability_check,compilation_check=compilation_check)
        else:audit=check(report)
    else:
        require(team['input_snapshot']==compile_members(p['data']),'人工成员、参数或关系被更改')
        audit=verify_team_optimization(report,max_reference_combinations=p['data']['max_reference_combinations']) if optimized is not None else verify_teams(team)
        if optimized is not None:
            require(optimized['search_scene']['policies']['max_network_search_nodes']==p['data']['max_network_nodes']
                    and optimized['weights']==team['input_snapshot']['scene']['weights'],'人工成员搜索预算或权重被更改')
    require(audit['status']=='passed' and result['verification']==audit,'所选方式的核验记录不一致')
    expected=registry(team['input_snapshot']['scene'],mode='formal') if team is not None else None
    require(result['physical_identity']==expected,'后续物理身份映射不一致')
    return dict(status='passed',input_mode=p['input_mode'],operation=p['operation'],single_input_only=True,engine=audit)


def public_view(result):
    scoped=result['engine_report']
    if scoped.get('format_version')=='flat-native-task-report-1.0':
        return dict(input_mode=result['input_mode'],operation=result['operation'],automatic_member_generation=True,
            status=scoped['status'],network=None,optimality='not_run',verification=result['verification'],
            members=[dict(id=a['id'],role=a['role'],physical_id=a['physical_id'],enabled=a['available'],**({'service_scope':a['service_scope']} if 'service_scope' in a else {})) for a in scoped['role_entries']],
            tasks=[dict(task_id=r['task_id'],member_metrics=len(r['compiled_input']['config']['execution']['member_metrics'])) for r in scoped['compiled_tasks']],
            chains=[dict(id=cid,task=c['task'],members=[dict(activity=s['activity'],ids=s['members']) for s in c['plan']['steps']],selected=False,score=None,end_s=c.get('end_s')) for r in scoped['task_reports'] for cid,c in r['team_report']['candidates'].items()],
            feasible_networks=None,standby=[],diagnostics=[dict(code='TASK_LOCAL_ONLY',scope='no cross-task feasibility or joint optimum')],
            input_sha256=result['input_sha256'],result_sha256=result['result_sha256'])
    team,optimized=native_reports(result)
    rows=[];selected=set((optimized or {}).get('selected_candidate_ids',[]))
    artifacts={a['id']:a for a in team['input_snapshot']['scene']['artifacts']} if team else {}
    scores=(optimized or {}).get('evaluation',{}).get('candidates',{})
    for cid,c in (team or {}).get('candidates',{}).items():
        rows.append(dict(id=cid,task=c['task'],members=[dict(activity=s['activity'],ids=s['members'],
            physical=[artifacts[n]['attributes']['physical_id'] for n in s['members']]) for s in c['plan']['steps']],
            end_s=c.get('end_s'),score=scores.get(cid,{}).get('score'),selected=cid in selected))
    preview=result['engine_report'] if result['operation']=='preview' else None
    engine=result['engine_report'];diagnostics=[]
    if result['input_mode']=='equipment_only':
        chain_source=engine if result['operation']=='chains' or engine.get('format_version')=='flat-native-report-1.0' else engine.get('source_report',{})
        diagnostics+=chain_source.get('identity_trace',{}).get('diagnostics',[])
        diagnostics+=[r for r in chain_source.get('candidate_report',{}).get('capability_coverage',[]) if r['status'] in ('unproven','blocked')]
        diagnostics+=engine.get('quality_diagnostics',[])
    diagnostics+=(optimized or {}).get('blocked_reasons',[])
    return dict(input_mode=result['input_mode'],operation=result['operation'],automatic_member_generation=result['automatic_member_generation'],
                status=(optimized or team or result['engine_report']).get('status'),network=(optimized or {}).get('network'),
                optimality=(optimized or {}).get('optimality','not_run'),verification=result['verification'],
                members=[dict(id=a['id'],role=a['role'],physical_id=a['attributes']['physical_id'],enabled=a['available']) for a in artifacts.values()] if team else
                        [dict(id=a['id'],role=a['role'],physical_id=a['physical_id'],enabled=a['available']) for a in (preview or {}).get('role_entries',[])],
                chains=rows,feasible_networks=len((team or {}).get('feasible_networks',[])),
                standby=[dict(task=s['task_id'],activity=s['activity'],primary=s['primary']['artifact'],
                    physical_id=s['primary']['physical_id'],complete=s['complete'],
                    choices=[dict(id=b['artifact'],physical_id=b['physical_id'],rank=b['rank']) for b in s['standby']])
                    for s in (optimized or {}).get('primary_standby',{}).get('stages',[])],
                diagnostics=(preview or {}).get('capability_coverage',[]) if preview else diagnostics,
                input_sha256=result['input_sha256'],result_sha256=result['result_sha256'])


def outputs(result,audit):
    files={'report.json':dumps(result),'verification.json':dumps(audit),'input.json':dumps(result['input_snapshot'])}
    team,optimized=native_reports(result)
    if team is not None:files['team_report.json']=dumps(team)
    if optimized is not None:files['team_optimization.json']=dumps(optimized)
    if result['engine_report'].get('format_version')=='flat-native-task-report-1.0':
        files['task_configs.json']=dumps(result['engine_report']['compiled_tasks'])
        files['metric_projection.json']=dumps(result['engine_report']['metric_projection'])
        if 'communication' in result['engine_report']:files['communication_projection.json']=dumps(result['engine_report']['communication']['communication_projection'])
        if result['engine_report']['task_reports']:files['task_chain_reports.json']=dumps(result['engine_report']['task_reports'])
    return files


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True);parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();require(not args.output_dir.exists(),'请使用新输出目录')
    result=run(read_knowledge_json(args.input.read_text(encoding='utf8')));audit=verify(result)
    write_bundle(args.output_dir,outputs(result,audit));print(dumps(public_view(result)))
    return 0


if __name__=='__main__':raise SystemExit(main())

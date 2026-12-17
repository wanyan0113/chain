"""Local opt-in preview for stage-4 step-1; no optimizer side effects."""
import json
import re
import uuid
from pathlib import Path

from design.knowledge import read_knowledge_json
from task_flow.physical_candidates import infer,verify

ROOT=Path(__file__).resolve().parents[1]
PREFIX='/physical-input'


def get(path):
    if path in (PREFIX,PREFIX+'/'):
        return 200,(ROOT/'excel_entry/planning_input.html').read_bytes(),'text/html; charset=utf-8'
    if path==PREFIX+'/entry.js':
        return 200,(ROOT/'excel_entry/planning_input.js').read_bytes(),'text/javascript; charset=utf-8'
    if path==PREFIX+'/lab':
        return 200,(ROOT/'excel_entry/physical_candidates.html').read_bytes(),'text/html; charset=utf-8'
    entry_example=re.fullmatch(re.escape(PREFIX)+r'/entry-example/(equipment_only|equipment_members)/(preview|chains|optimization)\.json',path)
    if entry_example:
        from task_flow.planning_input import example
        try:value=example(entry_example[1],entry_example[2])
        except ValueError as exc:return 400,json.dumps(dict(error=str(exc)),ensure_ascii=False).encode('utf8'),'application/json; charset=utf-8'
        return 200,json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    entry_artifact=re.fullmatch(re.escape(PREFIX)+r'/entry-artifacts/([0-9a-f]{32})/(report|verification|input|team_report|team_optimization)\.json',path)
    if entry_artifact:
        target=ROOT/'generated/planning-input-web'/entry_artifact[1]/(entry_artifact[2]+'.json')
        if target.is_file():return 200,target.read_bytes(),'application/json; charset=utf-8'
    if path==PREFIX+'/app.js':
        return 200,(ROOT/'excel_entry/physical_candidates.js').read_bytes(),'text/javascript; charset=utf-8'
    if path==PREFIX+'/example.json':
        return 200,(ROOT/'data/physical_candidates/step1/input.json').read_bytes(),'application/json; charset=utf-8'
    if path==PREFIX+'/example-chains.json':
        return 200,(ROOT/'data/physical_candidates/step2/input.json').read_bytes(),'application/json; charset=utf-8'
    if path==PREFIX+'/example-optimization.json':
        return 200,(ROOT/'data/physical_candidates/step3/input.json').read_bytes(),'application/json; charset=utf-8'
    if path==PREFIX+'/example-intake.json':
        from task_flow.physical_intake_audit import example
        return 200,json.dumps(example(),ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    if path==PREFIX+'/example-scoping.json':
        from task_flow.physical_scoping import example
        return 200,json.dumps(example(),ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    if path==PREFIX+'/example-scoped-owl.json':
        from task_flow.physical_scoped_owl import example
        return 200,json.dumps(example(),ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    if path==PREFIX+'/example-screening.json':
        from task_flow.physical_scoped_screening import example
        return 200,json.dumps(example(),ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    if path==PREFIX+'/example-migration.json':
        from task_flow.physical_scoped_migration import example
        return 200,json.dumps(example(),ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    artifact=re.fullmatch(re.escape(PREFIX)+r'/migration-artifacts/([0-9a-f]{32})/(report|verification)\.json',path)
    if artifact:
        target=ROOT/'generated/physical-migration-web'/artifact[1]/(artifact[2]+'.json')
        if target.is_file():return 200,target.read_bytes(),'application/json; charset=utf-8'
    return 404,b'Not found','text/plain'


def preview(body):
    document=read_knowledge_json(body.decode('utf8'))
    result=infer(document)
    return dict(result=result,verification=verify(result))


def post(handler,*,chains=False,optimization=False,intake=False,scoping=False,scoped_owl=False,screening=False,migration=False,entry=False):
    origin=f'http://127.0.0.1:{handler.server.server_port}'
    if handler.headers.get('Host')!=origin.removeprefix('http://') or handler.headers.get('Origin',origin)!=origin:
        return handler.send(403,b'Forbidden','text/plain')
    try:
        size=int(handler.headers.get('Content-Length','0'))
        if not 0<size<=(2*1024*1024 if chains or optimization or intake or scoping or scoped_owl or screening or migration or entry else 256*1024):raise ValueError('输入大小超出本入口限制')
        body=handler.rfile.read(size)
        if entry:
            from task_flow.planning_input import run,verify,public_view,outputs,validate_request
            from fdna.workflow_common import write_bundle
            payload=read_knowledge_json(body.decode('utf8'));validate_request(payload)
            raw=payload['data']
            if payload['input_mode']=='equipment_members':
                if len(raw['scene']['tasks'])>6 or len(raw['scene']['artifacts'])>100 or raw['config']['budgets']['network_nodes']>1000000:raise ValueError('人工输入超过网页范围，请使用命令行')
            else:
                native_flat=payload['input_mode']=='equipment_only' and raw.get('format_version') in ('flat-native-input-1.0','flat-native-task-input-1.0','flat-native-task-input-1.1','flat-native-task-input-1.2')
                native_protocol=native_flat
                base=raw if native_protocol else raw['chain_input'] if payload['operation']=='optimization' else raw
                physical=base['physical_input'] if native_protocol or payload['operation']!='preview' else base
                if len(physical['tasks'])>6 or len(physical['equipment'])>30:raise ValueError('自动输入超过网页范围，请使用命令行')
                if payload['operation']!='preview' and (base['config']['budgets']['network_nodes']>(1000000 if native_protocol else 10000) or base['config']['budgets']['chains_per_task']>(10000 if native_protocol else 500)):raise ValueError('自动成链预算超过网页范围，请使用命令行')
                if payload['operation']=='optimization' and (raw['max_network_nodes']>(1000000 if native_protocol else 20000) or raw['max_reference_combinations']>(100000 if native_protocol else 10000)):raise ValueError('自动选网预算超过网页范围，请使用命令行')
            result=run(payload);audit=verify(result);files=outputs(result,audit);artifact_id=uuid.uuid4().hex
            write_bundle(ROOT/'generated/planning-input-web'/artifact_id,files)
            artifact_root=PREFIX+'/entry-artifacts/'+artifact_id+'/'
            native='team_optimization.json' if 'team_optimization.json' in files else 'team_report.json' if 'team_report.json' in files else None
            value=dict(result=public_view(result),verification=audit,download_url=artifact_root+'report.json',native_download_url=artifact_root+native if native else None)
        elif migration:
            from task_flow.physical_scoped_migration import run,verify,public_view
            from fdna.workflow_common import dumps,write_bundle
            payload=read_knowledge_json(body.decode('utf8'))
            source=payload['screening_request']['owl_request']['scope_request']['source']
            if len(source['scene']['tasks'])>6 or len(source['scene']['artifacts'])>100 or source['config']['budgets']['network_nodes']>1000000 or source['config']['budgets']['flows_per_task']>10:raise ValueError('迁移对照预算超出网页范围，请使用命令行')
            result=run(payload);audit=verify(result)
            artifact_id=uuid.uuid4().hex
            write_bundle(ROOT/'generated/physical-migration-web'/artifact_id,{'report.json':dumps(result),'verification.json':dumps(audit)})
            value=dict(result=public_view(result),verification=audit,download_url=PREFIX+'/migration-artifacts/'+artifact_id+'/report.json')
        elif intake or scoping or scoped_owl or screening:
            if screening:from task_flow.physical_scoped_screening import run,verify
            elif scoped_owl:from task_flow.physical_scoped_owl import run,verify
            elif scoping:from task_flow.physical_scoping import run,verify
            else:from task_flow.physical_intake_audit import run,verify
            payload=read_knowledge_json(body.decode('utf8'))
            source=payload['owl_request']['scope_request']['source'] if screening else payload['scope_request']['source'] if scoped_owl else payload['source'] if scoping else payload
            if len(source['scene']['artifacts'])>100 or len(source['scene']['links'])>10000:raise ValueError('迁移静态检查超出网页范围，请使用命令行')
            if screening and (len(source['scene']['tasks'])>6 or payload['max_transition_checks']>10000 or source['config']['budgets']['flows_per_task']>50):raise ValueError('筛选或关系检查预算超出网页范围，请使用命令行')
            result=run(payload);value=dict(result=result,verification=verify(result))
        elif chains or optimization:
            payload=read_knowledge_json(body.decode('utf8'))
            chain_input=payload['chain_input'] if optimization else payload
            if len(chain_input['physical_input']['tasks'])>6 or len(chain_input['physical_input']['equipment'])>30:raise ValueError('网页最多支持6个任务、30台物理装备；更大输入请使用命令行')
            limits=dict(flows_per_task=50,flow_analyses=100,team_nodes=10000,plans_per_stage=500,chain_nodes=20000,chains_per_task=500,network_nodes=10000,networks=1000)
            if any(chain_input['config']['budgets'][k]>v for k,v in limits.items()):raise ValueError('成链预算超出网页范围，请减少预算或使用命令行')
            if optimization:
                if payload['max_network_nodes']>20000 or payload['max_reference_combinations']>10000:raise ValueError('选网或独立穷举预算超出网页范围，请减少预算或使用命令行')
                from task_flow.physical_optimization import run,verify
            else:from task_flow.physical_chains import run,verify
            result=run(payload);value=dict(result=result,verification=verify(result))
        else:value=preview(body)
        return handler.send(200,json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8')
    except (ValueError,KeyError,TypeError,OSError) as exc:
        return handler.send(400,json.dumps(dict(error=str(exc)),ensure_ascii=False).encode('utf8'),'application/json; charset=utf-8')

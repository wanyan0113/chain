"""Local opt-in preview for stage-4 step-1; no optimizer side effects."""
import json
from pathlib import Path

from design.knowledge import read_knowledge_json
from task_flow.physical_candidates import infer,verify

ROOT=Path(__file__).resolve().parents[1]
PREFIX='/physical-input'


def get(path):
    if path in (PREFIX,PREFIX+'/'):
        return 200,(ROOT/'excel_entry/physical_candidates.html').read_bytes(),'text/html; charset=utf-8'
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
    return 404,b'Not found','text/plain'


def preview(body):
    document=read_knowledge_json(body.decode('utf8'))
    result=infer(document)
    return dict(result=result,verification=verify(result))


def post(handler,*,chains=False,optimization=False,intake=False,scoping=False,scoped_owl=False):
    origin=f'http://127.0.0.1:{handler.server.server_port}'
    if handler.headers.get('Host')!=origin.removeprefix('http://') or handler.headers.get('Origin',origin)!=origin:
        return handler.send(403,b'Forbidden','text/plain')
    try:
        size=int(handler.headers.get('Content-Length','0'))
        if not 0<size<=(2*1024*1024 if chains or optimization or intake or scoping or scoped_owl else 256*1024):raise ValueError('输入大小超出本入口限制')
        body=handler.rfile.read(size)
        if intake or scoping or scoped_owl:
            if scoped_owl:from task_flow.physical_scoped_owl import run,verify
            elif scoping:from task_flow.physical_scoping import run,verify
            else:from task_flow.physical_intake_audit import run,verify
            payload=read_knowledge_json(body.decode('utf8'))
            source=payload['scope_request']['source'] if scoped_owl else payload['source'] if scoping else payload
            if len(source['scene']['artifacts'])>100 or len(source['scene']['links'])>10000:raise ValueError('迁移静态检查超出网页范围，请使用命令行')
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

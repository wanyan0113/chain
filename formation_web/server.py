"""Local single-user controller for the fifteen-task runtime."""
import json
import hashlib
import re
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
RT = ROOT / '运行区/十五任务'
sys.path.insert(0, str(ROOT))
from workflow_tools.formation_interactive_stage import prepare, validate_query
from formation_web.case_inputs import load_case, alternatives
from formation_web.workbook import export,read_excel,apply_rows,rows
from formation_web.standby import preview,search_slot
from formation_web.intervention import compute
from formation_web.scenario import ScenarioCache, InteractivePropagation
from formation_web.interpretation import paragraphs, markdown
from fdna.formation_centrality import FILENAME,summary,csv_summary,describe
from formation_web.job_control import RunQueue, results_folder, choose_folder
from fdna.formation_simulation import environment_groups

def read(path):
    return json.loads(path.read_bytes())

RESULTS = Path(read(RT/'case.json')['results'])
GENERATED = RT/'generated'

HOST = '127.0.0.1:8765'


web_inputs=RT/'web_inputs'


def base_case():
    return read(ROOT/read(RT/'case.json')['source'])


def snapshot(token):
    if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):
        raise ValueError('请先选择任务输入')
    return web_inputs/(token+'.json')


def case_view(payload,names):
    result=load_case(ROOT,RT,payload)
    for t in result['targets']:
        t['name']=names[t['task']]
    return result


def import_case(raw=None):
    source=base_case()
    if raw is None:
        names={t['id']:t.get('name') or t['target'] for t in source['data']['physical_input']['tasks']}
        case=source
    else:
        pages=read_excel(raw)
        case,names=apply_rows(source,pages)
        if case is None:
            return dict(preview=True,units=[],targets=[dict(task=k,name=names[k],target=target,kind=kind,
                          start=start,distance=distance,contexts=[]) for k,_,target,kind,start,distance in pages[0]])
    result=case_view(case,names)
    token=uuid.uuid4().hex
    web_inputs.mkdir(exist_ok=True)
    snapshot(token).write_text(json.dumps(dict(source=case,names=names),ensure_ascii=False),encoding='utf8')
    return dict(result,token=token,preview=False,fingerprint=hashlib.sha256(snapshot(token).read_bytes()).hexdigest())


work=RunQueue(RT,snapshot)
scenarios=ScenarioCache()
picker_lock=threading.Lock()


def history():
    rows = []
    for directory in sorted(GENERATED.glob('clean15-*'),reverse=True):
        config=directory/'controller.json'
        if not config.is_file():continue
        try:
            cfg=read(config)
            root=Path(cfg['run_directory'])
        except (OSError,ValueError,KeyError):
            continue
        if root.name!=directory.name or not root.is_absolute():continue
        if not re.fullmatch(r'clean15-\d{8}-\d{6}-\d+',root.name):
            continue
        config = GENERATED/root.name/'controller.json'
        if not config.is_file() or not (root/'commit.json').is_file():
            continue
        stages = read(root/'commit.json')['stages']
        if 'final_report' not in stages:
            continue
        elapsed = config.parent/'elapsed.json'
        web_settings=config.parent/'web_settings.json'
        details=read(web_settings) if web_settings.is_file() else {}
        rows.append(dict(path=str(root),report=str(stage(root,'final_report')),names=details.get('names',{}),standby=details.get('standby',0),id=root.name, mode=cfg.get('mode','development'),
                         environment=cfg['simulation'].get('environment',[0,.4,.8]),
                         seconds=read(elapsed)['total'] if elapsed.exists() else None,
                         workers=cfg.get('task_parallelism',{}).get('workers',3)))
    return rows


def stage(root, name):
    revision = read(root/'commit.json')['stages'][name]['revision']
    folder = (root/revision/'payload').resolve()
    if not folder.is_relative_to(root.resolve()):
        raise ValueError('invalid revision')
    return folder


def key_nodes(root):
    if 'node_centrality' in read(root/'commit.json')['stages']:
        return read(stage(root,'node_centrality')/FILENAME)
    # Old runs are read-only; project their own accepted paths on demand.
    structure=stage(root,'task_output_structure')
    return summary(read(structure/'network.json'),read(structure/'sidecar.json'))


def data(root):
    messages = read(stage(root,'capability_facts')/'projection.json')['facts']['communications']
    routes = {(m['task_id'],m['message_index']):m['physical_path'][1:-1] for m in messages}
    joint = stage(root,'source_package')/'joint'
    structure = stage(root,'task_output_structure')
    nodes = read(structure/'sidecar.json')['outputs']
    devices = {n['id']:n['physical_id'] for n in nodes}
    chains = {}
    for chain in read(joint/'selected_chains.json')['chains'].values():
        task = chain['task']
        chains[task] = dict(metrics=chain['metrics'], score=chain['score'],
                            schedule=chain['execution']['schedule'],
                            relays=[routes[task,i] for i in range(len(chain['execution']['messages']))],
                            members=[dict(role=n['role'],uid=devices[n['id']],id=n['id'])
                                     for n in nodes if n['task_id']==task])
    report = stage(root,'final_report')
    series = read(report/'curves.json')['series']
    integrity = read(next(root.glob('run_manifest-*.json')))['execution_integrity']
    reference=read(stage(root,'se_generation')/'baseline_se.json')['node_values']
    return dict(chains=chains,edges=read(structure/'network.json')['edges'],reference=reference,
                groups=sorted({s['group'] for s in series}),
                results=read(report/'task_results.json'),
                warnings=[w['warning_code'] for w in integrity['warnings']])


def interpretation(root,run):
    folder=stage(root,'final_report')
    warnings=read(next(root.glob('run_manifest-*.json')))['execution_integrity']['warnings']
    return paragraphs(folder,read(folder/'task_results.json'),read(folder/'verification.json'),
                      [v['warning_code'] for v in warnings],run['names'],run['environment'])


class Handler(BaseHTTPRequestHandler):
    def send(self, obj, mime='application/json; charset=utf-8', code=200):
        body = obj if isinstance(obj,bytes) else json.dumps(obj,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self, post):
        if self.headers.get('Host') != HOST:
            return self.send('请通过本机地址访问',code=403)
        url = urlsplit(self.path)
        if post:
            if url.path=='/import' and self.headers.get('Origin')=='http://'+HOST:
                size=int(self.headers['Content-Length'])
                if not 0<size<=4000000:raise ValueError('Excel 请控制在 4 MB 以内')
                return self.send(import_case(self.rfile.read(size)))
            if self.headers.get('Origin') != 'http://'+HOST or self.headers.get_content_type()!='application/json':
                return self.send('请求来源无效',code=403)
            size = int(self.headers['Content-Length'])
            if not 0 < size <= (24000 if url.path=='/standby' else 4096):
                raise ValueError('请求长度异常')
            body=json.loads(self.rfile.read(size))
            if not isinstance(body,dict):raise ValueError('请求体须为对象')
            if url.path=='/example':
                return self.send(import_case())
            if url.path=='/run':
                if not snapshot(body.get('input')).is_file():raise ValueError('输入已失效，请重新选择')
                if type(body.get('standby')) is not int or not 0<=body['standby']<=3:raise ValueError('备用数量须为 0 到 3')
                if body['mode'] not in ('production','production-fast') or body['workers'] not in (3,4):
                    raise ValueError('无效的生产配置')
                levels=list(environment_groups(body.get('environment',[0,.4,.8])).values())
                directory=results_folder(body.get('directory'),RESULTS,ROOT)
                return self.send(work.enqueue(dict(input=body['input'],standby=body['standby'],
                       mode=body['mode'],workers=int(body['workers']),environment=levels,directory=str(directory))))
            if url.path=='/cancel':
                return self.send(work.cancel(body['id']))
            if url.path=='/choose':
                if not picker_lock.acquire(blocking=False):raise ValueError('请先完成当前目录选择')
                try:return self.send(choose_folder(RESULTS))
                finally:picker_lock.release()
        elif url.path in ('/','/app.js','/style.css'):
            name,mime={'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),
                       '/style.css':('style.css','text/css')}[url.path]
            return self.send((WEB/name).read_bytes(),mime+'; charset=utf-8')
        elif url.path=='/history':
            return self.send(dict(runs=history(),jobs=work.public(),directory=str(RESULTS),generated=str(GENERATED)))
        if not post and url.path=='/workbook':
            return self.send(export(base_case()),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        if not post and url.path=='/template':
            self.send_response(200)
            self.send_header('Content-Type','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            self.send_header('Content-Disposition','attachment; filename=case15-v2.xlsx')
            self.end_headers()
            self.wfile.write((ROOT/'excel_entry/templates/十五任务角色距离空白.xlsx').read_bytes())
            return
        rid=parse_qs(url.query)['id'][0]
        runs={r['id']:r for r in history()}
        if rid not in runs:
            raise ValueError('没有已发布的运行')
        root=Path(runs[rid]['path'])
        if post and url.path=='/standby':
            joint=stage(root,'joint_network')
            targets=read(joint/'selected_network.json')['targets']
            score_dirs={'job-'+target:'task/'+target+'/score' for target in targets}
            published=next(row for row in history() if row['id']==rid)
            if not search_slot.acquire(blocking=False):
                return self.send('已有一组联合方案在检查，请稍后再试',code=409)
            try:
                result=preview(joint,lambda t:stage(root,score_dirs[t]),body['failures'],
                               published['standby'],body.get('emergency') is True)
                if result['status']=='feasible':
                    result['scenario']=scenarios.register(rid,result)
                return self.send(result)
            finally:
                search_slot.release()
        sid=parse_qs(url.query).get('variant',[''])[0]
        if url.path=='/analysis':
            item=scenarios.entry(rid,sid)
            if post:
                config=read(GENERATED/rid/'controller.json')
                scenarios.start(rid,sid,root,stage,config,runs[rid])
            return self.send(dict(state=item['state'],step=item['step']))
        if not post and url.path=='/centrality':
            view=parse_qs(url.query)['view'][0]
            index=scenarios.get(rid,sid)['data']['centrality'] if sid else key_nodes(root)
            content=csv_summary(index[view]).encode('utf8')
            self.send_response(200)
            self.send_header('Content-Disposition','attachment; filename='+rid+('-after-' if sid else '-before-')+view+'.csv')
            self.send_header('Content-Type','text/csv; charset=utf-8')
            self.send_header('Content-Length',str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return
        if sid:
            payload=scenarios.get(rid,sid)
            if post and url.path=='/intervene':
                return self.send(compute(root,stage,prepare,payload['data']['chains'],body,snapshot=payload['snapshot']))
            if post and url.path=='/point':
                validate_query(body)
                engine=InteractivePropagation(payload['snapshot'],rid)
                return self.send(engine.point(body['task'],body['model'],body['group'],body['role'],body['se']))
            if not post and url.path=='/data':
                return self.send(payload['data'])
            if not post and url.path in ('/report','/csv'):
                self.send_response(200)
                key=url.path[1:]
                file=payload[key]
                self.send_header('Content-Disposition','attachment; filename='+rid+'-scenario-'+sid[:8]+('.md' if key=='report' else '.csv'))
                self.send_header('Content-Length',str(len(file)))
                self.send_header('Content-Type','application/octet-stream')
                self.end_headers()
                self.wfile.write(file)
                return
            if post or url.path!='/curves':raise ValueError('切换后方案不支持此操作')
        if post and url.path=='/intervene':
            return self.send(compute(root,stage,prepare,data(root)['chains'],body))
        if not post and url.path=='/choices':
            task=parse_qs(url.query)['task'][0]
            joint=stage(root,'source_package')/'joint'
            if task not in {v['task'] for v in read(joint/'selected_chains.json')['chains'].values()}:
                raise ValueError('任务不存在')
            return self.send(alternatives(joint,stage(root,'task/'+task.split('-')[-1]+'/score'),task))
        if post and url.path=='/point':
            validate_query(body)
            with tempfile.TemporaryDirectory() as tmp:
                return self.send(prepare(stage(root,'fit_and_publish'),stage(root,'task_output_structure'),
                                    stage(root,'se_generation')/'samples.json',body,rid,Path(tmp)/'query'))
        if not post and url.path=='/curves':
            params=parse_qs(url.query)
            curves=payload['series'] if sid else read(stage(root,'final_report')/'curves.json')['series']
            return self.send([dict(source_role=c['source_role'],grid_y=c['grid_y'],
                                   inside=c['inside_affected_training_support'])
                              for c in curves if c['task_id']==params['task'][0]
                              and c['group']==params['group'][0] and c['model']==params['model'][0]
                              and c['source_role']!='manifestation'])
        if not post and url.path=='/data':
            return self.send(dict(data(root),analysis=interpretation(root,runs[rid]),centrality=key_nodes(root)))
        if not post and url.path in ('/report','/csv'):
            folder=stage(root,'final_report')
            path=next(folder.glob('*.md')) if url.path=='/report' else folder/'task_results.csv'
            content=path.read_bytes()
            if url.path=='/report':
                heading,_,tail=content.decode('utf-8-sig').partition('\n')
                content=(heading+'\n\n'+markdown(interpretation(root,runs[rid]))+tail).encode('utf8')
                if 'node_centrality' not in read(root/'commit.json')['stages']:
                    content+=('\n\n'+describe(key_nodes(root))).encode('utf8')
            self.send_response(200)
            self.send_header('Content-Disposition','attachment; filename='+rid+path.suffix)
            self.send_header('Content-Type','application/octet-stream')
            self.end_headers()
            self.wfile.write(content)
            return
        self.send('未找到',code=404)

    def dispatch(self,post=False):
        try:
            self.handle_request(post)
        except (ValueError,KeyError,TypeError,OSError,StopIteration,AssertionError) as exc:
            self.send(str(exc)[:240],code=400)

    do_GET=dispatch

    def do_POST(self):
        self.dispatch(True)


if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',8765),Handler)
    threading.Thread(target=work.worker,daemon=True).start()
    print('http://'+HOST,flush=True)
    server.serve_forever()

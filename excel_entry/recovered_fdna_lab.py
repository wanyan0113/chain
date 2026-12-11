"""Local reviewed recovery FDNA UI; generated files are immutable snapshots."""
import json
import gzip
from pathlib import Path
import re
import shutil
import uuid

from design.knowledge import read_knowledge_json
from fdna.recovered_plan_fdna import run

ROOT=Path(__file__).resolve().parents[1]
PREFIX='/recovery-fdna'
STORE=ROOT/'generated/recovered-fdna-web'


def source_path(folder):
    binding=json.loads((folder/'source_ref.json').read_text(encoding='utf8'))['sha256']
    if not isinstance(binding,str) or not re.fullmatch('[0-9a-f]{64}',binding):raise ValueError('源报告摘要无效')
    return STORE/'sources'/(binding+'.json.gz')


def public(result,token):
    return dict(status=result['status'],ledger=result['ledger'],review=result['review'],pending=result['pending'],
                targets=result['targets'],weighted_effectiveness=result['weighted_effectiveness'],
                verification=result['independent_verification'],source_id=token,
                download_url=f'{PREFIX}/artifacts/{token}/report.json',
                review_url=f'{PREFIX}/artifacts/{token}/review.json',
                source_url=f'{PREFIX}/artifacts/{token}/recovery.json')


def get(path):
    files={PREFIX:('recovered_fdna.html','text/html; charset=utf-8'),
           PREFIX+'/':('recovered_fdna.html','text/html; charset=utf-8'),
           PREFIX+'/app.js':('recovered_fdna.js','text/javascript; charset=utf-8')}
    if path in files:
        name,mime=files[path];return 200,(ROOT/'excel_entry'/name).read_bytes(),mime
    bundle=re.fullmatch(re.escape(PREFIX)+r'/artifacts/([0-9a-f]{32})/bundle\.zip',path)
    if bundle:
        folder=STORE/bundle[1]
        if (folder/'report.json').is_file() and (folder/'source_ref.json').is_file():
            from fdna.recovery_bundle import pack
            report=read_knowledge_json((folder/'report.json').read_text(encoding='utf8'))
            return 200,pack(source_path(folder).read_bytes(),report),'application/zip'
    match=re.fullmatch(re.escape(PREFIX)+r'/artifacts/([0-9a-f]{32})/(report|review|recovery)\.json',path)
    if match:
        if match[2]=='recovery' and (STORE/match[1]/'source_ref.json').is_file():
            return 200,gzip.decompress(source_path(STORE/match[1]).read_bytes()),'application/json; charset=utf-8'
        target=STORE/match[1]/(match[2]+'.json')
        if target.is_file():return 200,target.read_bytes(),'application/json; charset=utf-8'
    return 404,b'Not found','text/plain'


def process(path,document):
    comparison=path==PREFIX+'/api/compare'
    if path==PREFIX+'/api/import':
        recovery=document;review=None
        if not isinstance(recovery,dict):raise ValueError('恢复报告须为JSON对象')
        # Bound web computation before invoking the independent scheduling audit.
        if not isinstance(recovery.get('ranked_plans'),list) or not 1<=len(recovery['ranked_plans'])<=20:
            raise ValueError('网页仅接受包含1至20个恢复方案的原引擎报告')
        normal=recovery.get('input_snapshot',{}).get('normal_report',{})
        scene=normal.get('search_scene',{})
        if not 1<=len(scene.get('tasks',[]))<=6 or len(scene.get('artifacts',[]))>100:
            raise ValueError('恢复报告任务或装备规模超出网页范围')
    elif path in (PREFIX+'/api/evaluate',PREFIX+'/api/compare'):
        if not isinstance(document,dict) or set(document)!={'source_id','review'}:
            raise ValueError('须提供来源编号与审查记录')
        token=document['source_id']
        if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):raise ValueError('来源编号无效')
        folder=STORE/token
        if not (folder/'source_ref.json').is_file():raise ValueError('来源报告不存在，请重新导入')
        source=source_path(folder)
        if not source.is_file():raise ValueError('来源报告不存在，请重新导入')
        recovery=read_knowledge_json(gzip.decompress(source.read_bytes()).decode('utf8'));review=document['review']
    else:raise ValueError('未知操作')
    if comparison:
        from fdna.timed_fdna_comparison import run as compare
        snapshot=read_knowledge_json((folder/'report.json').read_text(encoding='utf8'))
        if snapshot.get('format_version')!='recovered-plan-fdna-report-1.0' or snapshot['status']!='complete':
            raise ValueError('请先完成恢复方案FDNA审查与计算，再生成对照')
        result=compare(recovery,snapshot['review'],review,scenario=snapshot['ledger']['scenario'])
    else:result=run(recovery,review)
    sources=STORE/'sources';sources.mkdir(parents=True,exist_ok=True)
    binding=result['recovery_sha256'];cached=sources/(binding+'.json.gz')
    if not cached.exists():
        try:
            with gzip.open(cached,'xb') as stream:
                stream.write(json.dumps(recovery,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf8'))
        except OSError:
            cached.unlink(missing_ok=True)
            raise
    token=uuid.uuid4().hex;folder=STORE/token;folder.mkdir(parents=True,exist_ok=False)
    try:
        for name,value in [('report',result),('review',result['review']),('source_ref',dict(sha256=binding))]:
            with (folder/(name+'.json')).open('x',encoding='utf8') as stream:
                json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
    except OSError:
        shutil.rmtree(folder)
        raise
    if comparison:
        return dict(status=result['status'],review=result['review'],pending=result['pending'],
                    fixed_baseline=result['fixed_baseline'],fixed_ledger=result['fixed_ledger'],rows=result['rows'],
                    fixed_weighted_output=result['fixed_weighted_output'],recovered_weighted_output=result['recovered_weighted_output'],
                    recovery_gain=result['recovery_gain'],verification=result['independent_verification'],
                    source_id=token,download_url=f'{PREFIX}/artifacts/{token}/report.json',
                    review_url=f'{PREFIX}/artifacts/{token}/review.json')
    return public(result,token)


def post(handler,path):
    origin=f'http://127.0.0.1:{handler.server.server_port}'
    if handler.headers.get('Host')!=origin.removeprefix('http://') or handler.headers.get('Origin',origin)!=origin:
        return handler.send(403,b'Forbidden','text/plain')
    try:
        size=int(handler.headers.get('Content-Length','0'))
        limit=96*1024*1024 if path.endswith('/import') else 2*1024*1024
        if not 0<size<=limit:raise ValueError('报告或审查记录超出网页大小限制')
        document=read_knowledge_json(handler.rfile.read(size).decode('utf-8-sig'))
        result=process(path,document)
    except (ValueError,KeyError,TypeError,IndexError) as exc:
        return handler.send(400,json.dumps(dict(error=str(exc)),ensure_ascii=False).encode('utf8'),'application/json; charset=utf-8')
    except OSError:
        return handler.send(507,json.dumps(dict(error='无法保存报告，请检查磁盘空间后重试'),ensure_ascii=False).encode('utf8'),'application/json; charset=utf-8')
    return handler.send(200,json.dumps(result,ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8')

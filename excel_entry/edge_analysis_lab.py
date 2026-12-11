"""Browser orchestration of the existing frozen FDNA edge/path engines."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from fdna.edge_analysis import analyze, default_config, validate_config, enumerate_paths, edge_id
from fdna.edge_analysis_io import direct_jobs, fitted_jobs, outputs, source_provenance
from fdna.edge_analysis_verify import verify
from fdna.structure import digest
from fdna.workflow_common import make_model, write_bundle

ROOT=Path(__file__).resolve().parents[1]
PREFIX='/experiment-lab/edge-analysis'
MAX_UPLOAD=8*1024*1024
CHARTS={'ranking':'边损失排名','response':'受损响应曲线','curves':'累计受损曲线','path':'路径证据示意','nodes':'节点损失排名'}


def check(ok,message):
    if not ok:raise ValueError(message)


def wire_numbers(value):
    """JSON.stringify writes 30.0 as 30; bind numeric values, not spelling."""
    if type(value) is float and math.isfinite(value) and value.is_integer():return int(value)
    if isinstance(value,dict):return {k:wire_numbers(v) for k,v in value.items()}
    if isinstance(value,list):return [wire_numbers(v) for v in value]
    return value


def json_upload(value):
    # Raw uploaded text preserves numeric spelling for legacy data_sha256 bindings.
    return json.loads(value) if isinstance(value,str) else value


def example(name):
    from .experiment_lab import read
    check(name in ('diamond','ordered','selected','differentiated','confluence','capabilities','route_validation','physical'),'未知能力网示例')
    if name=='physical':
        folder=ROOT/'generated/physical-equipment-demo/inputs'
        check((folder/'input.json').is_file(),'请先运行 python -B -m workflow_tools.verify_physical_equipment --output-dir generated/physical-equipment-demo')
        bundle=read(folder/'input.json');config=read(folder/'config.json')
    elif name in ('diamond','selected','differentiated','confluence','capabilities'):
        folder=ROOT/{'diamond':'data/fdna/edge_path_analysis','selected':'data/fdna/fifteen_capability_states','differentiated':'data/fdna/fifteen_differentiated','confluence':'data/fdna/three_task_confluence','capabilities':'data/fdna/member_capability_states'}[name]
        bundle=read(folder/'input.json')
        config=read(folder/'config.json')
    elif name=='route_validation':
        edges=[dict(feeder=a,receiver=b) for a,b in [('S1','C'),('S2','C'),('C','D1'),('C','D2'),('D1','T1'),('D2','T1'),('C','T2')]]
        model=make_model(dict(id='route_validation',nodes=['S1','S2','C','D1','D2','T1','T2'],edges=edges))
        for e in model['edges']:e.update(alpha=.6,beta=80.)
        for n in model['nodes']:n['label']={'S1':'S1 · 侦察供给1','S2':'S2 · 侦察供给2','C':'C · 共享决策','D1':'D1 · 决策分支1','D2':'D2 · 决策分支2','T1':'T1 · 打击能力1','T2':'T2 · 打击能力2'}[n['id']]
        bundle=dict(id='route_validation',model=model,basis='Synthetic independent-edge route validation only; routes are dependency paths, not executable alternative plans',data_kind='simulated',
                    scenarios=[dict(id=f'baseline-{v}',basis='explicit synthetic root SE',node_values={'S1':v,'S2':v}) for v in (30.,70.)])
        config=default_config({'T1':1.,'T2':1.},['S1','S2'])
        config['route_analysis']=dict(edge_probabilities=[dict(**e,probability=.8) for e in edges],probability_basis='Explicit synthetic independent relation success p=0.8; not observed and not inferred from FDNA alpha/beta')
    else:
        edges=[dict(feeder=a,receiver=b) for a,b in [('O','C1'),('C1','C2'),('C2','F')]]
        model=make_model(dict(id='ordered_four_web',nodes=['O','C1','C2','F'],edges=edges))
        for e in model['edges']:e.update(alpha=.6,beta=80.)
        labels={'O':'探知产品','C1':'协调1产品','C2':'协调2产品','F':'执行结果'}
        for n in model['nodes']:n['label']=labels[n['id']]
        bundle=dict(id='ordered_four_web',model=model,basis='网页四环节合成产品网，alpha=.6 beta=80；不读取链评分作为SE',
                    data_kind='simulated',scenarios=[dict(id=f'baseline-{i}',basis='预先声明的合成根产品质量',node_values={'O':v}) for i,v in enumerate((30.,70.))],
                    training_ranges={e['receiver']:{e['feeder']:[0.,100.]} for e in edges})
        config=default_config({'F':1.},['O'])
    config.update(max_paths=250,max_evaluations=12000)
    payload=dict(mode='edge_analysis',source_kind='direct',input=bundle,config=config)
    return dict(request=payload,preview=preview(payload),description='预设合成案例；指标与权重是显式演示假设，可编辑后重新计算。')


def prepare(payload,require_config=True):
    check(isinstance(payload,dict) and payload.get('mode')=='edge_analysis','未知能力依赖分析请求')
    kind=payload.get('source_kind')
    allowed={'mode','source_kind','config','source_sha256'}
    if kind=='direct':
        allowed|={'input'}
        check(set(payload)<=allowed and 'input' in payload,'直接输入须提供模型场景JSON，不接受文件路径')
        jobs=direct_jobs(payload['input'])
    else:
        check(kind=='fitted','请选择显式模型或冻结拟合报告')
        allowed|={'report','samples','mapping'}
        check(set(payload)<=allowed and {'report','samples'}<=set(payload),'拟合输入须同时提供报告和JSON样本')
        report,samples=json_upload(payload['report']),json_upload(payload['samples'])
        check(isinstance(report,dict) and isinstance(samples,list),'拟合报告须为JSON对象，SE样本须为JSON记录数组')
        jobs=fitted_jobs(report,samples,json_upload(payload.get('mapping')))
    check(0<len(jobs)<=3,'网页一次最多分析3个模型版本，请拆分或使用命令行')
    for j in jobs:
        check(len(j['model']['nodes'])<=40 and len(j['model']['edges'])<=40,'网页支持最多40个能力节点、40条依赖边；更大网络请使用命令行')
    source={k:v for k,v in payload.items() if k not in ('config','source_sha256')}
    sha=digest(wire_numbers(source))
    if 'source_sha256' in payload:check(payload['source_sha256']==sha,'输入已变化，请重新预览并确认评价目标')
    if require_config:
        config=payload.get('config')
        for j in jobs:validate_config(config,j['model'])
        check(config['max_paths']<=250 and config['max_path_states']<=10000,'网页路径上限为250条、10000个搜索状态')
        check(config['max_evaluations']<=12000,'网页重算上限为12000次')
        check(config['combination_budget']<=5 and config['random_repetitions']<=10,'网页累计预算最多5条边、随机对照最多10组')
        check(len(config['retained_fractions'])<=8,'网页单边受损档位最多8个')
        for j in jobs:
            count=len(j['scenarios'])
            if config['baseline_policy']=='first_holdout':count=min(count,1)
            elif config['baseline_policy']=='evenly_spaced_holdout':count=min(count,config['baseline_count'])
            check(count<=12,'网页每个模型最多选取12个基准，请调整基准策略')
            E=len(j['model']['edges'])
            # A necessary lower bound; the engine enforces the exact shared budget.
            F=len(config['retained_fractions']);N=len(j['model']['nodes'])
            check((E*(E-1)//2+E+N*F)*count<=config['max_evaluations'],'节点与完整双边分析超出重算预算，请减少基准或使用命令行')
    return jobs,sha


def validate_request(payload):
    _,sha=prepare(payload)
    result=deepcopy(payload);result['source_sha256']=sha
    return result


def preview(payload):
    from .capability_structure_lab import preview as structure_preview
    if isinstance(payload,dict) and payload.get('source_kind')=='topology':
        return structure_preview(payload)
    if isinstance(payload,dict) and payload.get('mode')=='capability_structure':payload={**payload,'mode':'edge_analysis'}
    try:jobs,sha=prepare(payload,False)
    except (ValueError,KeyError,TypeError) as exc:
        result=structure_preview(payload);result['fdna_unavailable_reason']=str(exc)
        return result
    model=jobs[0]['model']
    roots=sorted({n['id'] for n in model['nodes']}-{e['receiver'] for e in model['edges']})
    config=deepcopy(payload.get('config')) if isinstance(payload.get('config'),dict) else default_config({},roots)
    config['max_paths']=min(config.get('max_paths',250),250)
    config['max_evaluations']=min(config.get('max_evaluations',12000),12000)
    config['max_path_states']=min(config.get('max_path_states',10000),10000)
    # Uploaded inputs never receive inferred business weights.
    return dict(source_sha256=sha,config=config,fdna_ready=True,
                models=[dict(id=j['id'],name=j.get('model_name',j['id']),fit_group=j.get('fit_group'),
                             nodes=[dict(id=n['id'],label=n['label']) for n in j['model']['nodes']],
                             edges=j['model']['edges'],baselines=len(j['scenarios']),
                             physical_identity=j.get('mapping',{}).get('sidecar',{}).get('physical_identity'),
                             capability_instances=j.get('mapping',{}).get('sidecar',{}).get('capability_instances') if j.get('mapping',{}).get('sidecar',{}).get('physical_identity') else None,
                             data_kind=j.get('data_kind'),mapping_status=j.get('mapping',{}).get('status')) for j in jobs])


def summarize(report,audit,job_id):
    models=[]
    for j in report['jobs']:
        source=j['model_snapshot'];branches=j['edges']
        models.append(dict(id=j['id'],name=source.get('model_name',j['id']),fit_group=source.get('fit_group'),
            data_kind=source.get('data_kind'),mapping_status=source.get('mapping',{}).get('status'),
            node_semantics=source.get('mapping',{}).get('sidecar',{}).get('policies',{}).get('node_identity'),
            task_conditioning=source.get('task_conditioning'),task_contexts=source.get('task_contexts',[]),
            scenario=source.get('mapping',{}).get('sidecar',{}).get('scenario'),
            nodes=[dict(id=n['id'],label=n['label']) for n in source['model']['nodes']],
            edges=[dict(feeder=e['feeder'],receiver=e['receiver']) for e in source['model']['edges']],
            weights=j['weights'],rankings=branches['rankings'],covered_rankings=branches['covered_rankings'],
            structure=j.get('structure'),structure_comparison=j.get('structure_comparison'),route_criticality=j.get('route_criticality'),
            nodes_analysis={k:v for k,v in j.get('nodes_analysis',{}).items() if k!='records'},
            equipment_analysis=j.get('equipment_analysis'),
            common_baselines=branches['common_baselines'],covered_baselines=branches['covered_baselines'],
            available_baselines=branches['available_baselines'],exclusions=branches['exclusions'],
            binding_frequencies=branches['binding_frequencies'],stability=branches['stability'],
            edge_status=branches['status'],
            paths=[{k:v for k,v in p.items() if k!='source_instances'} for p in j['paths']['paths']],
            local_path_rankings=j['paths']['local_rankings'],path_search_complete=j['paths']['search_complete'],
            path_joint_rankings=[dict(budget=g['budget'],**r) for g in j['paths']['joint_by_budget'] for r in g['rankings']],
            pair_rankings=[dict(**r,edges=next(s['changes'] for s in j['combinations']['records'] if s['id']==r['id'])) for r in j['combinations']['pair_rankings']],curves=j['combinations']['curves']['summaries'],
            curve_orders=j['combinations']['curves']['orders'],curve_baselines=j['combinations']['curves']['common_baselines'],
            curve_selection_baselines=j['combinations']['curves']['selection_baselines'],
            adaptive_status=j['combinations']['curves']['adaptive_status'],effective_budget=j['combinations']['curves']['effective_budget']))
    return dict(mode='edge_analysis',job_id=job_id,status=report['status'],path_status=report['path_status'],
                origin='本次实际计算并独立核验',source_sha256=report['provenance']['web_source_sha256'],
                config=report['config_snapshot'],verification=audit,models=models)


def run_job(request,path,phase):
    from .experiment_lab import save
    jobs,sha=prepare(request)
    phase('按冻结模型重算节点、单边、路径及组合受损')
    web_files=['edge_analysis_lab.py','capability_structure_lab.py','edge_analysis_lab.html','edge_analysis_lab.js','edge_analysis_lab.css','route_criticality.js','app.py','experiment_lab.py']
    web_hashes={name:hashlib.sha256((ROOT/'excel_entry'/name).read_bytes()).hexdigest() for name in web_files}
    report=analyze(jobs,request['config'],dict(**source_provenance(),web_source_sha256=sha,
                   web_source_file_sha256=web_hashes,entry='local_web'))
    phase('独立标量重算与路径差分核验')
    audit=verify(report)
    phase('生成排名、图表与下载报告')
    directory=Path(path)/'artifacts'
    content=outputs(report,audit)
    content['web_request.json']=json.dumps(request,ensure_ascii=False,allow_nan=False,indent=2)
    write_bundle(directory,content)
    save(Path(path)/'report.json',report)
    result=summarize(report,audit,Path(path).name)
    with ZipFile(Path(path)/'analysis.zip','w',ZIP_DEFLATED) as archive:
        for file in sorted(directory.rglob('*')):
            if file.is_file():archive.write(file,file.relative_to(directory).as_posix())
    return result


def get(path):
    from . import experiment_lab as lab
    static={'':('edge_analysis_lab.html','text/html; charset=utf-8'),
            '/':('edge_analysis_lab.html','text/html; charset=utf-8'),
            '/app.js':('edge_analysis_lab.js','text/javascript; charset=utf-8'),
            '/style.css':('edge_analysis_lab.css','text/css; charset=utf-8'),
            '/route-criticality.js':('route_criticality.js','text/javascript; charset=utf-8')}
    suffix=path[len(PREFIX):]
    if suffix in static:
        filename,mime=static[suffix]
        return 200,(ROOT/'excel_entry'/filename).read_bytes(),mime
    match=re.fullmatch(r'/examples/(diamond|ordered|selected|differentiated|confluence|capabilities|route_validation|physical)',suffix)
    if match:return 200,json.dumps(example(match[1]),ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'
    match=re.fullmatch(r'/jobs/([0-9a-f]{32})/(report\.json|request\.json|bundle\.zip|charts/[1-3]/(?:ranking|response|curves|path|nodes|structure)|edge/[0-2]/edge-[0-9a-f]{16}/[0-7]|node/[0-2]/[0-9]+/[0-7]|path/[0-2]/path-[0-9a-f]{16})',suffix)
    if not match:return 404,b'Not found','text/plain'
    job_id,resource=match.groups();root=lab.job_path(job_id)
    check(lab.read(root/'request.json').get('mode') in ('edge_analysis','capability_structure'),'该任务不是能力依赖分析')
    check(lab.read(root/'status.json')['status']=='completed','分析尚未完成')
    if resource in ('report.json','request.json'):
        return 200,(root/resource).read_bytes(),'application/json; charset=utf-8'
    if resource=='bundle.zip':return 200,(root/'analysis.zip').read_bytes(),'application/zip'
    if resource.startswith('charts/'):
        _,index,kind=resource.split('/')
        file=(root/'artifacts'/f'job-{index}'/'结构分析'/'结构排名.png') if kind=='structure' else root/'artifacts'/f'job-{index}_{CHARTS[kind]}.png'
        if not file.is_file():return 404,b'Not found','text/plain'
        return 200,file.read_bytes(),'image/png'
    report=lab.read(root/'report.json');parts=resource.split('/');index=int(parts[1])
    check(index<len(report['jobs']),'未知模型版本')
    j=report['jobs'][index]
    if parts[0]=='node':
        nodes=sorted(n['id'] for n in j['model_snapshot']['model']['nodes'])
        position=int(parts[2]);fraction_index=int(parts[3])
        check(position<len(nodes) and fraction_index<len(report['config_snapshot']['retained_fractions']),'未知能力节点或档位')
        node=nodes[position];fraction=report['config_snapshot']['retained_fractions'][fraction_index]
        value=dict(node=node,fraction=fraction,mapping=j['model_snapshot'].get('mapping',{}).get('sidecar',{}).get('capability_instances',{}).get(node),task_contexts=j['model_snapshot'].get('task_contexts',[]),responses=[r for r in j.get('nodes_analysis',{}).get('records',[]) if r['id']==node and r['fraction']==fraction])
    elif parts[0]=='edge':
        edge=next(((e['feeder'],e['receiver']) for e in j['model_snapshot']['model']['edges'] if edge_id(e['feeder'],e['receiver'])==parts[2]),None)
        check(edge is not None,'未知依赖边')
        fractions=report['config_snapshot']['retained_fractions'];position=int(parts[3])
        check(position<len(fractions),'未知受损档位')
        fraction=fractions[position]
        value=dict(edge=list(edge),fraction=fraction,
                   responses=[r for r in j['edges']['records'] if any((a,b,rho)==(*edge,fraction) for a,b,rho in r['changes'])],
                   branches=[r for r in j['edges']['branch_records'] if (r['feeder'],r['receiver'],r['fraction'])==(*edge,fraction)])
    else:
        p=next((p for p in j['paths']['paths'] if p['id']==parts[2]),None)
        check(p is not None,'未知路径')
        value=dict(path=p,local=[r for r in j['paths']['local_records'] if r['id']==p['id']],
                   joint=[r for g in j['paths']['joint_by_budget'] for r in g['records'] if r['id']==p['id']])
    return 200,json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf8'),'application/json; charset=utf-8'

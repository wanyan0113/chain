"""Independent structural tasks on the capability analysis page."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from fdna.graph_analysis import topology, from_model, analyze
from fdna.graph_analysis_verify import verify
from fdna.graph_analysis_io import outputs, provenance, git_commit
from fdna.structure import digest
from fdna.edge_analysis import default_config


def prepare(payload):
    from .edge_analysis_lab import check, json_upload, wire_numbers
    check(isinstance(payload,dict) and payload.get('mode') in ('capability_structure','edge_analysis'),'未知结构分析请求')
    kind=payload.get('source_kind');allowed={'mode','source_kind','source_sha256','config'}
    if kind in ('direct','topology'):
        allowed.add('input');check('input' in payload,'须提供拓扑或模型JSON')
        raw=payload['input']
        if kind=='topology':graph=topology(raw)
        else:
            check(isinstance(raw,dict) and set(raw)<= {'id','model','extension','scenarios','basis','data_kind','mapping','training_ranges'},'未知模型输入字段')
            graph=from_model(raw['model'],raw.get('mapping'))
        graphs=[graph]
    else:
        check(kind=='fitted','未知结构来源')
        allowed|={'report','samples','mapping'}
        report=json_upload(payload.get('report'));check(isinstance(report,dict),'须提供冻结报告对象')
        network=report['network_snapshot'];mapping=json_upload(payload.get('mapping'))
        # Structural projection needs the declared network, never fits or samples.
        model=dict(id=network['id'],nodes=[n if isinstance(n,dict) else dict(id=n,label=n) for n in network['nodes']],edges=network['edges'])
        graphs=[from_model(model,mapping)]
    check(set(payload)<=allowed,'结构请求包含未知字段，不接受文件路径或加权配置')
    for graph in graphs:topology(graph,max_nodes=80,max_edges=400)
    source={k:v for k,v in payload.items() if k not in ('config','source_sha256')};source['mode']='edge_analysis'
    sha=digest(wire_numbers(source))
    if 'source_sha256' in payload:check(sha==payload['source_sha256'],'输入已变化，请重新预览')
    return graphs,sha


def validate_request(payload):
    from .edge_analysis_lab import check
    check(payload.get('mode')=='capability_structure','结构任务模式错误')
    _,sha=prepare(payload);result=deepcopy(payload);result['source_sha256']=sha
    return result


def preview(payload):
    graphs,sha=prepare(payload)
    roots=sorted({n['id'] for n in graphs[0]['nodes']}-{e['receiver'] for e in graphs[0]['edges']})
    config=default_config({},roots)
    return dict(source_sha256=sha,config=config,fdna_ready=False,
                models=[dict(id=g['id'],name=g['id'],nodes=g['nodes'],edges=g['edges'],baselines=0,
                             data_kind='unspecified',mapping_status='declared' if any('mapping' in n for n in g['nodes']) else None) for g in graphs])


def run_job(request,path,phase):
    from .experiment_lab import save
    graphs,sha=prepare(request);jobs=[];files={};audits=[];models=[]
    for i,graph in enumerate(graphs):
        phase('计算有向无权结构指标，不执行FDNA重算')
        structure=analyze(graph)
        phase('独立距离与最短路径计数核验')
        audit=verify(structure);audits.append(audit)
        jobs.append(dict(id=graph['id'],structure=structure,structure_comparison=None))
        files.update({f'job-{i+1}/结构分析/'+k:v for k,v in outputs(structure,audit).items()})
        models.append(dict(id=graph['id'],name=graph['id'],nodes=graph['nodes'],edges=graph['edges'],weights={},
                           structure=structure,structure_comparison=None,data_kind='unspecified',mapping_status=None))
    report=dict(format_version='capability-structure-web-1.0',status='complete',mode='capability_structure',jobs=jobs,
                provenance=dict(web_source_sha256=sha,git_commit=git_commit(),source_file_sha256=provenance(),
                                web_source_file_sha256={name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                                                        for name in ('capability_structure_lab.py','edge_analysis_lab.py','edge_analysis_lab.js','edge_analysis_lab.html','edge_analysis_lab.css','app.py','experiment_lab.py')}),fdna_executed=False)
    save(Path(path)/'report.json',report)
    files['web_request.json']=json.dumps(request,ensure_ascii=False,indent=2,allow_nan=False)
    files['结构运行记录.json']=json.dumps(report['provenance'],ensure_ascii=False,indent=2)
    from fdna.workflow_common import write_bundle
    directory=Path(path)/'artifacts';write_bundle(directory,files)
    with ZipFile(Path(path)/'analysis.zip','w',ZIP_DEFLATED) as archive:
        for file in sorted(directory.rglob('*')):
            if file.is_file():archive.write(file,file.relative_to(directory).as_posix())
    return dict(mode='capability_structure',job_id=Path(path).name,status='complete',source_sha256=sha,
                origin='独立有向无权结构分析；未执行FDNA',config=request.get('config'),
                verification=dict(status='passed',structure=audits),models=models,fdna_executed=False)

"""Two directed, unit-length views of the accepted chain selection."""
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
import shutil

from .graph_analysis import EQUIPMENT_VERSION, analyze, from_model, rank_values, require
from .graph_analysis_verify import verify
from .graph_analysis_io import outputs
from .workflow_common import write_bundle, dumps
from .formation_source import file_hash

TITLES={'equipment':'装备通信网','outputs':'任务产出网'}
ROLES={'insight':'侦察','coordination':'决策','manifestation':'执行','relay':'中继'}
NAMES={'degree':'度中心性','betweenness_normalized':'介数中心性',
       'closeness_out':'下游接近中心性','closeness_in':'上游接近中心性',
       'in_degree':'入度','out_degree':'出度','harmonic_out':'下游调和中心性','harmonic_in':'上游调和中心性'}
FILENAME='关键节点汇总.json'


def projections(network,sidecar):
    nodes={v['id']:v for v in sidecar['outputs']}
    require(len(nodes)==len(sidecar['outputs'])==len(network['nodes']) and set(nodes)==set(network['nodes']),
            '产出节点与装备身份映射不一致')
    projected=from_model(dict(network,nodes=[dict(id=k) for k in network['nodes']]))
    task_map=defaultdict(set)
    roles=defaultdict(set)
    for entry in projected['nodes']:
        n=nodes[entry['id']]
        uid=n['physical_id']
        task_map[uid].add(n['task_id'])
        roles[uid].add(n['role'])
        entry['label']=' · '.join([n['task_id'],ROLES[n['role']],uid])
        entry['mapping']={k:n[k] for k in ('task_id','role','physical_id','artifact_id')}
    dependencies={(e['feeder'],e['receiver']) for e in network['edges']}
    pairs=set()
    duplicates=internal=0
    for edge in sidecar['dependency_reviews']:
        pair=(edge['feeder'],edge['receiver'])
        require(pair in dependencies,'通信与已发布能力依赖不一致')
        dependencies.remove(pair)
        path=edge['physical_path']
        require(isinstance(path,list) and len(path)>=2 and all(isinstance(x,str) and x for x in path)
                and [nodes[k]['physical_id'] for k in pair]==[path[0],path[-1]]
                and all(nodes[k]['task_id']==edge['task_id'] for k in pair),'物理路径端点与任务不一致')
        for uid in path[1:-1]:
            roles[uid].add('relay')
            task_map[uid].add(edge['task_id'])
        for a,b in zip(path,path[1:]):
            if a==b:internal+=1
            elif (a,b) in pairs:duplicates+=1
            else:pairs.add((a,b))
    require(not dependencies,'已发布边缺少实物路径')
    physical=dict(format_version=EQUIPMENT_VERSION,id=network['id']+'_equipment',
        nodes=[dict(id=u,label=u,mapping=dict(tasks=sorted(task_map[u]),roles=sorted(roles[u]))) for u in sorted(roles)],
        edges=[dict(feeder=a,receiver=b) for a,b in sorted(pairs)],
        source=dict(internal_transfers=internal,repeated_arcs=duplicates,scope='selected_physical_paths'))
    return dict(equipment=physical,outputs=projected)


def calculate(network,sidecar,*,independent=False):
    views={}
    for key,raw in projections(network,sidecar).items():
        physical=key=='equipment'
        result=analyze(raw,equipment=physical)
        audit=verify(result,equipment=physical) if independent else dict(status='skipped',reason='duplicate topology replay disabled')
        n=len(result['nodes'])
        total=rank_values([dict(id=v['id'],degree=(v['in_degree']+v['out_degree'])/(n-1) if n>1 else 0.)
                           for v in result['nodes']],'degree',result['tie_tolerance'])
        for v in total:v['value']=v['degree']
        rankings=dict(result['rankings'],degree=total)
        indexes={k:{e['id']:e for e in rankings[k]} for k in NAMES}
        rows=[]
        for v in result['nodes']:
            uid=v['id']
            mapping=v['mapping']
            jobs=mapping['tasks'] if physical else [mapping['task_id']]
            labels=mapping['roles'] if physical else [mapping['role']]
            cells=dict(id=uid,label=v['label'],unit=uid if physical else mapping['physical_id'],
                       tasks=jobs,roles=[ROLES[x] for x in labels])
            for metric,index in indexes.items():
                ranked=index[uid]
                cells[metric]=ranked['value']
                cells[metric+'_rank']=ranked['rank']
                cells[metric+'_ties']=ranked['tie_size']
            rows.append(cells)
        rows.sort(key=lambda row:(row['betweenness_normalized_rank'],row['id']))
        view=dict(title=TITLES[key],nodes=n,edges=result['graph_summary']['edges'],
                  components=len(result['graph_summary']['weak_components']),metrics=NAMES,rows=rows,audit=audit,
                  topology_sha256=result['topology_sha256'])
        views[key]=(view,result)
    return views


def summary(network,sidecar):
    return {k:v for k,(v,_) in calculate(network,sidecar).items()}


def csv_summary(view):
    file=io.StringIO(newline='')
    out=csv.writer(file)
    out.writerow(['节点','装备','关联任务','角色',*[s for v in NAMES.values() for s in (v,v+'名次',v+'并列数')]])
    for r in view['rows']:
        out.writerow([r['id'],r['unit'],' / '.join(r['tasks']),' / '.join(r['roles']),
                      *[r[k+tail] for k in NAMES for tail in ('','_rank','_ties')]])
    return '\ufeff'+file.getvalue()


def describe(views):
    lines=['## 关键节点与结构中心性','',
           '装备通信网合并同编号实体，计入实际中继，去除同机自环与重复有向边。任务产出网保留各任务的角色产出，中继只作通信条件。',
           '有向无权，度中心性为（入度＋出度）/(节点数−1)，双向联系可使其大于 1。介数不含端点；上下游接近性按全图可达比例修正。指标分别排名，保留所有并列。','']
    for key,v in views.items():
        lines.extend([f"### {v['title']} · {v['nodes']} 个节点，{v['edges']} 条边，{v['components']} 个弱连通分量",'',
                      '| 指标 | 最高值 | 并列数 | 排名第一的节点 |','|---|---:|---:|---|'])
        for metric,name in list(NAMES.items())[:4]:
            best=[a for a in v['rows'] if a[metric+'_rank']==1]
            lines.append(f"| {name} | {best[0][metric]:.6g} | {len(best)} | "+
                         ('、'.join(a['label'].replace('|','／') for a in best) if best[0][metric]>0 else '全部为零，没有正值')+' |')
        lines.extend(['',f"独立复算：{v['audit']['status']}。详见 [{v['title']}明细]({key}/中心性与排名.csv) 和 [结构图]({key}/结构排名.png)。",''])
    lines.extend(['结构位置不等同于故障损失、实际可靠性或干预收益。共享装备不会自动产生跨任务能力依赖边。',''])
    return '\n'.join(lines)


def publish(structure,destination,*,fast=False):
    structure=Path(structure)
    network=json.loads((structure/'network.json').read_bytes())
    side=json.loads((structure/'sidecar.json').read_bytes())
    views=calculate(network,side,independent=not fast)
    index={k:v for k,(v,_) in views.items()}
    files={FILENAME:dumps(index),'关键节点分析.md':describe(index)}
    for k,(view,report) in views.items():
        for name,value in outputs(report,view['audit'],title=TITLES[k]).items():
            files[k+'/'+name]=value
        files[k+'/中心性与排名.csv']=csv_summary(view)
    write_bundle(destination,files)
    return index


def include(revision,centrality,required):
    """Copy the immutable artifact and bind it to either report scope."""
    dst=revision/'payload'
    for src in centrality.rglob('*'):
        if not src.is_file() or src==centrality/'manifest.json':continue
        relative=src.relative_to(centrality)
        target=dst/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        require(not target.exists(),'centrality file already exists')
        shutil.copyfile(src,target)
        required.append('payload/'+relative.as_posix())
    report=next(p for p in dst.glob('*.md') if p.name!='关键节点分析.md')
    with report.open('a',encoding='utf8') as stream:
        stream.write('\n\n'+(dst/'关键节点分析.md').read_text(encoding='utf8'))
    # Interactive reports are themselves a sealed bundle. Keep every new file bound.
    manifest=dst/'manifest.json'
    if manifest.is_file():
        logical=json.loads(manifest.read_bytes())
        for path in required:
            if path.startswith('payload/') and path!='payload/manifest.json':
                logical[path[len('payload/'):]]=file_hash(revision/path)
        manifest.write_text(dumps(logical),encoding='utf8')
        required.append('payload/manifest.json')
    if (dst/'figure_index.json').is_file():
        figures=json.loads((dst/'figure_index.json').read_bytes())
        for name in TITLES:
            relative=name+'/结构排名.png'
            figures[relative]=file_hash(dst/relative)
        (dst/'figure_index.json').write_text(dumps(figures),encoding='utf8')
    return sorted(set(required))

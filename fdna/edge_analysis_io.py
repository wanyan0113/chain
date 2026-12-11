"""Validated inputs, reports and CLI for frozen FDNA edge/path analysis."""
import argparse
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import subprocess

from .additive import ADDITIVE_MODEL, validate_extension
from .branch_explanation import fitted_core
from .edge_analysis import analyze
from .edge_analysis_verify import verify
from .engine import MODEL
from .model import ModelError, validate_model
from .network_workflow import read_samples, validate_samples, predictors
from .structure import digest
from .workflow_common import csv_text, dumps, write_bundle, number, text


def source_provenance():
    version=subprocess.run(['git','rev-parse','HEAD'],capture_output=True,text=True,check=False).stdout.strip()
    modules=['engine.py','additive.py','edge_intervention.py','edge_analysis.py','node_analysis.py','edge_analysis_io.py',
             'edge_analysis_verify.py','branch_explanation.py','model.py','workflow_common.py',
             'team_selected_bridge.py','equipment_bridge.py','capability_state_bridge.py','bridge_intake.py',
             'graph_analysis.py','graph_analysis_verify.py','graph_analysis_io.py','route_criticality.py','route_criticality_verify.py','task_conditioned.py',
             'equipment_analysis.py','equipment_recovery.py','physical_migration.py']
    external=['physical_identity.py','criticality_recovery.py','failure_recovery.py','failure_recovery_verify.py']
    return dict(git_commit=version,source_file_sha256={name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in modules},
        task_flow_source_sha256={name:hashlib.sha256((Path(__file__).parent.parent/'task_flow'/name).read_bytes()).hexdigest() for name in external})


def _mapping(mapping, model):
    if mapping is None:
        return dict(status='not_linked_to_members')
    if not isinstance(mapping,dict) or not isinstance(mapping.get('capability_instances'),dict):
        raise ModelError('映射须为转换器导出的衔接依据侧车，含capability_instances')
    nodes={n['id'] for n in model['nodes']}
    if set(mapping['capability_instances'])!=nodes:
        raise ModelError('映射实例与能力节点不一致')
    exported={(r['feeder'],r['receiver']) for r in mapping.get('candidates',[]) if r.get('exported')}
    if exported!={(e['feeder'],e['receiver']) for e in model['edges']}:
        raise ModelError('映射已批准导出边与模型不一致')
    if mapping.get('policies',{}).get('node_identity') in ('scenario_member_capability','scenario_physical_capability'):
        from .capability_state_bridge import validate_sidecar
        validate_sidecar(model,mapping)
    return dict(status='linked_declared_mapping', sidecar=deepcopy(mapping), sidecar_sha256=digest(mapping))


def direct_jobs(bundle):
    if (not isinstance(bundle,dict) or set(bundle)-{'id','model','extension','scenarios','basis','data_kind','mapping','training_ranges','task_conditioning'}
            or not {'id','model','scenarios','basis','data_kind'}<=set(bundle)):
        raise ModelError('直接输入须含id、model、scenarios、basis和data_kind')
    text(bundle['id'],'输入id');text(bundle['basis'],'模型依据')
    if bundle['data_kind'] not in ('simulated','observed'):
        raise ModelError('数据来源须为simulated或observed')
    model=bundle['model'];validate_model(model)
    extension=bundle.get('extension')
    if extension is not None:
        validate_extension(model,extension)
    if not isinstance(bundle['scenarios'],list) or not bundle['scenarios']:
        raise ModelError('直接输入须提供非空基准场景数组')
    roots={n['id'] for n in model['nodes']}-{e['receiver'] for e in model['edges']}
    for scene in bundle['scenarios']:
        if not isinstance(scene,dict) or set(scene)!={'id','basis','node_values'}:
            raise ModelError('基准须且仅含id、basis、node_values')
        text(scene['id'],'基准id');text(scene['basis'],'基准依据')
        if not isinstance(scene['node_values'],dict) or set(scene['node_values'])-roots:
            raise ModelError('基准只可提供已登记根节点输入')
        for n,v in scene['node_values'].items():
            if v is not None:number(v,n,0,100)
    ranges=bundle.get('training_ranges',{})
    if not isinstance(ranges,dict) or set(ranges)-{e['receiver'] for e in model['edges']}:
        raise ModelError('训练范围须按接受节点登记')
    for n,inputs in ranges.items():
        parents={e['feeder'] for e in model['edges'] if e['receiver']==n}
        if not isinstance(inputs,dict) or set(inputs)-parents:
            raise ModelError('训练范围引用非直接供给')
        for bounds in inputs.values():
            if not isinstance(bounds,list) or len(bounds)!=2:
                raise ModelError('训练范围须为上下界数组')
            number(bounds[0],'训练下界',0,100);number(bounds[1],'训练上界',0,100)
            if bounds[0]>bounds[1]:raise ModelError('训练范围倒置')
    mapping=_mapping(bundle.get('mapping'),model)
    conditioning=bundle.get('task_conditioning')
    if conditioning is not None:
        if not isinstance(conditioning,dict) or set(conditioning)!={'mode','basis'} or conditioning['mode']!='independent_task_inputs':raise ModelError('分任务FDNA须明确独立输入模式和依据')
        text(conditioning['basis'],'分任务FDNA依据')
        if not mapping.get('sidecar',{}).get('task_references'):raise ModelError('分任务FDNA须提供任务到节点和边的来源映射')
    return [dict(id=bundle['id'],model=deepcopy(model),scenarios=deepcopy(bundle['scenarios']),
                 extension=deepcopy(extension),training_ranges=deepcopy(ranges),mapping=mapping,
                 data_kind=bundle['data_kind'],basis=bundle['basis'],**({'task_conditioning':deepcopy(conditioning)} if conditioning else {}))]


def fitted_jobs(report, rows, mapping=None):
    if digest(rows)!=report['data_sha256']:
        raise ModelError('SE样本与冻结拟合报告摘要不一致')
    validate_samples(report['network_snapshot'],rows,report['config_snapshot'])
    jobs=[]
    for job in report['jobs']:
        network=report['network_snapshot']
        receivers={e['receiver'] for e in network['edges']}
        local=job['local_fits']
        if len(local)!=len(receivers) or {l['node'] for l in local}!=receivers:
            raise ModelError('冻结拟合任务须且仅含每个接受节点一次')
        for entry in local:
            if entry.get('fit') is None:
                continue
            fits=entry['fit'].get('receivers')
            if not isinstance(fits,list) or len(fits)!=1 or fits[0].get('receiver')!=entry['node']:
                raise ModelError('冻结局部拟合接受节点身份不一致')
            fitted=fits[0]
            if fitted['status']=='fitted':
                parents={e['feeder'] for e in network['edges'] if e['receiver']==entry['node']}
                params=fitted.get('parameters',[])
                if len(params)!=len(parents) or {p['feeder'] for p in params}!=parents:
                    raise ModelError('冻结参数未完整覆盖直接供给，或有重复供给')
                for p in params:
                    number(p['alpha'],'冻结alpha',0,1);number(p['beta'],'冻结beta',0,100)
        model,extension=fitted_core(report,job)
        setting=report['config_snapshot']['models'][job['model']]
        if setting['model'] not in (MODEL,ADDITIVE_MODEL):
            raise ModelError('未知冻结模型')
        roots={n['id'] for n in model['nodes']}-{e['receiver'] for e in model['edges']}
        scenes=[dict(id=r['sample_id'],basis='registered holdout baseline',
                     node_values={n:predictors(r,report['config_snapshot']).get(n) for n in roots})
                for r in rows if r['fit_group']==job['fit_group'] and r['split']=='holdout']
        jobs.append(dict(id=digest([job['fit_group'],job['model']])[:16],fit_group=job['fit_group'],model_name=job['model'],
                         model=model,extension=extension if setting['model']==ADDITIVE_MODEL else None,
                         scenarios=scenes,training_ranges={l['node']:l.get('training_predictor_ranges',{}) for l in job['local_fits']},
                         mapping=_mapping(mapping,model),data_kind=report['config_snapshot'].get('data_kind','unspecified'),
                         basis='frozen fitting workflow; no refit',source_fit_sha256=digest(report),source_samples_sha256=digest(rows)))
    return jobs


def figure_labels(job):
    """Display aliases only; canonical IDs remain in reports and CSV exports."""
    from .graph_analysis_io import readable_label
    model=job['model_snapshot']['model']
    return {n['id']:readable_label(n.get('label',n['id'])) for n in model['nodes']}


def loss_bars(labels,values,title,subtitle,colors=None):
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(9,max(4.4,len(labels)*.48+1.7)))
    fig.patch.set_facecolor('#ffffff');ax.set_facecolor('#ffffff')
    positions=list(range(len(labels)))
    ax.barh(positions,values,height=.58,color=colors or '#456f58',zorder=3)
    ax.set_yticks(positions,labels,fontsize=9)
    ax.invert_yaxis();ax.set_xlim(0,max(values,default=0)*1.19 or 1)
    for y,value in zip(positions,values):
        ax.text(value+(ax.get_xlim()[1]*.012),y,f'{value:.4f}',va='center',fontsize=10,color='#334e3d')
    ax.set_axisbelow(True);ax.xaxis.grid(True,color='#e4e9df',linewidth=.7)
    ax.tick_params(axis='both',length=0,pad=10,labelcolor='#60705b')
    for side in ('top','right','left'):ax.spines[side].set_visible(False)
    ax.spines['bottom'].set_color('#d9e0d3')
    ax.set_xlabel('平均加权效能损失（指标下降量）',fontsize=10,labelpad=14,color='#60705b')
    fig.suptitle(title,x=.04,y=.975,ha='left',va='top',fontsize=14,fontweight='bold',color='#294b37')
    fig.text(.04,.885,subtitle,ha='left',va='top',fontsize=8.5,color='#76836c')
    fig.subplots_adjust(left=.33,right=.95,top=.77,bottom=.18)
    if not labels:ax.text(.5,.5,'无共同有效基准，不能排名',transform=ax.transAxes,ha='center')
    return fig


def figures(report):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False})
    outputs={}
    for index,job in enumerate(report['jobs']):
        prefix=f'job-{index+1}'
        labels=figure_labels(job)
        fraction=report['config_snapshot']['primary_fraction']
        def save(fig,name):
            stream=io.BytesIO();fig.savefig(stream,format='png',dpi=150,bbox_inches='tight')
            outputs[prefix+'_'+name+'.png']=stream.getvalue();plt.close(fig)
        rows=[r for r in job['edges']['rankings'] if r['fraction']==report['config_snapshot']['primary_fraction']][:20]
        def edge_label(a,b):
            left=labels[a].split(' · ',1);right=labels[b].split(' · ',1)
            return left[0]+' → '+right[0]+('\n'+left[1]+' → '+right[1] if len(left)==len(right)==2 else '')
        fig=loss_bars([edge_label(r['feeder'],r['receiver']) for r in rows],
                      [r['mean_loss'] for r in rows],'瓶颈边 · 退化影响排名',
                      f'供给保留 {fraction:.0%} · 共同有效基准 {len(job["edges"]["common_baselines"])} 个 · 同值按并列解释')
        save(fig,'边损失排名')
        if 'nodes_analysis' in job:
            nodes=[r for r in job['nodes_analysis']['rankings'] if r['fraction']==report['config_snapshot']['primary_fraction']][:20]
            roles={n['id']:n.get('role') for n in job['model_snapshot']['model']['nodes']}
            palette={'insight':'#bdccb0','coordination':'#86a181','manifestation':'#3f6a50'}
            fig=loss_bars([labels[r['id']] for r in nodes],[r['mean_loss'] for r in nodes],
                          '关键节点 · 退化影响排名',
                          f'节点输出保留 {fraction:.0%} · 共同有效基准 {len(job["nodes_analysis"]["common_baselines"])} 个 · 末端目标也参与排名',
                          [palette.get(roles[r['id']],'#456f58') for r in nodes])
            from matplotlib.patches import Patch
            fig.legend(handles=[Patch(color=palette[k],label=v) for k,v in [('insight','侦察能力'),('coordination','决策能力'),('manifestation','打击能力')] if k in set(roles.values())],
                       loc='lower left',bbox_to_anchor=(.035,.005),ncol=3,frameon=False,fontsize=9)
            save(fig,'节点损失排名')
        fig,ax=plt.subplots(figsize=(9,4.8))
        groups={}
        for edge in rows[:8]:
            own=sorted([r for r in job['edges']['rankings'] if (r['feeder'],r['receiver'])==(edge['feeder'],edge['receiver'])],key=lambda r:r['fraction'])
            points=tuple((r['fraction'],r['mean_loss']) for r in own)
            groups.setdefault(points,[]).append(edge_label(edge['feeder'],edge['receiver']).split('\n')[0])
        palette=['#3f6a50','#9a794d','#648598','#a39b78']
        for i,(points,members) in enumerate(groups.items()):
            ax.plot([p[0] for p in points],[p[1] for p in points],'-o',color=palette[i%len(palette)],linewidth=1.8,markersize=4,label='、'.join(members))
        ax.set(xlabel='供给保留比例',ylabel='平均加权效能损失')
        fig.suptitle('供给保留比例与效能损失',x=.04,y=.975,ha='left',va='top',fontsize=14,color='#294b37',fontweight='bold')
        ax.grid(True,color='#e4e9df',linewidth=.7);ax.set_axisbelow(True)
        for side in ('top','right'):ax.spines[side].set_visible(False)
        for side in ('left','bottom'):ax.spines[side].set_color('#d9e0d3')
        ax.tick_params(length=0,labelsize=9,labelcolor='#60705b')
        if rows:ax.legend(fontsize=7.5,frameon=False,loc='upper left',bbox_to_anchor=(0,-.20))
        fig.subplots_adjust(left=.12,right=.96,top=.77,bottom=.30)
        fig.text(.04,.885,'响应完全相同的边合并绘制，图例列出对应成员边',fontsize=8.5,color='#76836c',va='top')
        save(fig,'受损响应曲线')
        fig,ax=plt.subplots(figsize=(8,5))
        curves=job['combinations']['curves']
        for method in curves['orders']:
            if method.startswith('random_') and method!='random_1':continue
            own=sorted([r for r in curves['summaries'] if r['id'].rsplit('@',1)[0]==method],key=lambda r:int(r['id'].rsplit('@',1)[1]))
            ax.plot([int(r['id'].rsplit('@',1)[1]) for r in own],[r['mean_loss'] for r in own],'-o',label=method)
        ax.set(title='固定单边排序与逐步重算等策略的累计受损比较',xlabel='受损边数',ylabel='共同基准平均损失')
        if curves['summaries']:ax.legend(fontsize=8)
        save(fig,'累计受损曲线')
        fig,ax=plt.subplots(figsize=(10,3))
        ranked=job['paths']['local_rankings']
        longest=max((r['budget'] for r in ranked),default=None)
        illustrated=next((r for r in ranked if r['budget']==longest),None)
        path_id=illustrated['id'] if illustrated else (job['paths']['paths'][0]['id'] if job['paths']['paths'] else None)
        path=next((p for p in job['paths']['paths'] if p['id']==path_id),None)
        ax.axis('off')
        if path:
            count=len(path['nodes'])
            for i,n in enumerate(path['nodes']):
                x=(i+.5)/count
                ax.text(x,.55,labels[n].replace(' · ','\n'),ha='center',va='center',transform=ax.transAxes,bbox=dict(boxstyle='round,pad=.7',fc='#edf3e8',ec='#bdcbb3'))
                if i<count-1:ax.annotate('',xy=((i+1.25)/count,.55),xytext=((i+.75)/count,.55),xycoords='axes fraction',arrowprops=dict(arrowstyle='->'))
            evidence=next((r for r in ranked if r['id']==path_id),None)
            ax.text(.5,.18,'局部敏感性证据（r=1，唯一分支）' if evidence else '仅结构路径，局部导数不可判定',ha='center',transform=ax.transAxes)
        else:ax.text(.5,.5,'指定范围内没有非平凡路径',ha='center',transform=ax.transAxes)
        ax.set_title('能力依赖路径证据示例，联合受损响应不表示独占贡献')
        save(fig,'路径证据示意')
    return outputs


def outputs(report,audit):
    result={'分析报告.json':dumps(report),'独立核验.json':dumps(audit),'分析配置.json':dumps(report['config_snapshot'])}
    lines=['# 能力依赖网瓶颈边与脆弱路径分析','',f"状态：{report['status']}；路径枚举：{report['path_status']}。",'',
           '固定参数下的供给质量受损情景；保留依赖边，不重新拟合，不裁剪越界结果。',
           '主指标为显式评价目标的加权SE/100；不同模型分别报告。路径联合受损不代表该路径独占贡献。','']
    for i,job in enumerate(report['jobs']):
        prefix=f'job-{i+1}/'
        if 'equipment_analysis' in job:
            equipment=job['equipment_analysis'];side=job['model_snapshot']['mapping']['sidecar']
            result[prefix+'整装备分析.json']=dumps(equipment)
            result[prefix+'物理身份.json']=dumps(side['physical_identity'])
            result[prefix+'旧新节点映射.json']=dumps(side['legacy_node_mapping'])
            for field,name in [('equipment','装备能力展开'),('records','整装备逐基准响应'),('rankings','整装备联合退化排名'),('structure','整装备结构移除')]:
                result[prefix+name+'.csv']=csv_text(equipment[field])
        if 'route_criticality' in job:
            route=job['route_criticality']
            result[prefix+'文献路线贡献与移除核验.json']=dumps(route)
            for field,name in [('node_rankings','路线贡献节点排名'),('edge_rankings','路线贡献边排名'),('node_deletion_rankings','节点移除可达损失'),('edge_deletion_rankings','边移除可达损失'),('routes','完整依赖路线'),('cut_sets','单边双边割集')]:
                result[prefix+name+'.csv']=csv_text(route[field])
            result[prefix+'累计移除验证.csv']=csv_text([dict(kind=c['kind'],method=c['method'],**p) for c in route['curves'] for p in c['points']])
            lines+=['','## 路线贡献与任务绑定','',
                    'R为目标权重加权的有效依赖路线参与数；移除验证评价结构可达性，不等于FDNA效能、任务成功率或文献闭环链复现。',
                    '概率须单独登记；未提供概率时仅作全部边存在的确定性拓扑分析。多上游中的一条路线存在不意味着任务可执行。',
                    f"路线分析状态：{route['status']}；范围：{route.get('route_scope','legacy')}。任务绑定时每条路线全程保留同一任务和已选链，不能在共享节点切换任务。"]
            result[prefix+'任务路线绑定.json']=dumps(route.get('contexts',[]))
            if job['model_snapshot'].get('task_conditioning'):
                lines+=['FDNA按任务独立输入计算，共享能力退化作用于所有任务。共享节点汇总SE仅为展示均值，不参与跨任务反馈。']
                result[prefix+'分任务状态.json']=dumps([dict(sample=s['sample'],changes=s['changes'],task_values=s.get('task_values',{})) for s in job['states']])
        if 'structure' in job:
            from .graph_analysis_io import outputs as structure_outputs
            from .graph_analysis_verify import verify as verify_structure
            result.update({prefix+'结构分析/'+k:v for k,v in structure_outputs(job['structure'],verify_structure(job['structure']),job['structure_comparison']).items()})
        tables={'逐条边响应':job['edges']['records'],'边排名':job['edges']['rankings'],
                '覆盖内边排名':job['edges']['covered_rankings'],'排名稳定性':job['edges']['stability'],
                '分支解释':job['edges']['branch_records'],'限制分支频率':job['edges']['binding_frequencies'],
                '结构路径':job['paths']['paths'],'局部路径诊断':job['paths']['local_records'],
                '局部路径排名':job['paths']['local_rankings'],'组合非加性':job['combinations']['interactions'],
                '组合响应':job['combinations']['records'],'组合排名':job['combinations']['pair_rankings'],
                '累计受损':job['combinations']['curves']['records'],'结构对照':job['combinations']['structures']}
        tables['路径联合受损']=[dict(budget=g['budget'],**r) for g in job['paths']['joint_by_budget'] for r in g['records']]
        tables['路径联合排名']=[dict(budget=g['budget'],**r) for g in job['paths']['joint_by_budget'] for r in g['rankings']]
        if 'nodes_analysis' in job:
            nodes=job['nodes_analysis']
            tables.update({'节点逐基准响应':nodes['records'],'整体关键节点排名':nodes['rankings'],
                           '覆盖内节点排名':nodes['covered_rankings'],'节点边共同基准节点排名':nodes['node_edge_common_rankings'],
                           '节点边共同基准边排名':nodes['node_edge_common_edge_rankings']})
            lines += ['## 整体关键节点排名','',
                      '将节点输出钳制为其完整基准输出乘以保留比例，暂停该节点入边递推并重算下游。不是物理成员失效或阈值级联。',
                      f"节点共同有效基准{len(nodes['common_baselines'])}个；与边分析共同基准{len(nodes['node_edge_common_baselines'])}个。",'',
                      '| 排名 | 能力节点 | 平均整网损失 | 最差整网损失 |','| --- | --- | ---: | ---: |']
            for r in nodes['rankings']:
                if r['fraction']==report['config_snapshot']['primary_fraction']:
                    lines.append(f"| {r['rank']} | {r['id']} | {r['mean_loss']:.8g} | {r['worst_loss']:.8g} |")
        for name,rows in tables.items():result[prefix+name+'.csv']=csv_text(rows)
        result[prefix+'模型与来源.json']=dumps(job['model_snapshot'])
        lines += [f"## 模型 {job['id']}",'',
                  f"可用基准{job['edges']['available_baselines']}个；边分析共同有效基准{len(job['edges']['common_baselines'])}个；训练覆盖内共同基准{len(job['edges']['covered_baselines'])}个。",'',
                  '| 排名 | 依赖边 | 平均损失 | 最差损失 |','| --- | --- | ---: | ---: |']
        for r in [r for r in job['edges']['rankings'] if r['fraction']==report['config_snapshot']['primary_fraction']][:20]:
            lines.append(f"| {r['rank']} | {r['feeder']} → {r['receiver']} | {r['mean_loss']:.8g} | {r['worst_loss']:.8g} |")
        if job['edges']['status']!='rankable':lines += ['','没有共同有效基准，未生成正式边排名。']
        lines += ['', '路径增益是局部导数；近并列和分支切换不能用单一增益外推。路径边集合损失按相同边数分别比较。',
                  '原始响应、缺失、越界、外推及排除记录保存在JSON中。未登记训练范围表示覆盖未核验。','']
    lines += ['## 数值核验','',f"独立标量重算{audit['scalar_state_checks']}个状态；最大误差{audit['max_scalar_error']:.6g}。",
              f"局部差分核验{audit['local_difference_checks']}项；完整路径增益和差分核验{audit['path_sum_difference_checks']}项。",'',*report['limits'],'']
    result['结果说明.md']='\n'.join(lines)
    result.update(figures(report))
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description='冻结FDNA模型的瓶颈边与脆弱路径情景分析')
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--input',type=Path,help='显式模型及场景JSON')
    source.add_argument('--report',type=Path,help='既有network_workflow冻结拟合报告')
    parser.add_argument('--samples',type=Path)
    parser.add_argument('--layout',choices=['wide','long'],default='wide')
    parser.add_argument('--mapping',type=Path,help='拟合报告可选关联桥接侧车')
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        if args.output_dir.exists() and any(args.output_dir.iterdir()):
            raise ModelError('输出目录须不存在或为空')
        if args.input and (args.samples or args.mapping):raise ModelError('直接输入的映射须写在input内，不接受samples或mapping参数')
        if args.report and not args.samples:raise ModelError('拟合报告必须同时提供绑定SE样本')
        read=lambda p:json.loads(p.read_text(encoding='utf-8-sig'))
        hashes={str(p):digest(read(p)) for p in (args.input,args.report,args.config,args.mapping) if p is not None}
        if args.input:
            jobs=direct_jobs(read(args.input))
        else:
            report=read(args.report);rows=read_samples(args.samples,report['network_snapshot'],args.layout)
            jobs=fitted_jobs(report,rows,read(args.mapping) if args.mapping else None)
            hashes[str(args.samples)]=digest(rows)
        result=analyze(jobs,read(args.config),dict(input_hashes=hashes,**source_provenance()))
        audit=verify(result)
        write_bundle(args.output_dir,outputs(result,audit))
        print(dumps(dict(status=result['status'],path_status=result['path_status'],audit=audit,output_dir=str(args.output_dir))))
        return 0 if result['status']=='complete' else 2
    except (ValueError,OSError,KeyError,TypeError) as exc:
        print(dumps(dict(status='invalid',error=str(exc))));return 2


if __name__=='__main__':raise SystemExit(main())

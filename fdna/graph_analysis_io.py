"""Standalone topology analysis and reports, independent of FDNA operability."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess

from .graph_analysis import analyze, compare, from_model, METRICS
from .graph_analysis_verify import verify
from .structure import digest
from .workflow_common import dumps, csv_text, write_bundle


def provenance():
    return {name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
            for name in ('graph_analysis.py','graph_analysis_verify.py','graph_analysis_io.py')}


def git_commit():
    return subprocess.run(['git','rev-parse','HEAD'],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,check=False).stdout.strip()


def readable_label(label):
    names={'AirObserve':'空中侦察','SurfaceObserve':'地表侦察','Dispatch':'决策调度',
           'AirAct':'空中打击','SurfaceAct':'地表打击','AirInsightCapability':'空中侦察',
           'RapidResponseCoordinationCapability':'快速响应决策','ShortRangeManifestationCapability':'近程打击'}
    return ' · '.join(names.get(part,part) for part in label.split(' · '))


def outputs(report, audit, comparison=None, *, title='能力网'):
    result={'结构分析.json':dumps(report),'结构独立核验.json':dumps(audit),
            '结构指标.csv':csv_text(report['nodes']),'结构口径.json':dumps(report['policy']),
            '结构排名.csv':csv_text([dict(metric=m,label=METRICS[m],**r) for m in METRICS for r in report['rankings'][m]])}
    lines=['# 有向无权'+title+'结构分析','',f"节点{report['graph_summary']['nodes']}个，边{report['graph_summary']['edges']}条。",
           '边方向u→v表示v依赖u；每边距离为1。alpha、beta、δ及任务权重均不作为结构边权。',
           '介数不计端点，使用有序节点对；接近性使用整图可达比例修正，分别报告上游与下游。',
           '度除以N−1；有向介数除以(N−1)(N−2)；调和中心性除以N−1，不可达贡献0；不足分母时记0。',
           '分别降序竞争排名，容差内并列；节点ID只决定并列展示顺序，不合成总分。','']
    for m in METRICS:
        lines.extend([f'## {METRICS[m]}','','| 排名 | 节点 | 值 | 并列数 |','| --- | --- | ---: | ---: |'])
        lines.extend(f"| {r['rank']} | {r['id'].replace('|','/')} | {r['value']:.8g} | {r['tie_size']} |" for r in report['rankings'][m])
        lines.append('')
    if comparison:
        result['结构功能对照.json']=dumps(comparison)
        result['结构功能对照.csv']=csv_text([dict(population=g['population'],fraction=g['fraction'],baselines=g['baselines'],**r)
                                            for g in comparison['comparisons'] for r in g['rows']])
        lines+=['## FDNA对照','',f"模型：{comparison['fdna_job']}；目标及归一化权重：{comparison['weights']}。",
                '对照CSV按模型、保留比例及共同基准范围分列；没有有效基准的功能值为空，不填0。',
                '结构位置与指定情景下功能损失是不同属性，差异不表示谁更正确。','']
    else:lines+=['FDNA对照未提供；结构结果不依赖FDNA参数或基准。','']
    lines+=['## 数值核验','',(f"独立核验：{audit['status']}；最大误差{audit['max_error']:.6g}。" if audit['status']=='passed' else '本轮未执行独立结构复算，未统计最大误差。'),
            '本结果不证明真实因果、实际加固收益，也不包含工期关键路径或级联失效。','']
    result['结构分析说明.md']='\n'.join(lines)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False})
    fig,axes=plt.subplots(2,2,figsize=(12,9))
    labels={n['id']:readable_label(n['label']) for n in report['nodes']}
    titles={'out_degree_normalized':'归一化出度','betweenness_normalized':'归一化节点介数',
            'closeness_out':'下游接近中心性','closeness_in':'上游接近中心性'}
    palette=['#456f58','#648598','#8a9c70','#9a8059']
    for ax,m,color in zip(axes.flat,('out_degree_normalized','betweenness_normalized','closeness_out','closeness_in'),palette):
        rows=report['rankings'][m][:12]
        positions=list(range(len(rows)));maximum=max((r['value'] for r in rows),default=0)
        ax.barh(positions,[r['value'] for r in rows],color=color,height=.55,zorder=3)
        ax.set_yticks(positions,[labels[r['id']] for r in rows],fontsize=8.5);ax.invert_yaxis()
        ax.set_xlim(0,maximum*1.24 or 1)
        for y,row in zip(positions,rows):ax.text(row['value']+ax.get_xlim()[1]*.02,y,f'{row["value"]:.3f}',va='center',fontsize=9,color='#40533c')
        ax.set_title(titles[m],loc='left',fontsize=12,color='#294b37',fontweight='bold',pad=16)
        ax.set_xlabel('指标值',fontsize=9,color='#76836c',labelpad=10)
        ax.xaxis.grid(True,color='#e4e9df',linewidth=.7);ax.set_axisbelow(True)
        ax.tick_params(length=0,labelcolor='#60705b',pad=7)
        for side in ('top','right','left'):ax.spines[side].set_visible(False)
        ax.spines['bottom'].set_color('#d9e0d3')
    fig.suptitle(title+' · 结构指标对照',x=.025,y=.985,ha='left',va='top',fontsize=16,fontweight='bold',color='#294b37')
    fig.text(.025,.935,'有向无权图 · 每边距离为1 · 接近中心性采用可达比例修正 · 四项指标分别排名',fontsize=10,color='#76836c',va='top')
    fig.subplots_adjust(left=.20,right=.96,top=.85,bottom=.08,wspace=1.05,hspace=.52)
    stream=io.BytesIO();fig.savefig(stream,format='png',dpi=150,bbox_inches='tight');plt.close(fig)
    result['结构排名.png']=stream.getvalue()
    return result


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--input',type=Path,help='capability-topology-1.0纯拓扑')
    group.add_argument('--model-input',type=Path,help='现有FDNA直接输入包，显式提取拓扑')
    group.add_argument('--fdna-report',type=Path,help='已完成FDNA分析报告，逐模型对照')
    p.add_argument('--compare-report',type=Path,help='与纯拓扑/模型输入绑定的完整FDNA报告')
    p.add_argument('--tie-tolerance',type=float,default=1e-10)
    p.add_argument('--output-dir',type=Path,required=True)
    args=p.parse_args(argv)
    read=lambda f:json.loads(f.read_text(encoding='utf-8-sig'))
    try:
        if args.fdna_report and args.compare_report:raise ValueError('不要重复指定FDNA报告')
        fdna=read(args.fdna_report or args.compare_report) if args.fdna_report or args.compare_report else None
        if fdna:
            from .edge_analysis_verify import verify as verify_fdna
            verify_fdna(fdna)
        raw=read(args.input or args.model_input) if not args.fdna_report else None
        base=raw if args.input else from_model(raw['model'],raw.get('mapping')) if args.model_input else None
        jobs=fdna['jobs'] if fdna else [None];files={};summaries=[];cache={}
        for i,job in enumerate(jobs):
            graph=base if base is not None else from_model(job['model_snapshot']['model'],job['model_snapshot'].get('mapping'))
            result=analyze(graph,args.tie_tolerance,cache=cache);audit=verify(result)
            comparison=compare(result,job,fdna['config_snapshot']) if job else None
            files.update({f'job-{i+1}/'+k:v for k,v in outputs(result,audit,comparison).items()})
            summaries.append(dict(id=job['id'] if job else graph['id'],topology_sha256=result['topology_sha256'],audit=audit))
        files['结构运行记录.json']=dumps(dict(status='complete',jobs=summaries,git_commit=git_commit(),structure_computations=len(cache),source_file_sha256=provenance(),
                                            input_files={str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in (args.input,args.model_input,args.fdna_report,args.compare_report) if f}))
        write_bundle(args.output_dir,files);print(dumps(dict(status='complete',jobs=summaries,output_dir=str(args.output_dir))))
        return 0
    except (ValueError,KeyError,TypeError,OSError) as exc:
        print(dumps(dict(status='invalid',error=str(exc))));return 2


if __name__=='__main__':raise SystemExit(main())

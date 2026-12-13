"""Prepare derived review tables and Chinese views; no new fitting or SE evaluation."""
import argparse
import hashlib
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from fdna.formation_source import parse,file_hash,require
from fdna.workflow_common import dumps,csv_text


def prepare_views(directory,structure):
    """Reproducible derived inputs, never a manual conversion prerequisite."""
    data=parse((directory/'curves.json').read_bytes());series=data['series']
    bindings=parse((directory/'input_bindings.json').read_bytes())
    protocol=parse((directory/'protocol.json').read_bytes())
    source=structure/'sidecar.json';side=parse(source.read_bytes())
    for b in bindings:
        model=Path(b['model_file'])
        require(file_hash(model)==b['model_sha256'],'fitted model changed before rendering')
        require(file_hash(model.parents[2]/'publication_manifest.json')==protocol['fit_publication_sha256'],'fit publication changed')
        require(file_hash(source)==parse((model.parents[1]/'input_binding.json').read_bytes())['sidecar_sha256'],'derived identity source differs')
    def write(name,value):
        path=directory/name
        if path.exists():require(parse(path.read_bytes())==value,'existing derived view differs: '+name)
        else:path.write_text(dumps(value),encoding='utf-8')
    context={k:side[k] for k in ['format_version','source_projection_content_sha256','review_content_sha256','node_semantics',
                                'relay_policy','outputs','dependency_reviews','shared_partners','review_gate']}
    context.update(source_sidecar_path=str(source),source_sidecar_sha256=file_hash(source))
    write('identity_and_path_context.json',context)
    rankings=[]
    for mode,group in sorted({(s['model'],s['group']) for s in series}):
        eligible=sorted((s for s in series if s['model']==mode and s['group']==group and s['summary']['rank_eligible']),
                        key=lambda s:(-s['summary']['supported_gain'],s['task_id'],s['source']))
        rank=0;previous=None;rows=[]
        for s in eligible:
            gain=s['summary']['supported_gain']
            if previous is None or previous-gain>1e-6:rank+=1;previous=gain
            rows.append(dict(rank=rank,task_id=s['task_id'],source=s['source'],source_alias=s['source_alias'],source_role=s['source_role'],
                physical_id=s['source_physical_id'],target=s['target'],target_alias=s['target_alias'],supported_gain=gain,
                supported_x_range=s['summary']['supported_x_range']))
        rankings.append(dict(model=mode,group=group,ranking_type='descriptive output-SE sensitivity, not weighted mission or physical-equipment importance',tie_tolerance=1e-6,rows=rows))
    write('sensitivity_rankings.json',rankings)
    tasks=[]
    for task in sorted({s['task_id'] for s in series}):
        own={s['source_role']:s for s in series if s['model']=='free_delta' and s['group']=='normal' and s['task_id']==task}
        r,d=own['insight'],own['coordination']
        tasks.append(dict(task_id=task,R=r['source_alias'],D=d['source_alias'],A=r['target_alias'],
            R_to_A_supported_gain=r['summary']['supported_gain'],R_support=r['summary']['supported_x_range'],
            D_to_A_supported_gain=d['summary']['supported_gain'],D_support=d['summary']['supported_x_range'],
            D_gain_at_least_R=(d['summary']['supported_gain']+1e-8>=r['summary']['supported_gain']
                if d['summary']['supported_gain'] is not None and r['summary']['supported_gain'] is not None else None)))
    write('task_results.json',tasks)
    path=directory/'task_results.csv';text=csv_text(tasks)
    if path.exists():require(path.read_bytes().decode('utf-8').replace('\r','')==text.replace('\r',''),'existing derived table differs')
    else:path.write_bytes(text.encode('utf-8'))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--directory',type=Path,required=True)
    p.add_argument('--structure',type=Path,required=True)
    p.add_argument('--example-task',help='Native task identity; defaults to the first sorted task in bound outputs')
    args=p.parse_args();directory=args.directory
    prepare_views(directory,args.structure)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    import numpy as np
    font_path=next((Path(p) for p in ['C:/Windows/Fonts/msyh.ttc','C:/Windows/Fonts/simhei.ttf'] if Path(p).is_file()),None)
    require(font_path is not None,'Chinese export requires an installed CJK font')
    font=FontProperties(fname=str(font_path))
    curve_file=directory/'curves.json';data=parse(curve_file.read_bytes());grid=data['grid_x'];series=data['series']
    lower=min(-2.,min(v for s in series for v in s['grid_y'])-2.)
    upper=max(105.,max(v for s in series for v in s['grid_y'])+2.)
    ctx=parse((directory/'identity_and_path_context.json').read_bytes());nodes={n['id']:n for n in ctx['outputs']}
    task=args.example_task or sorted({n['task_id'] for n in nodes.values()})[0]
    own_nodes={n['role']:n for n in nodes.values() if n['task_id']==task}
    require(set(own_nodes)=={'insight','coordination','manifestation'},'example task requires one R/D/A output')
    example_file='example_'+hashlib.sha256(task.encode('utf-8')).hexdigest()[:12]
    r_alias=own_nodes['insight']['artifact_id'];d_alias=own_nodes['coordination']['artifact_id'];a_alias=own_nodes['manifestation']['artifact_id']
    figures=[]
    def text_axis(ax):
        ax.set_xlabel('被改变的能力产出SE（0～100分）',fontproperties=font)
        ax.set_ylabel('模型计算的下游SE（不裁剪）',fontproperties=font)
        ax.set_xlim(0,100);ax.set_ylim(lower,upper);ax.axhline(0,color='#555555',linewidth=.6);ax.grid(alpha=.2)
    def line(ax,x,y,mask,color,label):
        ax.plot(x,y,color=color,linestyle='--',linewidth=1,alpha=.65)
        ax.plot(x,np.where(mask,y,np.nan),color=color,linewidth=2,label=label)
    def save(fig,name):
        for suffix in ('png','pdf'):
            target=directory/(name+'.'+suffix);require(not target.exists(),'example figure already exists')
            fig.savefig(target,dpi=200);figures.append(target.name)
        plt.close(fig)
    fig,axes=plt.subplots(1,3,figsize=(16,5),constrained_layout=True,sharey=True)
    for ax,(group,title) in zip(axes,[('normal','正常环境'),('environment_mild','较差环境'),('environment_hard','更差环境')]):
        own={s['source_role']:s for s in series if s['model']=='free_delta' and s['group']==group and s['task_id']==task}
        for role,color,label in [('insight','#1565c0',r_alias+'产出变化→'+a_alias),('coordination','#e07a16',d_alias+'产出变化→'+a_alias)]:
            s=own[role];line(ax,grid,s['grid_y'],s['inside_affected_training_support'],color,label)
        ax.plot(grid,grid,color='#888888',linestyle=':',linewidth=1,label='直接指定'+a_alias+'的对照')
        text_axis(ax);ax.set_title(title,fontproperties=font);ax.legend(prop=font,fontsize=9,loc='upper left')
    fig.suptitle(task+'：不同能力产出变化对最终执行产出的影响（δ模型）\n实线：相关方程输入处于训练范围；虚线：外推；点线：直接指定目标的对照',fontproperties=font,fontsize=13)
    save(fig,example_file+'_终端响应_三环境')
    s=next(s for s in series if s['model']=='free_delta' and s['group']=='normal' and s['task_id']==task and s['source_role']=='insight')
    d=next(n for n in s['intermediate_outputs'] if nodes[n]['role']=='coordination')
    direct_mask=[not any(issue['receiver']==d for issue in issues) for issues in s['support_issues']]
    fig,ax=plt.subplots(figsize=(9,6),constrained_layout=True)
    line(ax,grid,s['intermediate_outputs'][d],direct_mask,'#1565c0',d_alias+'产出（直接依赖'+r_alias+'）')
    line(ax,grid,s['grid_y'],s['inside_affected_training_support'],'#2e7d32',a_alias+'产出（经'+d_alias+'间接依赖'+r_alias+'）')
    text_axis(ax);ax.set_xlabel(r_alias+'在'+task+'中的产出SE（0～100分）',fontproperties=font)
    ax.set_title(task+'：侦察产出变化的直接与间接传播\n正常环境δ模型；其他根输入为100，内生状态按模型重算',fontproperties=font)
    ax.legend(prop=font,loc='upper left');save(fig,example_file+'_直接与间接传播')
    tasks=parse((directory/'task_results.json').read_bytes());x=np.arange(len(tasks));width=.38
    fig,ax=plt.subplots(figsize=(13,5),constrained_layout=True)
    ax.bar(x-width/2,[np.nan if t['R_to_A_supported_gain'] is None else t['R_to_A_supported_gain'] for t in tasks],width,color='#1565c0',label='R产出→最终A的区间增益')
    ax.bar(x+width/2,[np.nan if t['D_to_A_supported_gain'] is None else t['D_to_A_supported_gain'] for t in tasks],width,color='#e07a16',label='D产出→最终A的区间增益')
    ax.set_xticks(x,[t['task_id'] for t in tasks]);ax.set_ylim(0,1.05);ax.grid(axis='y',alpha=.2)
    ax.set_ylabel('最终A变化量／干预源变化量',fontproperties=font)
    ax.set_title('正常环境δ模型：各任务的输入覆盖区间响应增益\n描述模型敏感性，不代表整机重要度或任务业务优先级',fontproperties=font)
    ax.legend(prop=font,loc='lower left');save(fig,'任务内敏感性对比')
    manifest=dict(example_task=task,renderer_sha256=file_hash(Path(__file__)),curve_source_sha256=file_hash(curve_file),
        cjk_font_sha256=file_hash(font_path),files={name:file_hash(directory/name) for name in figures},
        note='Derived plot views only; no fitting or numerical sample changes.')
    (directory/'example_figure_manifest.json').write_text(dumps(manifest),encoding='utf-8')
    print('Rendered '+str(len(figures))+' example PNG/PDF files.');return 0


if __name__=='__main__':raise SystemExit(main())

"""Paper-style node-SE sweeps of the already fitted task-output network.

No refitting, sample edits, saturation or physical-partner failure assumptions.
Uses existing scalar FDNA recurrences and cross-checks full core evaluations.
"""
import argparse
from collections import defaultdict
from copy import deepcopy
import math
from pathlib import Path

from .formation_source import parse,file_hash,require,within
from .model import validate_model,topology
from .engine import evaluate
from .additive import evaluate_additive
from .workflow_common import predict_receiver,dumps,csv_text,write_bundle


class Recurrence:
    def __init__(self,model,extension=None):
        validate_model(model)
        self.model,self.extension=model,extension
        self.order=topology(model)
        self.incoming=defaultdict(list);self.adjacency=defaultdict(list)
        for e in model['edges']:
            require(e['alpha'] is not None and e['beta'] is not None,'missing fitted parameters')
            self.incoming[e['receiver']].append(e)
            self.adjacency[e['feeder']].append(e['receiver'])
        self.roots=sorted(set(self.order)-set(self.incoming))
        self.locals={n:dict(parameters=[dict(feeder=e['feeder'],alpha=e['alpha'],beta=e['beta']) for e in edges],
                           delta=extension['delta_values'][n] if extension else 0.) for n,edges in self.incoming.items()}

    def compute(self,roots,forced=None):
        forced=forced or {}
        require(set(roots)==set(self.roots) and set(forced)<=set(self.order),'unknown or missing intervention/root identity')
        require(all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=100 for v in list(roots.values())+list(forced.values())),
                'external SE inputs must be in [0,100]')
        values={}
        for n in self.order:
            values[n]=(forced[n] if n in forced else roots[n] if n in roots else predict_receiver(self.locals[n],values))
            require(math.isfinite(values[n]),'nonfinite recursive prediction')
        return values

    def descendants(self,node):
        require(node in self.order,'unknown source node')
        seen=set();pending=[node]
        for current in pending:
            for child in self.adjacency[current]:
                if child not in seen:seen.add(child);pending.append(child)
        return seen

    def core(self,roots,node,value):
        scene=dict(id='literature_root_reference_100',basis='All exogenous roots=100; endogenous states recomputed, not forced to 100.',node_values=roots)
        clamp=dict(basis='Explicit node-output clamp; suspend incoming equation and recompute descendants.',node_values={node:value})
        return evaluate_additive(self.model,scene,self.extension,intervention=clamp) if self.extension else evaluate(self.model,scene,intervention=clamp)


def support_check(engine,values,affected,ranges):
    """Marginal input coverage of affected equations only, never the suspended one."""
    outside=[]
    for receiver in sorted(affected):
        for edge in engine.incoming.get(receiver,[]):
            parent=edge['feeder'];lo,hi=ranges[receiver][parent]
            if not lo-1e-8<=values[parent]<=hi+1e-8:
                outside.append(dict(receiver=receiver,feeder=parent,value=values[parent],training_min=lo,training_max=hi))
    return outside


def sweep(engine,source,target,ranges,grid,*,crosscheck=True):
    require(source in engine.order and target in engine.order,'unknown sweep nodes')
    require(grid and list(grid)==sorted(set(grid)),'SE grid must be sorted and unique')
    roots={n:100. for n in engine.roots};baseline=engine.compute(roots)
    affected=engine.descendants(source)
    require(target==source or target in affected,'target is not affected by this source')
    values=[];supported=[];outside_values=[];problems=[];intermediate={n:[] for n in sorted(affected) if n!=target}
    max_difference=0.;checks=0
    for x in grid:
        changed=engine.compute(roots,{source:float(x)})
        require(all(changed[n]==baseline[n] for n in engine.order if n!=source and n not in affected),'non-descendant changed')
        issue=support_check(engine,changed,affected,ranges)
        values.append(changed[target]);supported.append(not issue);outside_values.append(not 0<=changed[target]<=100)
        problems.append(issue)
        for n in intermediate:intermediate[n].append(changed[n])
        if crosscheck and x in (0,50,100):
            core=engine.core(roots,source,float(x));require(core['status']=='complete','core evaluation blocked')
            max_difference=max(max_difference,max(abs(n['value']-changed[n['id']]) for n in core['nodes']))
            checks+=1
    require(max_difference<=1e-8,'cached/core sweep mismatch')
    require(all(b>=a-1e-8 for a,b in zip(values,values[1:])),'FDNA response unexpectedly decreases with improved supply')
    valid=[i for i,ok in enumerate(supported) if ok]
    slopes=[(values[i+1]-values[i])/(grid[i+1]-grid[i]) for i in range(len(grid)-1) if supported[i] and supported[i+1]]
    controls=source==target
    return dict(source=source,target=target,kind='direct_target_control' if controls else 'propagated_response',
        grid_y=values,inside_affected_training_support=supported,outside_se_range=outside_values,
        support_issues=problems,intermediate_outputs=intermediate,
        baseline_source=baseline[source],baseline_target=baseline[target],
        summary=dict(supported_points=len(valid),extrapolated_points=len(grid)-len(valid),
            supported_x_range=[grid[valid[0]],grid[valid[-1]]] if valid else None,
            supported_gain=(values[valid[-1]]-values[valid[0]])/(grid[valid[-1]]-grid[valid[0]]) if len(valid)>1 else None,
            maximum_supported_finite_difference_gain=max(slopes) if slopes else None,
            full_sweep_response=[values[0],values[-1]],negative_points=sum(v<0 for v in values),
            above_100_points=sum(v>100 for v in values),rank_eligible=not controls and len(valid)>1),
        checks=dict(core_crosschecks=checks,core_max_difference=max_difference,non_descendants_unchanged=True,monotone=True))


def qualitative(network,nodes):
    lookup={n['id']:n for n in nodes};direct=[];indirect=[]
    adjacency=defaultdict(list)
    for e in network['edges']:
        a,b=lookup[e['feeder']],lookup[e['receiver']]
        direct.append(dict(task_id=a['task_id'],feeder=a['id'],receiver=b['id'],feeder_alias=a['artifact_id'],receiver_alias=b['artifact_id']))
        adjacency[a['id']].append(b['id'])
    for a in adjacency:
        for b in adjacency[a]:
            for c in adjacency.get(b,[]):
                indirect.append(dict(task_id=lookup[a]['task_id'],path=[a,b,c],aliases=[lookup[n]['artifact_id'] for n in (a,b,c)]))
    return dict(direct=direct,indirect=indirect,cross_task_supply_edges=sum(lookup[e['feeder']]['task_id']!=lookup[e['receiver']]['task_id'] for e in network['edges']),
        interpretation='Task-output dependency graph, not physical communication or resource-sharing topology.')


def make_plots(output,grid,series,nodes,structure):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    lookup={n['id']:n for n in nodes}
    tasks=sorted({n['task_id'] for n in nodes})
    colors={'insight':'#1565c0','coordination':'#e07a16','manifestation':'#777777'}
    figures=[]
    lower=min(-2.,math.floor(min(v for s in series for v in s['grid_y'])/5)*5-2)
    upper=max(105.,math.ceil(max(v for s in series for v in s['grid_y'])/5)*5+2)
    for mode,group in sorted({(s['model'],s['group']) for s in series}):
        columns=min(3,len(tasks));rows=math.ceil(len(tasks)/columns)
        fig,axes=plt.subplots(rows,columns,figsize=(5*columns,3.4*rows),squeeze=False,
            sharex=True,sharey=True,constrained_layout=True)
        own=[s for s in series if s['model']==mode and s['group']==group]
        for ax,task in zip(axes.flat,tasks):
            for s in own:
                if s['task_id']!=task:continue
                role=lookup[s['source']]['role'];y=np.asarray(s['grid_y']);mask=np.asarray(s['inside_affected_training_support'])
                label=lookup[s['source']]['artifact_id']+' -> '+lookup[s['target']]['artifact_id']
                if s['kind']=='direct_target_control':
                    ax.plot(grid,y,color=colors[role],linestyle=':',linewidth=1,label=label+' (control)')
                else:
                    ax.plot(grid,y,color=colors[role],linestyle='--',linewidth=1,alpha=.65)
                    ax.plot(grid,np.where(mask,y,np.nan),color=colors[role],linewidth=1.8,label=label)
            ax.axhline(0,color='#444444',linewidth=.6);ax.grid(alpha=.18)
            ax.set_title(task);ax.set_xlim(0,100);ax.set_ylim(lower,upper)
            ax.legend(fontsize=7,loc='upper left')
        for ax in list(axes.flat)[len(tasks):]:ax.set_visible(False)
        fig.suptitle(mode+' | '+group+' | terminal task-output response',fontsize=15)
        fig.supxlabel('Intervened output SE (0-100 points)');fig.supylabel('Terminal A output SE (unclipped)')
        name='response_'+mode+'_'+group
        fig.savefig(output/(name+'.pdf'),dpi=180)
        figures.append(name+'.pdf')
        plt.close(fig)
    # Actual task-output graph, without merging repeated physical aliases.
    fig,ax=plt.subplots(figsize=(13,max(3,.8*len(tasks))),constrained_layout=True)
    ax.set_xlim(-.6,2.7);ax.set_ylim(-1,len(tasks));ax.axis('off')
    for i,task in enumerate(tasks):
        own=sorted((n for n in nodes if n['task_id']==task),key=lambda n:('insight','coordination','manifestation').index(n['role']))
        y=len(tasks)-1-i
        ax.text(-.55,y,task,va='center',fontsize=10,fontweight='bold')
        for j,n in enumerate(own):
            ax.text(j,y,n['artifact_id']+' @ '+task,ha='center',va='center',fontsize=9,
                bbox=dict(boxstyle='round,pad=.35',facecolor=colors[n['role']],alpha=.18,edgecolor=colors[n['role']]))
            if j<2:ax.annotate('',xy=(j+.77,y),xytext=(j+.23,y),arrowprops=dict(arrowstyle='->',color='#555555'))
    ax.set_title(f"{len(nodes)} task-output states / {len(structure['edges'])} supply edges\nShared physical identities do not merge outputs; relay paths remain conditions.",fontsize=13)
    name='task_output_dependency_graph.pdf'
    fig.savefig(output/name,dpi=180)
    figures.append(name)
    plt.close(fig)
    return figures


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--fit',type=Path,required=True);p.add_argument('--structure',type=Path,required=True)
    p.add_argument('--samples',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--production-fast',action='store_true',help='Consume only the published model files needed for the scan')
    args=p.parse_args();output=args.output.resolve()
    require(not output.exists(),'output must be new')
    for protected in (args.fit.resolve(),args.structure.resolve(),args.samples.resolve().parent):
        require(not output.is_relative_to(protected) and not protected.is_relative_to(output),'output overlaps input evidence')
    publication=parse((args.fit/'publication_manifest.json').read_bytes())['files']
    if not args.production_fast:
        for name,value in publication.items():require(file_hash(within(args.fit.resolve(),name))==value['sha256'],'fit publication changed: '+name)
    side=parse((args.structure/'sidecar.json').read_bytes());network=parse((args.structure/'network.json').read_bytes())
    nodes=side['outputs'];lookup={n['id']:n for n in nodes};rows=parse(args.samples.read_bytes())
    grid=list(range(101));series=[];bindings=[]
    expected_groups={r['fit_group'] for r in rows}
    for mode in ('base','free_delta'):
        binding=parse((args.fit/mode/'input_binding.json').read_bytes())
        require(file_hash(args.samples)==binding['samples_sha256'] and file_hash(args.structure/'sidecar.json')==binding['sidecar_sha256'], 'sample or identity binding changed')
        require(file_hash(args.structure/'network.json')==binding['network_sha256'],'topology binding changed')
        models=sorted((args.fit/mode/'fitted_models').glob('*.json'))
        require({path.stem for path in models}==expected_groups,'missing/unexpected fitted environment')
        for path in models:
            relative=path.relative_to(args.fit).as_posix()
            require(relative in publication and file_hash(path)==publication[relative]['sha256'],'unpublished fitted model')
            group=path.stem;model=parse(path.read_bytes())
            if mode=='free_delta':
                key=mode+'/extensions/'+path.name
                require(key in publication and file_hash(args.fit/key)==publication[key]['sha256'],'unpublished delta extension')
            extension=parse((args.fit/mode/'extensions'/path.name).read_bytes()) if mode=='free_delta' else None
            engine=Recurrence(model,extension)
            require(set(engine.order)==set(lookup),'fitted identity coverage changed')
            require({(e['feeder'],e['receiver']) for e in model['edges']}=={(e['feeder'],e['receiver']) for e in network['edges']},'fitted supply topology changed')
            ranges={}
            for receiver,edges in engine.incoming.items():
                ranges[receiver]={}
                for edge in edges:
                    values=[r['predictor_values'][edge['feeder']] for r in rows if r['fit_group']==group and r['split']=='train']
                    require(values,'no training predictors')
                    ranges[receiver][edge['feeder']]=[min(values),max(values)]
            for node in nodes:
                targets=[n['id'] for n in nodes if n['task_id']==node['task_id'] and n['role']=='manifestation']
                require(len(targets)==1,'task must have one terminal output')
                s=sweep(engine,node['id'],targets[0],ranges,grid,crosscheck=not args.production_fast)
                s.update(model=mode,group=group,task_id=node['task_id'],source_role=node['role'],source_alias=node['artifact_id'],
                         source_physical_id=node['physical_id'],target_alias=lookup[targets[0]]['artifact_id'])
                series.append(s)
            bindings.append(dict(model=mode,group=group,model_file=str(path),model_sha256=file_hash(path),training_predictor_ranges=ranges))
            print(mode+' / '+group+': '+str(len(nodes))+' sources x 101 SE points',flush=True)
    qualitative_report=qualitative(network,nodes)
    require(qualitative_report['cross_task_supply_edges']==0,'unexpected cross-task supply semantics')
    sensitivity=[dict(model=s['model'],group=s['group'],task_id=s['task_id'],source=s['source'],source_role=s['source_role'],
        source_alias=s['source_alias'],source_physical_id=s['source_physical_id'],target=s['target'],target_alias=s['target_alias'],
        **s['summary']) for s in series]
    counts=dict(series=len(series),scan_points=len(series)*len(grid),direct_dependencies=len(qualitative_report['direct']),
        indirect_paths=len(qualitative_report['indirect']),cross_task_supply_edges=qualitative_report['cross_task_supply_edges'],
        core_crosschecks=sum(s['checks']['core_crosschecks'] for s in series),
        core_max_difference=max(s['checks']['core_max_difference'] for s in series),
        non_descendants_unchanged=all(s['checks']['non_descendants_unchanged'] for s in series))
    if args.production_fast:
        counts.update(core_max_difference=None,core_check_status='skipped',negative_points=sum(s['summary']['negative_points'] for s in series),
            negative_points_inside_marked_support=sum(y<0 and supported for s in series
                for y,supported in zip(s['grid_y'],s['inside_affected_training_support'])))
    protocol=dict(format_version='formation-dependency-se-sweep-1.0',grid_min=0,grid_max=100,grid_step=1,
        grid_interpretation='Dense SE samples, not seconds or a recovery-time model.',
        reference='All exogenous root SE=100; endogenous baseline recomputed, not all forced to100.',
        intervention='Suspend source incoming equation; clamp its output; recompute descendants without clipping.',
        support='Affected active equations only; each parent must lie in its marginal training range. Coverage is not a joint-domain or reliability proof.',
        sensitivity='Endpoint secant gain over supported integer SE points only; terminal self-clamps excluded from dependency ranking.',
        causal_and_parameter_uniqueness_established=False,refitted=False,network_reoptimized=False,
        sample_sha256=file_hash(args.samples),fit_publication_sha256=file_hash(args.fit/'publication_manifest.json'),
        code_sha256=file_hash(Path(__file__)))
    files={'protocol.json':dumps(protocol),'curves.json':dumps(dict(grid_x=grid,series=series)),
        'qualitative_dependencies.json':dumps(qualitative_report),'sensitivity.json':dumps(sensitivity),
        'sensitivity.csv':csv_text(sensitivity),'verification.json':dumps(counts),'input_bindings.json':dumps(bindings)}
    write_bundle(output,files)
    figures=make_plots(output,grid,series,nodes,network)
    (output/'figure_manifest.json').write_text(dumps({name:file_hash(output/name) for name in figures}),encoding='utf-8')
    print(dumps(counts));return 0


if __name__=='__main__':raise SystemExit(main())

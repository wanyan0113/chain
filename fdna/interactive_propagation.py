"""Owned fitted snapshots for on-demand, model-only interventions; never fit."""
from collections import OrderedDict
from copy import deepcopy
import math
from time import perf_counter
from .formation_source import require
from .formation_dependency_sweep import Recurrence, support_check, sweep


class InteractivePropagation:
    def __init__(self,snapshot,run_id):
        snapshot=deepcopy(snapshot)
        require(snapshot['format_version']=='fdna-interactive-1.0' and snapshot['run_id']==run_id,'interactive snapshot run mismatch')
        require(snapshot['baseline_policy']=='all_exogenous_roots_100','unsupported interactive baseline')
        self.nodes={n['id']:n for n in snapshot['nodes']}
        require(len(self.nodes)==len(snapshot['nodes']),'duplicate interactive node')
        self.jobs={};self.curves=OrderedDict()
        for job in snapshot['jobs']:
            key=job['model'],job['group'];require(key not in self.jobs,'duplicate interactive job')
            engine=Recurrence(job['fitted_model'],job['extension'])
            require(set(engine.order)==set(self.nodes),'interactive node coverage changed')
            require(all(self.nodes[e['feeder']]['task']==self.nodes[e['receiver']]['task'] for e in engine.model['edges']),
                    'interactive R/D/A view does not support cross-task supply edges')
            ranges=job['training_predictor_ranges']
            require(set(ranges)==set(engine.incoming),'interactive training receiver coverage changed')
            for receiver,edges in engine.incoming.items():
                require(set(ranges[receiver])=={e['feeder'] for e in edges},'interactive training feeder coverage changed')
                for lo,hi in ranges[receiver].values():
                    require(type(lo) in (int,float) and type(hi) in (int,float) and math.isfinite(lo) and math.isfinite(hi) and lo<=hi,'invalid interactive training range')
            roots={n:100. for n in engine.roots};baseline=engine.compute(roots)
            self.jobs[key]=(engine,ranges,roots,baseline)

    def _request(self,task,model,group,role):
        require((model,group) in self.jobs,'unknown fitted model/environment')
        own=[n for n in self.nodes.values() if n['task']==task]
        require(len(own)==3 and {n['role'] for n in own}=={'insight','coordination','manifestation'},'interactive view requires task-local R/D/A')
        own.sort(key=lambda n:['insight','coordination','manifestation'].index(n['role']))
        require(role in ('insight','coordination','manifestation'),'unknown intervention role')
        source=next(n['id'] for n in own if n['role']==role)
        engine,ranges,roots,baseline=self.jobs[model,group]
        require(engine.descendants(source)<=set(n['id'] for n in own),'interactive view cannot omit cross-task effects')
        return own,source,engine,ranges,roots,baseline

    def point(self,task,model,group,role,se):
        begin=perf_counter();own,source,engine,ranges,roots,base=self._request(task,model,group,role)
        require(type(se) in (int,float) and math.isfinite(se) and 0<=se<=100,'SE must be finite and in [0,100]')
        changed=engine.compute(roots,{source:se});affected=engine.descendants(source)
        require(all(changed[n]==base[n] for n in engine.order if n!=source and n not in affected),'non-descendant changed')
        core=engine.core(roots,source,se);require(core['status']=='complete','interactive core blocked')
        error=max(abs(n['value']-changed[n['id']]) for n in core['nodes'])
        require(error<=1e-8,'interactive/core mismatch')
        issues=support_check(engine,changed,affected,ranges)
        return dict(sourceRole=role,se=se,supported=not issues,support_issues=issues,suspendedIncoming=bool(engine.incoming.get(source)),
            nodes=[dict(id=n['id'],member=n['member'],role=n['role'],baseline=base[n['id']],current=changed[n['id']],
                delta=changed[n['id']]-base[n['id']],isSource=n['id']==source,affected=n['id']==source or n['id'] in affected,
                outsideRange=not 0<=changed[n['id']]<=100) for n in own],
            checks=dict(core_max_difference=error,non_descendants_unchanged=True),
            policy=dict(refitted=False,network_reoptimized=False,causal_effect_established=False),compute_ms=(perf_counter()-begin)*1000)

    def curve(self,task,model,group):
        key=(task,model,group)
        if key not in self.curves:
            rows=[]
            for role in ('insight','coordination'):
                own,source,engine,ranges,roots,base=self._request(task,model,group,role)
                row=sweep(engine,source,own[-1]['id'],ranges,list(range(101)))
                row.update(task_id=task,model=model,group=group,source_role=role);rows.append(row)
            self.curves[key]=dict(grid_x=list(range(101)),series=rows)
            if len(self.curves)>32:self.curves.popitem(last=False)
        self.curves.move_to_end(key)
        return deepcopy(self.curves[key])

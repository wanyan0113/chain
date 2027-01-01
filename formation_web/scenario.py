"""Recompute a separately labelled web scenario, without modifying a published run."""
import csv
import json
import tempfile
import threading
from pathlib import Path
import io
import uuid
import logging
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
from fdna.formation_source import require,extract_facts,candidate_graph,capacity_binding
from fdna.formation_source_verify import verify_projection
from fdna.formation_rules import instantiate
from fdna.formation_task_outputs import compile_review
from fdna.formation_simulation import configuration,run
from fdna.formation_fit_inputs import prepare as prepare_fits
from fdna.network_workflow import fit_network
from fdna.formation_dependency_sweep import Recurrence,sweep
from fdna.interactive_propagation import InteractivePropagation
from workflow_tools.run_formation_fdna_fits import fitted_exports
from task_flow.team_execution import verify_execution
from task_flow.capacity_reference import reconstruct,reference_evaluate
from formation_web.interpretation import paragraphs,markdown
from fdna.formation_centrality import summary,describe


def analyze(root,stage,changes,config,details,progress):
    run=fit_structure(root,stage,changes,config,progress)
    curves=run.pop('series')
    snapshot=run.pop('snapshot')
    settings=run.pop('config')
    picked={(c['task_id'],c['source_role']):c for c in curves if c['model']=='free_delta' and c['group']=='normal'}
    tasks=[]
    for t in run['chains']:
        result=dict(task_id=t)
        for role,mark in [('insight','R'),('coordination','D'),('manifestation','A')]:
            c=picked[t,role]
            result[mark]=c['source_physical_id']
            if mark=='A':continue
            result[mark+'_to_A_supported_gain']=c['summary']['supported_gain']
            result[mark+'_support']=c['summary']['supported_x_range']
        a,b=[result[k+'_to_A_supported_gain'] for k in ('R','D')]
        result['D_gain_at_least_R']=b>=a if None not in (a,b) else None
        tasks.append(result)
    runs=dict(series=len(curves),scan_points=sum(len(c['grid_y']) for c in curves),
              direct_dependencies=len(run['edges']),indirect_paths=len(tasks),cross_task_supply_edges=0,
              negative_points=sum(c['summary']['negative_points'] for c in curves),
              negative_points_inside_marked_support=sum(y<0 and ok for c in curves
                  for y,ok in zip(c['grid_y'],c['inside_affected_training_support'])),
              core_check_status='skipped' if config.get('mode')=='production_fast' else 'checked')
    with tempfile.TemporaryDirectory() as tmp:
        directory=Path(tmp)
        with (directory/'sensitivity.csv').open('w',encoding='utf8',newline='') as output:
            fields=['task_id','model','group','source_role','supported_gain','rank_eligible']
            writer=csv.DictWriter(output,fieldnames=fields)
            writer.writeheader()
            for line in curves:
                writer.writerow({k:line[k] if k in line else line['summary'][k] for k in fields})
        notes=paragraphs(directory,tasks,runs,[],details['names'],list(settings['condition_groups'].values()))
    notes[-1]=('情景边界','固定替换后的选网，不模拟修复时间。沿用本轮模拟规则、随机种子与环境，按新装备集合重新分配模拟档位并拟合。非实测可靠性。未重新执行正式发布和参数辨识审查。')
    notes.insert(0,('切换方案','本次单独重算，替换了 '+str(len(changes))+' 条链：'+'、'.join(details['names'].get(t,t) for t in changes)+'。原报告保持不变。'))
    run.update(analysis=notes,results=tasks,warnings=['SCENARIO_ONLY'],groups=run['groups'])
    out=io.StringIO()
    writer=csv.DictWriter(out,fieldnames=list(tasks[0]))
    writer.writeheader()
    writer.writerows(tasks)
    return dict(snapshot=snapshot,data=run,series=curves,csv=out.getvalue().encode('utf-8-sig'),
                report=('# 切换后网络分析 · '+root.name+'\n\n'+markdown(notes)+describe(run['centrality'])).encode('utf8'))


class ScenarioCache:
    """Only accept proposals returned by this server, never chains supplied by browsers."""
    def __init__(self):
        self.lock=threading.Lock()
        self.proposals={}
        self.slot=threading.BoundedSemaphore(1)
        self.worker=ThreadPoolExecutor(max_workers=1)

    def register(self,rid,proposal):
        key=uuid.uuid4().hex
        with self.lock:
            if len(self.proposals)>=12:
                old=next((k for k,v in self.proposals.items() if v['state']!='running'),None)
                if not old:raise ValueError('预演队列忙')
                del self.proposals[old]
            self.proposals[key]=dict(parent=rid,changes=proposal['changes'],state='pending',step='等待重算')
        return key

    def entry(self,rid,key):
        with self.lock:
            item=self.proposals.get(key)
            if not item or item['parent']!=rid:raise ValueError('方案已过期，请重新切换')
            return item

    def start(self,rid,key,root,stage,config,details):
        item=self.entry(rid,key)
        with self.lock:
            if item['state'] in ('running','ready'):return
            if not self.slot.acquire(False):raise ValueError('另一份故障场景正在计算，请稍后再试')
            item.update(state='running',step='正在准备')
            self.worker.submit(self.build,item,root,stage,config,details)

    def build(self,item,root,stage,config,details):
        def update(msg):
            with self.lock:item['step']=msg
        try:
            payload=analyze(root,stage,item['changes'],config,details,update)
            with self.lock:item.update(state='ready',step='重算完成',result=payload)
        except Exception as exc:
            logging.exception('Case analysis failed')
            with self.lock:item.update(state='error',step='重算未完成：'+str(exc)[:180])
        finally:
            self.slot.release()

    def get(self,rid,key):
        pair=self.entry(rid,key)
        if pair['state']!='ready':raise ValueError('切换后分析尚未就绪')
        return pair['result']


def read(path):
    return json.loads(path.read_bytes())


def structure(root,stage,changes):
    """Reconstruct physical identities and paths from native evidence for the exact replacement IDs."""
    origin=stage(root,'source_package')
    joint=stage(root,'joint_network')
    scene=read(joint/'resource_scene.json')
    original=read(joint/'selected_chains.json')['chains']
    previous=read(stage(root,'capability_facts')/'projection.json')
    receipt=origin.parent/'accepted_projection_input.json'
    if receipt.is_file():
        accepted=read(receipt)['bundle']
        require(accepted['chains']==original and accepted['scene']==scene,'来源缓存与本轮选网不一致')
        evidence=accepted['evidence']
    else:
        evidence={}
    chosen={}
    selected={}
    for key,base in original.items():
        task=base['task']
        cid=changes[task]['candidate'] if task in changes else key
        if key==cid and key in evidence:
            chosen[key]=base
            selected[key]=evidence[key]
            continue
        target=task.split('-')[-1]
        path=stage(root,'task/'+target+'/native')/'team_report.json'
        report=read(path)
        native=report['candidates'][cid]
        candidate=next(v for v in read(stage(root,'task/'+target+'/score')/'candidates.json') if v['id']==cid)
        require(candidate['candidate_id']==cid and native['task']==task and
                all(native[k]==candidate[k] for k in ('execution','start_s','end_s','task','flow_id','resource_feasibility'))
                and all(candidate['plan'].get(k)==v for k,v in native['plan'].items()),'切换链与本轮原生证据不一致')
        rows=[a for a in report['analyses'] if cid in a['candidate_ids']]
        require(len(rows)==1 and rows[0]['owl_reasoning']['status']=='passed','能力依据不完整')
        analysis=rows[0]
        doc=analysis['design_input']
        require(all(doc[k]==scene[k] for k in ('artifacts','resource_groups','policies')),'资源场景不一致')
        job=next(v for v in doc['tasks'] if v['id']==task)
        templates=doc['knowledge']['sequences_inline']['templates']
        require(len(templates)==1,'任务模板不唯一')
        verify_execution(native,job,templates[0],doc,report['input_snapshot']['config'],
                         report['context']['communication_model'])
        chosen[cid]=candidate
        selected[cid]=dict(analysis=analysis,native=native,execution_reverified=True,
                          source=dict(scenario_run=root.name,task=task,candidate_id=cid,
                                      sha256=sha256(path.read_bytes()).hexdigest(),input_hash=report['input_hash']))
        del report
    policy=scene['policies']['multi_role_capacity']
    works=[item for c in chosen.values() for item in c['execution']['capacity_ledger']['works']]
    audit=reference_evaluate(policy['resources'],works,reconstruct(policy['resources'],works,policy['rules']))
    require(audit['feasible'],'切换方案容量越界')
    bundle=dict(chains=chosen,scene=scene,evidence=selected,historical_audit=audit,
                input_checks=[dict(parent_run=root.name)],verifier_checks=[])
    facts=extract_facts(bundle,previous['scenario'])
    graph=candidate_graph(facts,previous['scenario'])
    require(not facts['issues'] and not graph['issues'] and not graph['self_loops'] and not graph['has_directed_cycle'],'故障方案的能力事实不完整')
    projection=dict(scenario=previous['scenario'],relay_policy=previous['relay_policy'],input_scope=previous['input_scope'],
                    facts=facts,candidate_graph=graph,capacity_binding=capacity_binding(bundle),
                    scope='web_joint_failover_experiment',status='candidate_graph_review_pending')
    check=verify_projection(bundle,projection)
    require(check['status']=='passed','替换后投影独立核对未通过')
    projection['independent_verification']=check
    rule=read(stage(root,'task_output_structure')/'review.json')['rule']
    review=instantiate(projection,rule)
    return (*compile_review(projection,review),chosen,facts)


def fit_structure(root,stage,changes,cfg,on_status):
    on_status('重建能力与物理路径')
    network,template,side,chosen,facts=structure(root,stage,changes)
    sim=cfg['simulation']
    settings=configuration(network,side,sim['seed'],sim['repetitions'],sim.get('environment',[0,.4,.8]))
    on_status('生成新网络模拟样本')
    generated=run(network,side,settings)
    rows=generated['rows']
    nodes=side['outputs']
    jobs=[]
    with tempfile.TemporaryDirectory() as tmp:
        directory=Path(tmp)
        physical=directory/'structure'
        physical.mkdir()
        (physical/'network.json').write_text(json.dumps(network),encoding='utf8')
        samples=directory/'samples.json'
        samples.write_text(json.dumps(rows),encoding='utf8')
        config_dir=directory/'fit'
        protocol=prepare_fits(physical,samples,config_dir,**cfg['fit'])
        from concurrent.futures import ProcessPoolExecutor
        import multiprocessing
        with ProcessPoolExecutor(max_workers=3,mp_context=multiprocessing.get_context('spawn')) as pool:
            for mode in protocol['order']:
                on_status('拟合'+('基础模型' if mode=='base' else '自由 δ 模型'))
                config=read(config_dir/(mode+'_config.json'))
                fit=fit_network(network,rows,config,group_pool=pool)
                require(fit['status']=='complete','情景拟合未完成')
                exports=fitted_exports(fit,template,generated['baseline'],side)
                for group in settings['condition_groups']:
                    model=json.loads(exports['fitted_models/'+group+'.json'])
                    extension=json.loads(exports['extensions/'+group+'.json']) if mode!='base' else None
                    engine=Recurrence(model,extension)
                    ranges={}
                    for receiver,edges in engine.incoming.items():
                        ranges[receiver]={}
                        for edge in edges:
                            key=edge['feeder']
                            vals=[v['predictor_values'][key] for v in rows if v['fit_group']==group and v['split']=='train']
                            ranges[receiver][key]=[min(vals),max(vals)]
                    jobs.append(dict(model=mode,group=group,fitted_model=model,extension=extension,training_predictor_ranges=ranges))
    snapshot=dict(format_version='fdna-interactive-1.0',run_id=root.name,baseline_policy='all_exogenous_roots_100',
                  nodes=[dict(id=n['id'],task=n['task_id'],role=n['role'],member=n['artifact_id']) for n in nodes],jobs=jobs)
    InteractivePropagation(snapshot,root.name)
    on_status('重新计算执行端响应曲线')
    terminal={n['task_id']:n['id'] for n in nodes if n['role']=='manifestation'}
    series=[]
    for job in jobs:
        evaluator=Recurrence(job['fitted_model'],job['extension'])
        for node in nodes:
            t=node['task_id']
            values=sweep(evaluator,node['id'],terminal[t],job['training_predictor_ranges'],list(range(101)),crosscheck=cfg.get('mode')!='production_fast')
            values.update(model=job['model'],group=job['group'],task_id=t,source_role=node['role'],source_physical_id=node['physical_id'])
            series.append(values)
    routes={(m['task_id'],m['message_index']):m['physical_path'][1:-1] for m in facts['communications']}
    chains={}
    for c in chosen.values():
        t=c['task']
        chains[t]=dict(metrics=c['metrics'],score=c['score'],schedule=c['execution']['schedule'],
            relays=[routes[t,j] for j in range(len(c['execution']['messages']))],
            members=[dict(role=n['role'],uid=n['physical_id'],id=n['id']) for n in nodes if n['task_id']==t])
    return dict(centrality=summary(network,side),snapshot=snapshot,chains=chains,reference=generated['baseline'],groups=sorted(settings['condition_groups']),
                series=series,edges=network['edges'],config=settings)



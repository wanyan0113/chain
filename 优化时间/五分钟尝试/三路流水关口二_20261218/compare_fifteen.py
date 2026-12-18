"""Post-clock comparison: same upstream work, explicitly narrower analysis scope."""
from collections import Counter
from pathlib import Path
import hashlib,importlib.util,json,sys
ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT));OUT=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('copyB_compare',ROOT/'优化时间/八分钟尝试/FDNA复制B_独立实验_20261218/compare.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
Evidence=module.Evidence;canonical=module.canonical;signatures=module.signatures
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    a=Evidence(root=Path('D:/formation-runs/pipeline-gate2-v2-20261218/fifteen-batch-v2'))
    b=Evidence(root=Path('D:/formation-runs/pipeline-gate2-v2-20261218/fifteen-pipeline-v2'))
    finals=[e.final() for e in (a,b)]
    assert 'dependency_scan' not in b.commit['stages'] and 'interactive_point' in b.commit['stages']
    assert finals[1]['research_conclusion']['formal_full_analysis'] is False
    assert finals[1]['research_conclusion']['full_scan_executed'] is False
    tasks=a.commit['experiment_definition']['tasks'];assert tasks==b.commit['experiment_definition']['tasks']
    selections=[e.data('joint_network','selected_network.json')['network']['chains'] for e in (a,b)];rows=[]
    for task in tasks:
        native=[e.data('task/'+task+'/native','team_report.json') for e in (a,b)]
        assert native[0]['input_snapshot']==native[1]['input_snapshot']
        assert native[0]['candidates']==native[1]['candidates']
        for name in ('candidates.json','evaluation.json','raw_metrics.json','member-metrics.json','verification.json'):
            assert a.data('task/'+task+'/score',name)==b.data('task/'+task+'/score',name), (task,name)
        keys=[signatures(r) for r in native];assert Counter(keys[0].values())==Counter(keys[1].values())
        scores=[];selected=[]
        for i,e in enumerate((a,b)):
            pool=e.data('task/'+task+'/score','candidates.json')
            scores.append(Counter((keys[i][c['candidate_id']],canonical({k:c[k] for k in ('metrics','score','normalized')})) for c in pool))
            selected.append([keys[i][cid] for cid in selections[i] if cid in keys[i]])
            handoff=e.data('task/'+task+'/score','source_binding.json')['native_verification_handoff']
            assert handoff and all(r['run_id']==e.commit['run_id'] and r['mode']=='reused_committed_native_verification' for r in handoff)
        assert scores[0]==scores[1] and selected[0]==selected[1];rows.append(dict(task=task,candidates=len(keys[0])))
    assert sum(r['candidates'] for r in rows)==28383
    for name in ('selected_network.json','selected_chains.json','resource_scene.json','search_config.json','capacity_audit.json','index.json','verification.json'):
        assert a.data('joint_network',name)==b.data('joint_network',name), name
    samples=[e.raw(e.stage('se_generation','samples.json')) for e in (a,b)]
    assert sha(samples[0])==sha(samples[1]) and len(json.loads(samples[0]))==1440
    comparisons=[e.data('fit_and_publish','comparison.json') for e in (a,b)]
    for k in ('metrics','analysis','policy'):assert comparisons[0][k]==comparisons[1][k]
    fits=[]
    for model in ('base','free_delta'):
        manifests=[e.data('fit_and_publish',model+'/manifest.json') for e in (a,b)]
        stable=['边参数.csv','节点状态.csv','预测指标.csv','逐条预测.csv','局部排除记录.csv','dependency_analysis.json','节点退化影响.csv','依赖传播路径.csv','退化核验状态.csv']
        assert all(manifests[0][n]==manifests[1][n] for n in stable)
        old,new=a.nested_report(model),b.nested_report(model);count=attempts=0
        for k in ('config_snapshot','data_sha256','topology','policies','limits','status'):assert old[k]==new[k]
        assert len(old['jobs'])==len(new['jobs'])
        for x,y in zip(old['jobs'],new['jobs']):
            assert canonical({k:v for k,v in x.items() if k!='local_fits'})==canonical({k:v for k,v in y.items() if k!='local_fits'})
            for u,v in zip(x['local_fits'],y['local_fits']):
                assert canonical({k:z for k,z in u.items() if k!='fit'})==canonical({k:z for k,z in v.items() if k!='fit'})
                exclude={'case','input_sha256','source_snapshot','samples_snapshot'}
                assert canonical({k:z for k,z in u['fit'].items() if k not in exclude})==canonical({k:z for k,z in v['fit'].items() if k not in exclude})
                assert canonical({k:z for k,z in u['fit']['samples_snapshot'].items() if k!='case_sha256'})==canonical({k:z for k,z in v['fit']['samples_snapshot'].items() if k!='case_sha256'})
                count+=1;attempts+=sum(len(r['attempts']) for r in u['fit']['receivers'])
        fits.append(dict(model=model,local_fits=count,attempts=attempts));del old,new
    assert sum(x['local_fits'] for x in fits)==180 and sum(x['attempts'] for x in fits)==2160
    # Recompute the requested decimal with the prior accepted fitted model.
    from fdna.interactive_propagation import InteractivePropagation
    point=b.data('interactive_point','point.json');snapshot=b.data('interactive_point','interactive-model.json')
    protocol=b.data('interactive_point','protocol.json');q=protocol['query']
    old_snapshot=json.loads(json.dumps(snapshot));old_snapshot['run_id']=a.commit['run_id']
    for job in old_snapshot['jobs']:
        m,g=job['model'],job['group'];job['fitted_model']=a.data('fit_and_publish',f'{m}/fitted_models/{g}.json')
        if m=='free_delta':job['extension']=a.data('fit_and_publish',f'{m}/extensions/{g}.json')
    expected=InteractivePropagation(old_snapshot,a.commit['run_id']).point(q['task'],q['model'],q['group'],q['role'],q['se'])
    assert {k:v for k,v in point.items() if k!='compute_ms'}=={k:v for k,v in expected.items() if k!='compute_ms'}

    assert read(OUT/'fifteen-batch-v2/native-inputs.json')==read(OUT/'fifteen-pipeline-v2/native-inputs.json')
    timings=[read(OUT/label/'timing.json') for label in ('fifteen-batch-v2','fifteen-pipeline-v2')]
    assert all(t['status']=='completed' and t['production_unchanged'] and t['frozen_files_unchanged'] for t in timings)
    from experiments.pipeline_gate1 import replay_events
    summaries=list(b.root.glob('pipeline-summary-*.json'));assert len(summaries)==1
    summary=read(summaries[0]);assert summary['event_replay']=='passed'
    events=[json.loads(line) for line in (b.root/summary['events_file']).read_text(encoding='utf-8').splitlines()]
    replay_events(events)
    result=dict(status='passed',tasks=rows,samples=1440,fits=fits,point_equal=True,stages=40,
        timing=timings,event_count=len(events),event_replay='passed',event_io_seconds=summary['event_io_seconds'],
        limitations='Single isolated pair, not gate-three stability acceptance; production default unchanged.')
    (OUT/'fifteen-comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()

"""Semantic comparison of new source identities; no rewriting run outputs."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path

def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def native_value(c):return {k:v for k,v in c.items() if k!='candidate_id'}
def write(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def node_key(n):return tuple(n[k] for k in ('task_id','physical_id','artifact_id','capability_uri','role'))
def graph_value(d):
    d=d['instance_review'];keys={n['id']:node_key(n) for n in d['nodes']}
    nodes=sorted(keys.values())
    edges=sorted((keys[e['feeder']],keys[e['receiver']],e['task_id'],e['classification'],tuple(e['path']),tuple(e['physical_path'])) for e in d['edges'])
    return nodes,edges
def main():
    p=argparse.ArgumentParser();p.add_argument('--baseline',type=Path,required=True);p.add_argument('--current',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--partial',action='store_true');a=p.parse_args()
    current=read(a.current/'commit.json');results=[]
    tasks=list(current['experiment_definition']['tasks'])
    for t in tasks:
        key=f'task/{t}/score';path=a.output/'tasks'/f'{t}.json'
        if key not in current['stages']:continue
        if path.exists():results.append(read(path));continue
        before=read(a.baseline/f'stages/task/{t}/native/r0001/payload/team_report.json')
        after=read(a.current/current['stages'][f'task/{t}/native']['revision']/'payload/team_report.json')
        old=list(before['candidates'].values());new=list(after['candidates'].values())
        oldhash=[digest(native_value(c)) for c in old];newhash=[digest(native_value(c)) for c in new]
        same_set=set(oldhash)==set(newhash) and len(oldhash)==len(set(oldhash))==len(newhash)==len(set(newhash))
        names={c['candidate_id']:h for c,h in zip(new,newhash)};oldnames={c['candidate_id']:h for c,h in zip(old,oldhash)}
        prior=read(a.baseline/f'stages/task/{t}/score/r0001/payload/candidates.json')
        fresh=read(a.current/current['stages'][key]['revision']/'payload/candidates.json')
        oldscores={oldnames[c['candidate_id']]:{k:c[k] for k in ('metrics','score','normalized')} for c in prior}
        newscores={names[c['candidate_id']]:{k:c[k] for k in ('metrics','score','normalized')} for c in fresh}
        r=dict(task=t,baseline_candidates=len(old),new_candidates=len(new),same_candidate_business_content=same_set,
            same_candidate_order=oldhash==newhash,same_scores_and_normalization=oldscores==newscores,
            native_verification=after.get('independent_verification'),
            identity_policy='Only candidate_id excluded; full plan, execution, capacity ledger, metrics, times and feasibility compared exactly. Candidate IDs correctly change with input/knowledge provenance.')
        r['passed']=same_set and r['same_candidate_order'] and r['same_scores_and_normalization']
        write(path,r);results.append(r)
        del before,after,old,new,prior,fresh
    summary=dict(compared_tasks=len(results),expected_tasks=len(tasks),candidate_total=sum(r['new_candidates'] for r in results),
        all_compared_tasks_equivalent=all(r['passed'] for r in results),tasks=results,
        run_id=current['run_id'],figure2_reuse='not_determined',comparison_scope='per-task candidates, full execution/capacity, score and normalization; identity/provenance differences reported separately')
    if 'joint_network' in current['stages']:
        old=read(a.baseline/'stages/joint_network/r0001/payload/selected_chains.json')['chains']
        new=read(a.current/current['stages']['joint_network']['revision']/'payload/selected_chains.json')['chains']
        def selected(rows):
            return {c['task']:{k:v for k,v in c.items() if k not in ('candidate_id','id')} for c in rows.values()}
        summary['selected_chains_equal']=selected(old)==selected(new)
        oldnet=read(a.baseline/'stages/joint_network/r0001/payload/selected_network.json')
        newnet=read(a.current/current['stages']['joint_network']['revision']/'payload/selected_network.json')
        summary['joint_score']={'baseline':oldnet['network']['score'],'new':newnet['network']['score']}
        summary['joint_search']={'baseline':oldnet['network_search'],'new':newnet['network_search']}
    if 'task_output_structure' in current['stages']:
        old=read(a.baseline/'stages/task_output_structure/r0001/payload/review.json')
        new=read(a.current/current['stages']['task_output_structure']['revision']/'payload/review.json')
        og,ng=graph_value(old),graph_value(new)
        summary['task_output_graph']={'same_nodes':og[0]==ng[0],'same_edges_and_paths':og[1]==ng[1],
            'nodes':len(ng[0]),'edges':len(ng[1]),'capability_identities':len({(n[1],n[3]) for n in ng[0]}),
            'node_ids_expected_to_change':'Node IDs bind changed chain/source identities; graph comparison uses task, physical UID, member, capability and role.'}
        if summary.get('selected_chains_equal') and og==ng:summary['figure2_reuse']='yes_as_structural_illustration_for_both_runs_with_separate_source_note'
    finals=list(a.current.glob('run_manifest-*.json'))
    if current.get('final'):
        pointer=current['final'];fp=a.current/pointer['path']
        assert hashlib.sha256(fp.read_bytes()).hexdigest()==pointer['sha256'],'Final publication changed'
        final=read(fp)
        summary['execution_integrity']=final['execution_integrity'];summary['completed_stages']=len(final['stages'])
    if 'fit_and_publish' in current['stages']:
        old=read(a.baseline/'stages/fit_and_publish/r0001/payload/comparison.json')
        new=read(a.current/current['stages']['fit_and_publish']['revision']/'payload/comparison.json')
        def metrics(x):return {(r['model'],r['group']):r['rmse'] for r in x['metrics'] if r['split']=='holdout' and r['prediction']=='recursive'}
        om,nm=metrics(old),metrics(new)
        summary['fit_holdout_recursive_rmse']=[dict(model=k[0],environment=k[1],baseline=om[k],new=nm[k],difference=nm[k]-om[k]) for k in sorted(om)]
        summary['fit_metrics_equal']=om==nm
    write(a.output/'comparison.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('tasks','joint_search','execution_integrity')},ensure_ascii=False))
    if not a.partial and len(results)!=len(tasks):raise SystemExit('Full comparison requires all task scores')
    if not summary['all_compared_tasks_equivalent']:raise SystemExit('Per-task equivalence failed')
if __name__=='__main__':main()

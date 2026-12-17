"""Post-run semantic comparison, allowing declared generated identity changes.

Does not affect execution order, planner policies, numerical models or old runs.
Opaque candidate/policy hashes and provenance paths are not semantic identities.
"""
from pathlib import Path
from collections import Counter
import argparse,json
from fdna.structure import digest


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def stage(root,commit,name):return root/commit['stages'][name]['revision']/'payload'


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def signatures(report):
    scene=report['input_snapshot']['scene'];codes=scene['policies']['multi_role_capacity']['role_codes']
    aliases={a['id']:'@'+a['attributes']['physical_id']+'/'+codes[a['id']] for a in scene['artifacts']}
    def normalize(value):
        if isinstance(value,str):return aliases.get(value,value)
        if isinstance(value,list):return [normalize(v) for v in value]
        if isinstance(value,dict):return {aliases.get(k,k):normalize(v) for k,v in value.items()}
        return value
    def ordered(rows):return sorted(rows,key=canonical)
    result={}
    for cid,chain in report['candidates'].items():
        plan=normalize(chain['plan'])
        plan['connections']=ordered(plan['connections']);plan['resource_usage']=ordered(plan['resource_usage'])
        execution=normalize({k:v for k,v in chain['execution'].items() if k!='capacity_ledger'})
        ledger=chain['execution']['capacity_ledger'];works=[]
        for work in ledger['works']:
            row={k:work[k] for k in ('task_id','action_id','work_type','start_ms','end_ms')}
            row['participants']=ordered([normalize({k:p[k] for k in ('uid','artifact_id','role','function','start_ms','end_ms')}) for p in work['participants']])
            works.append(row)
        peaks=ordered([{k:r[k] for k in ('resource_id','peak') if k in r} for r in ledger['resources']])
        signature=digest(dict(task=chain['task'],plan=plan,execution=execution,start_s=chain['start_s'],end_s=chain['end_s'],
                              resource_feasibility=chain['resource_feasibility'],works=ordered(works),resource_peaks=peaks,capacity_feasible=ledger['feasible']))
        result[cid]=signature
    return result


def compare(before,after,output):
    before=Path(before);after=Path(after);output=Path(output)
    if output.exists():raise ValueError('Use a fresh comparison output')
    old_commit=read(before/'commit.json');new_commit=read(after/'commit.json')
    targets=read(stage(after,new_commit,'input_preflight')/'effective_config.json')['tasks']
    selected_old=read(stage(before,old_commit,'joint_network')/'selected_chains.json')['chains']
    selected_new=read(stage(after,new_commit,'joint_network')/'selected_chains.json')['chains']
    rows=[];selected_checks=[]
    for target in targets:
        print('Compare native and score '+target,flush=True)
        old=read(stage(before,old_commit,'task/'+target+'/native')/'team_report.json')
        new=read(stage(after,new_commit,'task/'+target+'/native')/'team_report.json')
        old_keys=signatures(old);new_keys=signatures(new)
        same_pool=Counter(old_keys.values())==Counter(new_keys.values())
        def scores(root,commit,keys):
            pool=read(stage(root,commit,'task/'+target+'/score')/'candidates.json')
            return Counter((keys[c['candidate_id']],canonical({k:c[k] for k in ('metrics','score','normalized')})) for c in pool)
        same_scores=scores(before,old_commit,old_keys)==scores(after,new_commit,new_keys)
        old_selected=[old_keys[cid] for cid in selected_old if cid in old_keys]
        new_selected=[new_keys[cid] for cid in selected_new if cid in new_keys]
        rows.append(dict(target=target,old_candidates=len(old_keys),new_candidates=len(new_keys),same_semantic_candidates=same_pool,same_all_scores=same_scores))
        selected_checks.append(dict(target=target,same_selected_semantics=old_selected==new_selected,old=old_selected,new=new_selected))
        del old,new,old_keys,new_keys
    report=dict(status='passed' if all(r['same_semantic_candidates'] and r['same_all_scores'] for r in rows) else 'different',
        comparison=rows,selected=selected_checks,same_selected_network=all(r['same_selected_semantics'] for r in selected_checks),
        old_total=sum(r['old_candidates'] for r in rows),new_total=sum(r['new_candidates'] for r in rows),
        identity_policy='normalize member IDs by physical UID and native role code; candidate/policy hashes may change',
        compared='steps, capability assignments, connections, resource usage, schedules, messages, chosen routes, work participants, resource peaks, raw metrics, normalized values and scores',
        fdna_numeric_equivalence='not inferred from candidate equivalence; output identities and seeded simulation are separate checks')
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('comparison','selected')},ensure_ascii=False,indent=2))
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('before','after','output'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();r=compare(a.before,a.after,a.output)
    if r['status']!='passed':raise SystemExit(1)


if __name__=='__main__':main()

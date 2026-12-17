"""Summarize ordinary trials; never mix count/profiler runs into medians."""
from pathlib import Path
import hashlib
import json
import statistics

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'tmp/step-identity-experiment-20261217'
def read(path):return json.loads(path.read_text(encoding='utf-8'))

checks=read(OUT/'low-level-differential.json')
rows=[]
archive=Path('D:/formation-runs/formation-15-equipment-v12-repeat-20261217')
authority=read(archive/'commit.json')
def file_digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for part in iter(lambda:stream.read(1024*1024),b''):value.update(part)
    return value.hexdigest()


def key_order_paths(left,right,path='$'):
    result=set()
    if isinstance(left,dict):
        if list(left)!=list(right):result.add(path)
        for key in left:result.update(key_order_paths(left[key],right[key],path+'.'+key))
    elif isinstance(left,list):
        for a,b in zip(left,right):result.update(key_order_paths(a,b,path+'[*]'))
    return result
for version in ('old','new'):
    for task in ('T1','T5'):
        for trial in range(1,4):
            rows.append(read(OUT/version/(task+'-ordinary-'+str(trial)+'.json')))
        rows.append(read(OUT/version/(task+'-counts-0.json')))
    for manifest in (version+'-files.json',version+'-supplement-files.json'):
        for name,expected in read(OUT/manifest).items():
            if hashlib.sha256((OUT/version/name).read_bytes()).hexdigest()!=expected:
                raise ValueError('Snapshot source/input changed: '+version+'/'+name)
for row in rows:
    assert all(row['equivalence'].values())
    assert set(row['handoff_modes'])=={'reused_committed_native_verification'}
    original=archive/authority['stages']['task/'+row['task']+'/score']['revision']/'payload'
    row['byte_equivalence']={name:file_digest(Path(row['payload'])/name)==file_digest(original/name) for name in row['equivalence']}
    row['key_order_differences']={name:sorted(key_order_paths(read(Path(row['payload'])/name),read(original/name)))
                                   for name,equal in row['byte_equivalence'].items() if not equal}
    # Existing documented non-deterministic object-key enumeration only.
    assert all(set(paths)<={'$[*].plan.members'} for paths in row['key_order_differences'].values())
    expected={'T1':1988,'T5':2493}[row['task']]*(5 if row['version']=='old' else 3)
    if row['mode']=='counts':assert row['counts']['plan_keys']==expected

table=[]
for task in ('T1','T5'):
    values={v:[r['score_seconds'] for r in rows if r['version']==v and r['task']==task and r['mode']=='ordinary'] for v in ('old','new')}
    old=statistics.median(values['old']);new=statistics.median(values['new'])
    table.append(dict(task=task,old=values['old'],new=values['new'],old_median=old,new_median=new,
        median_difference=old-new,median_percent=(old-new)/old*100,
        paired_differences=[a-b for a,b in zip(values['old'],values['new'])]))
summary=dict(status='passed',scope='two real task scoring experiments, not full 15-task acceptance',
             calls_per_candidate=dict(old=5,new=3),results=table,measurements=rows)
(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in summary.items() if k!='measurements'},ensure_ascii=False,indent=2))

from pathlib import Path
import json,hashlib,collections,sys
base=Path(__file__).resolve().parent
def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
def load(name):
    r=Path('D:/formation-runs')/name
    ref=json.loads((r/'commit.json').read_bytes())['final']
    if sha(r/ref['path'])!=ref['sha256']:
        raise ValueError(name)
    m=json.loads((r/ref['path']).read_bytes())
    files={}
    for stage,record in m['stages'].items():
        folder=r/record['revision']
        pub=folder/'publication_manifest.json'
        if sha(pub)!=record['publication_sha256']:
            raise ValueError(stage)
        for key,info in json.loads(pub.read_bytes())['files'].items():
            if sha(folder/key)!=info['sha256']:
                raise ValueError(key)
            files[stage+'/'+key]=info['sha256']
    return r,m,files
def warnings(m):
    return collections.Counter(json.dumps({k:v for k,v in w.items() if k!='policy_id'},sort_keys=True) for w in m['execution_integrity']['warnings'])
old,a,first=load('pipeline-width-01-a1')
new,b,second=load(sys.argv[1])
def compare(key):
    return [json.loads((r/m['stages'][key[0]]['revision']/key[1]).read_bytes()) for r,m in [(old,a),(new,b)]]
results={}
for stage,record in a['stages'].items():
    results[stage]=dict(status=record['status']==b['stages'][stage]['status'],different_files=[k for k in first.keys()|second.keys() if k.startswith(stage+'/') and first.get(k)!=second.get(k)])
    if stage.startswith('task/'):
        name='team_report.json' if stage.endswith('/native') else 'evaluation.json'
        path=next(p.relative_to(old/record['revision']) for p in (old/record['revision']).rglob(name))
        left,right=compare((stage,path))
        fields=['candidates','feasible_networks','evaluation','optimality'] if stage.endswith('/native') else ['candidates','weights','objective','pools']
        results[stage]['fields']={k:left[k]==right[k] for k in fields}
delta=warnings(a)-warnings(b)
extra=warnings(b)-warnings(a)
report=dict(baseline=new.name,stages=results,missing=list(delta.elements()),extra=list(extra.elements()),outputs=second,manifest=sha(next(new.glob('run_manifest-*.json'))))
(base/(new.name+'.json')).write_text(json.dumps(report,indent=2),encoding='utf8')
print(len(first),len(second),len(delta),len(extra),[k for k,v in results.items() if not v['status'] or not all(v.get('fields',{}).values())])
print([k for k in first if first[k]!=second.get(k) and k.endswith(('.csv','baseline_se.json','selected_network.json','dependency_analysis.json'))][:10])

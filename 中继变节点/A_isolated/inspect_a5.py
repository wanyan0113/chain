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

old,a,first=load('relay-a3-control-20261226-01')
work=old.parent/'relay-a5-15-01'
def require(condition,label):
    if not condition:
        raise ValueError(label)
def parse(path):
    return json.loads(path.read_bytes())
def stage(root,manifest,name):
    return root/manifest['stages'][name]['revision']
def compare(mode):
    new,b,files=load(work.name+'-'+mode)
    end=parse(work/(mode+'-exit.json'))
    integ=b['execution_integrity']
    require(end['code']==0 and not integ['blockers'] and integ['required_stages_complete'] and integ['evidence_verified'],'publication')
    require(set(a['stages'])==set(b['stages']) and len(b['stages'])==40,'stages')
    require(all(item['mode']=='executed' for item in b['timing']['stages']),'unexpected reuse')
    status=[k for k in a['stages'] if a['stages'][k]['status']!=b['stages'][k]['status']]
    changes=[]
    count=0
    for k in a['stages']:
        if not k.startswith('task/'):
            continue
        name='team_report.json' if k.endswith('/native') else 'evaluation.json'
        x,y=[parse(next(stage(r,m,k).rglob(name))) for r,m in [(old,a),(new,b)]]
        fields=['candidates','feasible_networks','evaluation','optimality'] if k.endswith('/native') else ['candidates','weights','objective','pools']
        for field in fields:
            count+=1
            if x[field]!=y[field]:
                changes.append([k,field])
    for key in first:
        if key.endswith(('.csv','selected_network.json','baseline_se.json','dependency_analysis.json','samples.json','task_results.json','curves.json','simulation_config.json','normal.json','comparison.json')):
            count+=1
            if files.get(key)!=first[key]:
                changes.append(key)
    def differing(x,y,prefix=''):
        if x==y:
            return set()
        if isinstance(x,dict) and isinstance(y,dict) and x.keys()==y.keys():
            return set().union(*(differing(x[k],y[k],prefix+'/'+k) for k in x))
        if isinstance(x,list) and isinstance(y,list) and len(x)==len(y):
            return set().union(*(differing(u,v,prefix+'/*') for u,v in zip(x,y)))
        return {prefix}
    provenance={}
    allowed={'simulation_config.json':{'/source_network_content_sha256','/source_sidecar_content_sha256'},
             'comparison.json':{'/input_bindings/*/network_sha256','/input_bindings/*/sidecar_sha256'},
             'network.json':{'/id'},'normal.json':{'/id','/case','/input_sha256'},
             'sidecar.json':{'/rule_approval/fact_verification/projection_content_sha256','/rule_approval/fact_verification/source_capacity_binding_sha256','/capacity_binding/verifier_checks/*/expected','/outputs/*/source/sha256','/review_content_sha256','/dependency_reviews/*/source/sha256','/source_projection_content_sha256','/capacity_binding/verifier_checks/*/actual'}}
    for key in list(changes)+['task_output_structure/payload/sidecar.json','task_output_structure/payload/network.json']:
        if not isinstance(key,str) or Path(key).name not in allowed:
            continue
        st,rel=key.split('/',1)
        x,y=[parse(stage(r,m,st)/rel) for r,m in [(old,a),(new,b)]]
        diff=differing(x,y)
        require(diff<=allowed[Path(key).name],key)
        if key.endswith('/sidecar.json'):
            require(all(v['expected']==v['actual'] for v in y['capacity_binding']['verifier_checks']),'capacity binding')
        provenance[key]=sorted(diff)
        if key in changes:
            changes.remove(key)
    oldwarn=warnings(a)
    current=warnings(b)
    out=dict(provenance=provenance,mode=mode,seconds=end['seconds'],percent=(end['seconds']/458.46-1)*100,files=len(files),warnings=len(integ['warnings']),missing=list((oldwarn-current).elements()),added=list((current-oldwarn).elements()),status_differences=status,business_checks=count,business_changes=changes,final=parse(new/'commit.json')['final'],output_hashes=files)
    report=stage(new,b,'final_report')/'payload'
    markdown=next(report.glob('*.md')).read_text(encoding='utf8')
    require(len(parse(report/'task_results.json'))==15,'tasks')
    if mode=='off':
        require(not (report/'relay_pair.json').exists() and '????????' not in markdown,'off')
    else:
        pair=parse(report/'relay_pair.json')
        sim=parse(stage(new,b,'se_generation')/'planning.json')
        require(pair==parse(stage(new,b,'fit_and_publish')/'planning.json') and pair['generator']==sim['values'],'handover')
        require(pair['plan_sha256']==sha(work/'src/fdna/relay_plan.json') and pair['plan_sha256'] in markdown,'policy')
        a4=parse(base/'A4/acceptance.json')
        require(len(pair['terms'])==30 and len(pair['generator'])==len(pair['fdna'])==45,'scope')
        for k in ['generator','fdna']:
            require(set(pair[k])==set(a4[k]) and all(abs(v-a4[k][n])<=1e-10 for n,v in pair[k].items()),k)
        side=parse(stage(new,b,'task_output_structure')/'payload/sidecar.json')
        for n in side['outputs']:
            k=n['id']
            require(f"|{n['task_id']}|{k}|{pair['generator'][k]:.8f}|{pair['fdna'][k]:.8f}|" in markdown,k)
        terms={(v['feeder'],v['receiver']):v for v in pair['terms']}
        for msg in sim['edges']:
            key=msg['feeder'],msg['receiver']
            term=terms[key]
            require(term['retained_fraction']==msg['retained_fraction'] and abs(term['operability']-pair['fdna'][key[0]]*msg['retained_fraction'])<=1e-10,key)
        out['paired_compute_seconds']=pair['seconds']+pair['generation_seconds']
    (base/('review-'+mode+'.json')).write_text(json.dumps(out,indent=2))
    print({k:v for k,v in out.items() if k not in ('output_hashes','provenance')},flush=True)
    require(not status and not changes and oldwarn==current,'business or warning difference')
for mode in sys.argv[1:]:
    compare(mode)

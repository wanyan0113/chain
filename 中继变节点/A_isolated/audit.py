from pathlib import Path
import json, csv, zipfile, hashlib, subprocess, sys
from decimal import Decimal
here = Path(__file__).resolve().parent
review = next(here.parent.glob('P8_*v1.0'))
run = Path('D:/formation-runs/pipeline-width-01-a1')
sha = lambda data: hashlib.sha256(data).hexdigest()
def check(ok, context):
    if not ok:
        raise ValueError(context)
def bound(path, expected):
    data = path.read_bytes()
    check(sha(data) == expected, path)
    return json.loads(data)
index = json.loads((review/'审查证据索引.json').read_bytes())
authority = json.loads((run/'commit.json').read_bytes())['final']
check(authority == index['authority'], 'authority')
manifest = bound(run/authority['path'], authority['sha256'])
check(manifest['run_id'] == index['run_id'], 'run')
def stage(name):
    rec = manifest['stages'][name]
    base = run/rec['revision']
    files = bound(base/'publication_manifest.json', rec['publication_sha256'])['files']
    def locate(suffix):
        key, = [k for k in files if k.endswith('/'+suffix)]
        path = base/key
        check(hashlib.file_digest(path.open('rb'),'sha256').hexdigest() == files[key]['sha256'],key)
        return path
    return locate
joint = stage('joint_network')
source = stage('source_package')
read = lambda p: json.loads(p.read_bytes())
network = read(joint('selected_network.json'))
chains = read(joint('selected_chains.json'))['chains']
side = read(stage('task_output_structure')('sidecar.json'))
outputs = {x['id']:x for x in side['outputs']}
def registry(scene):
    return {x['id']:x['attributes']['physical_id'] for x in scene['artifacts']}
aliases = registry(read(joint('resource_scene.json')))
rows = {}
groups = {}
internal = []
for chain in network['network']['chains']:
    selected = chains[chain]
    task = selected['task'].removeprefix('job-')
    archive = task+'/evidence.zip'
    entry = 'feasibility/team_report.json'
    with zipfile.ZipFile(source(archive)) as z:
        raw = z.read(entry)
    report = json.loads(raw)
    candidate = report['candidates'][chain]
    check([chain] in report['feasible_networks'] and candidate['execution']==selected['execution'],task)
    check(registry(report['input_snapshot']['scene'])==aliases,task)
    for i,m in enumerate(candidate['execution']['messages']):
        edge, = [e for e in side['dependency_reviews'] if e['chain_id']==chain and e['message_index']==i]
        path = [m['from_member'],*m['route']['via'],m['to_member']]
        ids = [aliases[x] for x in path]
        check(edge['path']==path and edge['physical_path']==ids and edge['source']['sha256']==sha(raw),task)
        for field,alias in [('feeder',path[0]),('receiver',path[-1])]:
            node = outputs[edge[field]]
            check(node['chain_id']==chain and node['artifact_id']==alias and node['physical_id']==aliases[alias],task)
        times = [Decimal(str(m[k]))*1000 for k in ('start_s','end_s')]
        check(all(t==int(t) for t in times),task)
        start,end = map(int,times)
        key = f"{manifest['run_id']}|{chain}|{i}"
        check(key not in rows,key)
        if len(ids)==2 and ids[0]==ids[1] and start==end:
            category='internal'
            internal.append(task)
        else:
            check(len(ids)==3 and start<end and path[1].startswith('C'),key)
            category='relay'
            groups.setdefault(ids[1],[]).append(key)
        rows[key]=dict(task=task,chain_id=chain,ordinal=str(i),stage_index=str(m['stage_index']),id=edge['id'],
            archive=archive,report_entry=entry,report_hash=sha(raw),role_path=' / '.join(path),physical_path=' / '.join(ids),
            category=category,parent_id=edge['feeder'],receiver_id=edge['receiver'],window_ms=f'[{start},{end})',review_key=key)
with (review/'规划消息与能力边核对.csv').open(encoding='utf-8-sig') as stream:
    table=list(csv.DictReader(stream))
mapping=read(here/'mapping.json')
def normalize(groups):
    return {k:sorted(v) for k,v in groups.items()}
diff=[]
for row in table:
    key=row['review_key']
    for field,value in rows.get(key,{'missing':True}).items():
        if row.get(field)!=value:
            diff.append([key,field,value,row.get(field)])
if normalize(groups)!=normalize(mapping['forwarding']) or sorted(internal)!=sorted(mapping['internal']):
    diff.append('mapping.json')
check(len(rows)==len(table)==len(set(x['review_key'] for x in table))==30 and len(network['targets'])==15 and sorted(internal)==['T23','T9'] and len(groups)==10,'scope')
(here/'audit.json').write_text(json.dumps(dict(rows=rows,differences=diff,services=groups,authority=authority),indent=2),encoding='utf8')
check(not diff,diff[:2])
print('30 OK')


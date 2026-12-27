from pathlib import Path
import hashlib,json
r=Path('D:/formation-runs/relay-a3-recovery-03')
base=r.parent/'relay-a3-control-20261226'
def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
def check(ok,name):
    if not ok:
        raise ValueError(name)
paused=json.loads((base/'pause03.json').read_bytes())
final=json.loads((r/'commit.json').read_bytes())
check(not paused.get('final') and final==json.loads((base/'continue03.json').read_bytes()),'pointer')
check(paused['run_id']==final['run_id'] and paused['stages']==final['stages'],'reuse')
ref=final['final']
check(sha(r/ref['path'])==ref['sha256'],'manifest')
manifest=json.loads((r/ref['path']).read_bytes())
check(manifest['stages']==final['stages'] and manifest['execution_integrity']['required_stages_complete'] and not manifest['execution_integrity']['blockers'],'integrity')
count=0
for stage,record in final['stages'].items():
    folder=r/record['revision']
    pub=folder/'publication_manifest.json'
    check(sha(pub)==record['publication_sha256'],stage)
    for key,info in json.loads(pub.read_bytes())['files'].items():
        check(sha(folder/key)==info['sha256'],key)
        count+=1
selected=r/final['stages']['joint_network']['revision']/'payload/selected_network.json'
original,=(Path('D:/formation-runs/relay-a3-control-20261226-01/stages/joint_network')).rglob('selected_network.json')
check(json.loads(selected.read_bytes())==json.loads(original.read_bytes()),'selection')
print(len(final['stages']),count,ref,manifest['execution_integrity']['status'])


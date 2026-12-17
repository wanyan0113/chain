"""Snapshot relevant source/data bytes without touching unrelated edits."""
from pathlib import Path
import hashlib
import json
import shutil

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'tmp/step-identity-experiment-20261217'


def freeze(label):
    OUT.mkdir(parents=True,exist_ok=True)
    snapshot=OUT/label
    snapshot.mkdir(exist_ok=False)
    areas=('task_flow','design','adapters','workflow_tools','fdna','knowledge')
    files=[p for area in areas for p in (ROOT/area).rglob('*') if p.is_file()
           and p.suffix in ('.py','.json','.ttl','.owl','.rdf')
           and '__pycache__' not in p.parts and 'generated' not in p.relative_to(ROOT/area).parts]
    files+=list((ROOT/'generated/equipment-intake-v12-repeat-20261217/native-inputs').rglob('*.json'))
    hashes={}
    for p in files:
        relative=p.relative_to(ROOT)
        dest=snapshot/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(p,dest)
        hashes[relative.as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    (OUT/(label+'-files.json')).write_text(json.dumps(hashes,indent=2),encoding='utf-8')
    print(label,len(files),flush=True)


if __name__=='__main__':
    import sys
    if sys.argv[1]=='supplement':
        files=[p for p in (ROOT/'source_data').rglob('*') if p.is_file() and p.suffix in ('.py','.json','.ttl')]
        commit=json.loads(Path('D:/formation-runs/formation-15-equipment-v12-repeat-20261217/commit.json').read_text(encoding='utf-8'))
        for task in ('T1','T5'):
            for name,expected in commit['stages']['task/'+task+'/native']['signature']['inputs']['files'].items():
                p=ROOT/name
                if hashlib.sha256(p.read_bytes()).hexdigest()!=expected:
                    raise ValueError('Input changed: '+name)
                files.append(p)
        for label in ('old','new'):
            hashes={}
            for p in files:
                dest=OUT/label/p.relative_to(ROOT)
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(p,dest)
                hashes[p.relative_to(ROOT).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
            (OUT/(label+'-supplement-files.json')).write_text(json.dumps(hashes,indent=2),encoding='utf-8')
        print('Supplemented common source_data dependencies',len(files))
    else:freeze(sys.argv[1])

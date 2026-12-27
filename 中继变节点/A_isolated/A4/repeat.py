from pathlib import Path
import sys,subprocess,hashlib,json
p=Path(__file__).resolve().parent
def execute():
    return subprocess.check_output([sys.executable,'-I','-B',str(p/'accept.py')],cwd=p)
first=execute()
second=execute()
if first!=second:
    raise ValueError('replay')
data=json.loads(first)
print(data['single_unaffected'],data['unaffected'],len(data['edges']))
data['reproduction_sha256']=hashlib.sha256(first).hexdigest()
data['sources']={f.relative_to(p).as_posix():hashlib.sha256(f.read_bytes()).hexdigest() for f in p.rglob('*.py')}
(p/'acceptance.json').write_text(json.dumps(data,indent=2),encoding='utf8')

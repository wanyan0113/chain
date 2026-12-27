from pathlib import Path
import hashlib, subprocess, tempfile, json, sys
here = Path(__file__).resolve().parent
repo = here.parents[1]
def git(*args):
    return subprocess.check_output(['git',*args],cwd=repo)
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
commit = json.loads((here/'mapping.json').read_bytes())['commit']
if git('rev-parse','HEAD').decode().strip()!=commit:
    raise ValueError('HEAD changed')
tree = git('ls-tree','-rz',commit).split(b'\0')[:-1]
def export():
    dest = Path(tempfile.mkdtemp(prefix='A3-',dir=here))
    with subprocess.Popen(['git','cat-file','--batch'],cwd=repo,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        for row in tree:
            meta,name = row.split(b'\t',1)
            mode,kind,oid = meta.split()
            if mode not in (b'100644',b'100755'):
                raise ValueError(name)
            proc.stdin.write(oid+b'\n')
            proc.stdin.flush()
            actual,kind,size = proc.stdout.readline().split()
            data = proc.stdout.read(int(size))
            if actual!=oid or proc.stdout.read(1)!=b'\n' or hashlib.sha1(b'blob '+size+b'\0'+data).hexdigest().encode()!=oid:
                raise ValueError(name)
            path=dest/name.decode()
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        proc.stdin.close()
    if proc.returncode:
        raise RuntimeError(proc.returncode)
    return dest
probe = """from pathlib import Path
import hashlib,json
print(json.dumps({p.as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path('.').rglob('*')) if p.is_file()},sort_keys=True))"""
def inventory(folder):
    return json.loads(subprocess.check_output([sys.executable,'-I','-B','-c',probe],cwd=folder))
first = export()
files = inventory(first)
with tempfile.TemporaryDirectory(dir=here) as scratch:
    second = export()
    if files!=inventory(second) or len(files)!=len(tree):
        raise ValueError('reproduction')
audit=json.loads((here/'audit.json').read_bytes())
run=Path('D:/formation-runs/pipeline-width-01-a1')
manifest=json.loads((run/audit['authority']['path']).read_bytes())
code={}
for stage in manifest['stages'].values():
    code.update(stage['signature']['inputs'].get('code',{}))
diff={k:[v,files.get(k)] for k,v in code.items() if files.get(k)!=v}
result=dict(commit=commit,tree=git('rev-parse',commit+'^{tree}').decode().strip(),
    copies=[first.name,second.name],files=files,run_code_differences=diff,
    tracked_changes_excluded=git('diff','--name-status',commit).decode().splitlines(),
    interpreter=sys.version,packages=json.loads(subprocess.check_output([sys.executable,'-m','pip','list','--format=json','--disable-pip-version-check'])),
    evidence={p.name:digest(p) for p in [here/'audit.json',here/'mapping.json',here/'audit.py',Path(__file__),repo/'generated/pipeline-four-01/A1/config.json']})
(here/'baseline.json').write_text(json.dumps(result,indent=2),encoding='utf8')
print(len(files),len(code),len(diff),first.name,second.name)

"""Lossless archive of explicitly named, finished experiment runs only."""
from pathlib import Path
import hashlib,json,shutil,zipfile

BASE=Path('D:/formation-runs').resolve()
def sha(data):return hashlib.sha256(data).hexdigest()
def archive_run(root):
    root=Path(root).resolve()
    assert root.is_relative_to(BASE) and root!=BASE and root.is_dir()
    commit=json.loads((root/'commit.json').read_bytes())
    assert commit.get('final'), 'unfinished run must not be removed'
    final=root/commit['final']['path']
    assert sha(final.read_bytes())==commit['final']['sha256']
    locks=root/'lock_owner.json'
    if locks.exists():
        assert json.loads(locks.read_bytes())['state']!='held', 'active writer'
    destination=BASE/'verified-archives';destination.mkdir(exist_ok=True)
    name='--'.join(root.relative_to(BASE).parts)+'.zip'
    target=destination/name;pending=target.with_suffix('.zip.partial')
    assert not target.exists() and not pending.exists()
    files=sorted(p for p in root.rglob('*') if p.is_file())
    assert not any(p.is_symlink() for p in root.rglob('*'))
    hashes={};total=0
    with zipfile.ZipFile(pending,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as archive:
        for p in files:
            data=p.read_bytes();relative=p.relative_to(root).as_posix()
            hashes[relative]=sha(data);total+=len(data);archive.writestr(relative,data)
    with zipfile.ZipFile(pending) as archive:
        assert set(archive.namelist())==set(hashes)
        for name,expected in hashes.items():assert sha(archive.read(name))==expected
    # Check the source again immediately before the scoped deletion.
    assert {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}==set(hashes)
    for name,expected in hashes.items():assert sha((root/name).read_bytes())==expected
    pending.rename(target)
    record=dict(source=str(root),archive=str(target),files=len(files),original_bytes=total,
        archive_bytes=target.stat().st_size,all_file_sha256=hashes,verified=True)
    target.with_suffix('.manifest.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    shutil.rmtree(root)
    print(json.dumps({k:v for k,v in record.items() if k!='all_file_sha256'},ensure_ascii=False),flush=True)
    return record

if __name__=='__main__':
    import sys
    for path in sys.argv[1:]:archive_run(path)

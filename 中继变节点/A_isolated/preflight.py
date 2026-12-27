from pathlib import Path
import csv, hashlib, subprocess, json
root = Path(__file__).resolve().parent
review = next(root.parent.glob('P8_*v1.0'))
def read(name):
    with (review / name).open(encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))
devices = {row['physical_id']: row for row in read('设备身份核对.csv')}
messages = read('规划消息与能力边核对.csv')
services = {}
internal = []
seen = {}
for row in messages:
    key = row['review_key']
    if key in seen and seen[key] != row:
        raise ValueError(key)
    seen[key] = row
for key, row in seen.items():
    path = row['physical_path'].split(' / ')
    start, end = map(int, row['window_ms'][1:-1].split(','))
    if row['category'] == 'internal':
        if len(path) != 2 or path[0] != path[1] or start != end:
            raise ValueError(key)
        internal.append(row['task'])
        continue
    if row['category'] != 'relay' or len(path) != 3 or start >= end:
        raise ValueError(key)
    device = devices[path[1]]
    if device['has_forwarding_role'] != 'True' or row['model_consumption'] != 'approved_assumption':
        raise ValueError(key)
    services.setdefault(path[1], []).append(key)
if len({r['task'] for r in messages}) != 15 or len(seen) != 30 or sorted(internal) != ['T23', 'T9']:
    raise ValueError('scope')
def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()
result = dict(commit=subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip(),
              adapter=digest(Path(__file__)), inputs={p.name:digest(p) for p in review.glob('*.csv')},
              internal=internal, forwarding=services)
print(len(services), sum(map(len,services.values())))
(root/'mapping.json').write_text(json.dumps(result,indent=2),encoding='utf8')

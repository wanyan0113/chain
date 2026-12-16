from pathlib import Path
import json,hashlib
OUT=Path(__file__).resolve().parent
BASE=OUT.parent/'案例准备_20261216'
large=BASE/'十五任务六十装备'
p=OUT/'inspection_results.json';d=json.loads(p.read_text(encoding='utf-8'))
d['large']['known_fixture_loss']='allowed_routes alone does not represent control links; interface identities are absent from original contract; original local_handoffs count is 0, not an observed lost record'
routes=json.loads((large/'input/allowed_routes.json').read_text(encoding='utf-8'))
d['large']['same_equipment_route_rows']=sum(x['from_endpoint']['physical_uid']==x['to_endpoint']['physical_uid'] for x in routes)
d['large']['same_equipment_nonempty_route_rows']=sum(x['from_endpoint']['physical_uid']==x['to_endpoint']['physical_uid'] and bool(x['allowed_paths']) for x in routes)
scene=json.loads((large/'reference-only/original-inputs/T1/scene.json').read_text(encoding='utf-8'))
d['large']['T1_capacity_resources']=len(scene['policies']['multi_role_capacity']['resources'])
d['large']['T1_capacity_rules']=len(scene['policies']['multi_role_capacity']['rules'])
d['large']['T1_resource_groups']=len(scene['resource_groups'])
p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
tests=dict(command=".\\.venv\\Scripts\\python.exe -B -m unittest tests.test_flat_native_input tests.test_physical_candidates tests.test_physical_chains -v",tests_run=32,seconds=108.283,failures=0,errors=0,status='OK',scope='existing development regression tests; synthetic HTTP, OWL, property matching, direct connection, resource semantics; not formal 15-task execution',not_a_performance_measurement=True)
(OUT/'regression_results.json').write_text(json.dumps(tests,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
inventory=json.loads((OUT/'source_inventory.json').read_text(encoding='utf-8'))
root=OUT.parents[1]
assert all(hashlib.sha256((root/n).read_bytes()).hexdigest()==h for n,h in inventory['hashes'].items())
manifest=json.loads((BASE/'file_hashes.json').read_text(encoding='utf-8'))
assert all(hashlib.sha256((BASE/n).read_bytes()).hexdigest()==h for n,h in manifest.items())
print(json.dumps({'production_files_unchanged':len(inventory['hashes']),'case_files_unchanged':len(manifest),'large_counts':{k:v for k,v in d['large'].items() if 'same_equipment' in k or k.startswith('T1_')}},ensure_ascii=False))

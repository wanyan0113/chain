"""Read-only communication intake inventory; no inference or route synthesis."""
from pathlib import Path
from collections import Counter
import json,hashlib
OUT=Path(__file__).resolve().parent
BASE=OUT.parent/'案例准备_20261216'
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
results=[]
for case in (BASE/'三任务十五装备',BASE/'十五任务六十装备'):
    original=case/'reference-only/original-inputs'
    paths=[original] if (original/'scene.json').exists() else sorted(p for p in original.iterdir() if p.is_dir())
    rows=[]
    for path in paths:
        scene=read(path/'scene.json');cfg=read(path/'config.json')['execution'];mapping=read(path/'mapping.json')
        artifacts={a['id']:a for a in scene['artifacts']}
        routes=cfg['routing']['routes'];kinds=Counter();via_lengths=Counter();same_uid=0
        for route in routes:
            if not route['paths']:kinds['empty_paths']+=1
            if artifacts[route['from']]['attributes']['physical_id']==artifacts[route['to']]['attributes']['physical_id']:same_uid+=1
            for p in route['paths']:
                via_lengths[str(len(p['via']))]+=1
                kinds['relayed_path' if p['via'] else 'direct_or_internal_path']+=1
        controls=Counter(str(l.get('controls')) for l in scene['links'])
        communication=Counter(str(l.get('communicates')) for l in scene['links'])
        rows.append(dict(tasks=[t['id'] for t in scene['tasks']],source=str(path.relative_to(BASE)),
            links=len(scene['links']),control_values=dict(controls),communication_values=dict(communication),
            route_rows=len(routes),route_kinds=dict(kinds),same_equipment_rows=same_uid,via_lengths=dict(via_lengths),
            relay_metrics=len(cfg['relay_metrics']),local_handoffs_present='local_handoffs' in cfg,
            local_handoffs=len(cfg.get('local_handoffs',[])),routing_policy={k:v for k,v in cfg['routing'].items() if k!='routes'},
            declared_routes_only=cfg.get('declared_routes_only'),communication_model=mapping.get('communication_model'),
            stable_interface_identity='not declared in this source protocol',
            relay_source_members=[a['id'] for a in scene['artifacts'] if a['attributes'].get('source_role')=='C']))
    results.append(dict(case=case.name,source_batches=len(rows),rows=rows,
        route_rows=sum(r['route_rows'] for r in rows),links=sum(r['links'] for r in rows),
        relay_metric_rows=sum(r['relay_metrics'] for r in rows),empty_route_rows=sum(r['route_kinds'].get('empty_paths',0) for r in rows),
        same_equipment_route_rows=sum(r['same_equipment_rows'] for r in rows)))
manifest=read(BASE/'file_hashes.json')
assert all(hashlib.sha256((BASE/n).read_bytes()).hexdigest()==h for n,h in manifest.items())
output=dict(phase='B2',status='inventory_complete_design_in_progress',date='2026-12-17',cases=results,
    production_communication_changed=False,formal_pipeline='not_run',frozen_case_files_unchanged=len(manifest))
(OUT/'通信输入盘点.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
for r in results:print(json.dumps({k:v for k,v in r.items() if k!='rows'},ensure_ascii=False))

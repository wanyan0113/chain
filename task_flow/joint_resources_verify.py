"""Independent selected-network audit for the existing reservation protocol.

Native verifiers already reconstruct each chain's reservation rows. This module
recounts their union at interval boundaries, without calling search/resource
helpers or converting them to optional multi-role work or quota records.
"""
from collections import defaultdict
from fdna.formation_source import require


def audit_legacy_resources(chosen,scene):
    require('multi_role_capacity' not in scene.get('policies',{}),'legacy audit cannot replace multi-role audit')
    artifacts={a['id']:a for a in scene['artifacts']}
    rows=defaultdict(list);conflicts=[];checked=0
    for chain in chosen:
        require(chain['resource_feasibility']=='passed','selected chain lacks verified reservation timing')
        for row in chain['plan']['resource_usage']:
            require(row['artifact'] in artifacts,'unknown reserved artifact')
            require(row['end_s']>=row['start_s'] and row['capacity']>=0 and row['inventory']>=0,'invalid reservation interval')
            rows[row['artifact']].append(row)
    def inspect(kind,identifier,aliases,declaration):
        nonlocal checked
        checked+=1
        uses=[row for alias in aliases for row in rows[alias]]
        # Half-open intervals: an ending reservation releases capacity before
        # another reservation starts at the same instant, including zero length.
        times=sorted({row['start_s'] for row in uses if row['start_s']<row['end_s']})
        if any(sum(row['capacity'] for row in uses if row['start_s']<=t<row['end_s'])>declaration['capacity'] for t in times):
            conflicts.append(dict(code=kind+'CAPACITY',resource=identifier))
        if declaration.get('consumable',False) and sum(row['inventory'] for row in uses)>declaration['inventory']:
            conflicts.append(dict(code=kind+'INVENTORY',resource=identifier))
    for alias,declaration in artifacts.items():inspect('',alias,[alias],declaration)
    for group in scene.get('resource_groups',[]):inspect('GROUP_',group['id'],group['artifacts'],group)
    physical=scene.get('policies',{}).get('physical_resource_mode')
    require(physical in (None,'shared_equipment_v1'),'unsupported physical resource mode')
    if physical=='shared_equipment_v1':
        owners=defaultdict(list)
        for alias,a in artifacts.items():
            uid=a['attributes'].get('physical_id');require(isinstance(uid,str) and uid.strip(),'physical resource identity missing')
            owners[uid].append(alias)
        for uid,aliases in owners.items():
            declaration=artifacts[aliases[0]]
            require(all(all(artifacts[a][k]==declaration[k] for k in ('capacity','inventory','consumable','cooldown_s')) for a in aliases),
                'physical aliases disagree on resource declaration')
            inspect('PHYSICAL_',uid,aliases,declaration)
    selected={c['task']:c for c in chosen}
    for d in scene.get('dependencies',[]):
        if d['before'] in selected and d['after'] in selected and selected[d['after']]['start_s']<selected[d['before']]['end_s']+d['gap_s']:
            conflicts.append(dict(code='PRECEDENCE',**d))
    return dict(format_version='formation-reservation-capacity-audit-1.0',resource_model='existing_reservations',
        method='independent interval-boundary recount of verified reservations',feasible=not conflicts,
        checked_units=checked,conflicts=conflicts)

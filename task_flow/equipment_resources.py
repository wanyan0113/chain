"""Semantic group selectors and native capacity identities for protocol 1.2.

Only references are compiled. Resource IDs, amounts, rules and policy versions
remain source declarations; no new accounting model is introduced.
"""
from copy import deepcopy
from .contracts import require

ACTIVITY_CODES = {'insight': 'R', 'coordination': 'D', 'manifestation': 'A'}


def validate_groups(groups, equipment_ids):
    require(isinstance(groups, list), 'resource groups must be a list')
    seen = set()
    for group in groups:
        require(isinstance(group, dict) and set(group) == {'id', 'capacity', 'members'},
                'resource group requires id, capacity and semantic members')
        require(isinstance(group['id'], str) and group['id'].strip() and group['id'] not in seen,
                'duplicate or empty resource group identity')
        seen.add(group['id'])
        require(type(group['capacity']) is int and group['capacity'] > 0, 'invalid group capacity')
        require(isinstance(group['members'], list) and group['members'], 'empty resource group selectors')
        for selector in group['members']:
            require(isinstance(selector, dict) and {'physical_id'} <= set(selector) <= {'physical_id', 'scope'},
                    'resource selector must use physical identity and optional scope')
            require(selector['physical_id'] in equipment_ids, 'resource group references unknown equipment')
            require('scope' not in selector or isinstance(selector['scope'], str) and selector['scope'].strip(),
                    'invalid resource selector scope')


def prepare(scene, members, service_ids):
    validate_groups(scene['resource_groups'], {b['physical_id'] for b in members.values()})
    groups = []
    for group in scene['resource_groups']:
        names = []
        for selector in group['members']:
            matches = [n for n, b in members.items() if b['physical_id'] == selector['physical_id']
                       and ('scope' not in selector or b['scope'] == selector['scope'])]
            require(matches, 'resource selector has no proven member')
            require(not set(names).intersection(matches), 'overlapping resource group selectors')
            names.extend(matches)
        groups.append(dict(id=group['id'], capacity=group['capacity'], artifacts=names))
    policies = deepcopy(scene['policies'])
    if 'multi_role_capacity' in policies:
        model = policies['multi_role_capacity']
        require(set(model) == {'format_version', 'occupancy_policy', 'resources', 'rules'},
                'equipment capacity policy must omit generated role_codes')
        model['role_codes'] = {n: 'C' if n in service_ids else ACTIVITY_CODES[b['scope']]
                               for n, b in members.items()}
    contexts = []
    for row in scene.get('contexts', []):
        selector = row['artifact']
        require(isinstance(selector, dict) and {'physical_id'} <= set(selector) <= {'physical_id', 'scope'},
                'task context requires semantic equipment selector')
        matches = [n for n, b in members.items() if b['physical_id'] == selector['physical_id']
                   and ('scope' not in selector or b['scope'] == selector['scope'])]
        # A known equipment record may have no proven activity/service member
        # (e.g. historical disabled placeholders). Retain its source record;
        # report non-applicability in the independent audit, never grant a role.
        contexts.extend(dict(deepcopy(row), artifact=n) for n in matches)
    return groups, policies, contexts


def verify(source, scene, members, service_ids):
    """Independent source scan; never call prepare or its selector resolution."""
    expected_groups = []
    for group in source['resource_groups']:
        names = []
        for selector in group['members']:
            selected = []
            for artifact in scene['artifacts']:
                name = artifact['id']
                binding = members[name]
                if binding['physical_id'] != selector['physical_id']:
                    continue
                if 'scope' in selector and binding['scope'] != selector['scope']:
                    continue
                selected.append(name)
            require(selected and not set(selected).intersection(names), 'invalid independently checked group selector')
            names.extend(selected)
        expected_groups.append(dict(id=group['id'], capacity=group['capacity'], artifacts=names))
    require(scene['resource_groups'] == expected_groups, 'independent resource group allocation mismatch')
    expected_contexts = []
    tasks = {t['id'] for t in scene['tasks']}
    not_applicable = []
    for index, row in enumerate(source.get('contexts', [])):
        if row['task'] not in tasks:
            continue
        count = len(expected_contexts)
        for artifact in scene['artifacts']:
            binding = members[artifact['id']]
            selector = row['artifact']
            if binding['physical_id'] == selector['physical_id'] and (
                    'scope' not in selector or binding['scope'] == selector['scope']):
                expected_contexts.append(dict(deepcopy(row), artifact=artifact['id']))
        if len(expected_contexts) == count:
            not_applicable.append(dict(input_index=index, reason='no_proven_member_for_context_selector'))
    require(scene.get('contexts', []) == expected_contexts, 'independent task context allocation mismatch')
    policies = deepcopy(source['policies'])
    if 'multi_role_capacity' in policies:
        model = policies['multi_role_capacity']
        require(set(model) == {'format_version', 'occupancy_policy', 'resources', 'rules'},
                'source capacity policy must not contain member codes')
        codes = {}
        for artifact in scene['artifacts']:
            name = artifact['id']
            if name in service_ids:
                code = 'C'
            else:
                role = members[name]['scope']
                code = {'insight': 'R', 'coordination': 'D', 'manifestation': 'A'}[role]
                require(artifact['role'] == role, 'capacity role does not match proven activity member')
            codes[name] = code
        model['role_codes'] = codes
    policies.update(physical_resource_mode='shared_equipment_v1', role_capability_projection='physical_evidence_v1',
                    reuse_identity_scope='component')
    require(scene['policies'] == policies, 'independent capacity identity, quota or rule mismatch')
    return dict(status='passed', groups=len(expected_groups), capacity='multi_role_capacity' in policies,
                not_applicable_contexts=not_applicable,
                method='independent source group and artifact scan; native resource policy unchanged')

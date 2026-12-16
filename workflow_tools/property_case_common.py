"""Development comparison helpers, outside production planning paths."""
from copy import deepcopy
from pathlib import Path

from design.knowledge import read_knowledge_json
from task_flow.contracts import require
from task_flow.physical_scoped_migration import chain_records, component_owners, normalize


def read(path):
    return read_knowledge_json(Path(path).read_text(encoding='utf-8-sig'))


def load_source(directory):
    directory = Path(directory).resolve()
    source = {name: read(directory / (name + '.json')) for name in ('scene', 'mapping', 'config')}
    source['jobs'] = []
    for job in read(directory / 'jobs.json')['jobs']:
        paths = [(directory / job[key]).resolve() for key in ('catalog_file', 'request_file')]
        require(all(p.is_relative_to(directory) for p in paths), '任务文件不得逃出输入目录')
        source['jobs'].append(dict(task_id=job['task_id'], catalog=read(paths[0]), request=read(paths[1])))
    source['format_version'] = 'physical-migration-intake-1.0'
    return source


def replace_ids(value, names):
    if isinstance(value, str): return names.get(value, value)
    if isinstance(value, list): return [replace_ids(v, names) for v in value]
    if isinstance(value, dict): return {names.get(k, k): replace_ids(v, names) for k, v in value.items()}
    return value


def compare_communication(new, old):
    a, b = chain_records(new), chain_records(old)
    owners = component_owners(new); mismatches = []
    for key in sorted(set(a) & set(b)):
        left, right = new['candidates'][a[key]['candidate_id']], old['candidates'][b[key]['candidate_id']]
        for field in ('messages', 'chosen_routes'):
            if normalize(left['execution'][field], owners) != right['execution'][field]: mismatches.append(dict(chain=key, field=field))
        if normalize(left['plan']['connections'], owners) != right['plan']['connections']: mismatches.append(dict(chain=key, field='connections'))
    return dict(compared_chains=len(set(a) & set(b)), mismatches=mismatches, same_communication=not mismatches and set(a) == set(b))


def reference_named_team(team, aliases):
    result = deepcopy(team)
    for row in result['input_snapshot']['scene']['artifacts']:
        row['attributes']['source_component_id'] = aliases[row['id']]['original_id']
    return result

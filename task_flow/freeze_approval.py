"""Closed, reviewed qualification for this local candidate. Rules remain external data."""
import hashlib
import json
from pathlib import Path


CONTRACT = Path(__file__).with_name('frozen_inputs.json')
ROOT = CONTRACT.parents[1]
CONTRACT_SHA256 = '05bccd9e1e53379c34588740edcbbf429479e70ca8de23c0432dacd8fef37c0f'


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def contract():
    raw = CONTRACT.read_bytes()
    if fingerprint(raw) != CONTRACT_SHA256:
        raise ValueError('candidate contract identity differs')
    return json.loads(raw.decode('utf8'))


def external_identity(item):
    path = Path(item['absolute_path'])
    if (not path.is_absolute() or path.resolve(strict=True).as_posix()!=item['absolute_path']
            or path.resolve().is_relative_to(ROOT.resolve()) or not path.is_file()):
        raise ValueError('approved external rule location differs')
    raw = path.read_bytes()
    if fingerprint(raw) != item['sha256']:
        raise ValueError('approved external rule bytes differ')
    return dict(item)


def select(config):
    """Bind only a declared case; unknown cases keep the original approval boundary."""
    entries = contract()['bindings']
    declared = config.get('rules', '')  # partial definition callers; preflight requires a rule
    if type(declared) is not str:
        raise ValueError('invalid rule selector')
    for key, spec in entries.items():
        local = ROOT/spec['logical_rule']
        same_case = (config.get('input_scope') == spec['scope'] or
                     config.get('inputs') == spec['input_directory'] or
                     config.get('scenario') == spec['scenario'])
        path = Path(declared)
        matches = declared in (spec['logical_rule'], spec['absolute_path'])
        if same_case or matches or (ROOT/path).resolve()==local.resolve():
            if not matches or not same_case or any(config[k]!=spec[j] for k,j in (
                    ('input_scope','scope'),('inputs','input_directory'),('scenario','scenario'))):
                raise ValueError('external rule contract does not match this request')
            if sorted(config['tasks'])!=sorted(spec['tasks']):
                raise ValueError('external rule requires the approved task set')
            return key
    if Path(declared).is_absolute():
        raise ValueError('unapproved external rule')
    return None


def binding(approval_id, installed, supported):
    policy = contract()
    if installed!=policy['dependencies'] or supported!=policy['dependencies']:
        raise ValueError('candidate dependency pin differs')
    identity = dict(contract_sha256=CONTRACT_SHA256, rule=None)
    if approval_id is not None:
        if approval_id not in policy['bindings']:
            raise ValueError('unrecognized rule approval')
        identity['rule'] = external_identity(policy['bindings'][approval_id])
    return identity


def file_key(file, root, binding):
    """An explicit external namespace keeps this one approved file out of ROOT lookups."""
    lock = binding['freeze']['rule']
    if lock is not None and file == Path(lock['absolute_path']):
        external_identity(lock)
        return 'external-rule:' + lock['sha256']
    return file.resolve().relative_to(root).as_posix()

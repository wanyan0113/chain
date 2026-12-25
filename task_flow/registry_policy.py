"""Run-scoped structural validation contract shared by the controller and score workers."""
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from importlib.metadata import version
from pathlib import Path

from .primary_registry_check import PRIMARY_SHA256, SUPPORTED

POLICY = 's2-v4-structure-1'
DEFAULT = 'development'
ROOT = Path(__file__).resolve().parents[1]
_ACTIVE = ContextVar('metric_validation_scope', default=None)
ROLES = ('generation', 'verification')
RULES = ('team_evaluation.primary.schema.json', 'team_evaluation.execution.schema.json',
         'team_evaluation.v1.schema.json', 'team_evaluation.schema.json')


def mode_of(config):
    value = config.get('mode', DEFAULT)
    if type(value) is not str or value not in ('development', 'production'):
        raise ValueError('unknown validation mode; expected development or production')
    return value


def dependency_versions():
    return {key: version(key) for key in sorted(SUPPORTED)}


def for_config(config):
    from .freeze_approval import select
    return identity(mode_of(config),select(config))


def renewed(binding):
    return identity(binding['mode'],binding.get('approval_id'))


def identity(mode, approval_id=None):
    mode_of({'mode': mode})
    # Runtime publication uses the exact bytes, even if a normalized rule is eligible.
    files = ['task_flow/' + name for name in RULES] + [
        'task_flow/' + name + '.py' for name in
        ('registry_policy', 'primary_registry_check', 'team_evaluation', 'team_optimization',
         'team_optimization_verify', 'primary_standby')
    ] + ['workflow_tools/' + name + '.py' for name in
         ('formation_native', 'run_formation_analysis', 'formation_pipeline', 'formation_runtime')]
    from . import freeze_approval
    files += ['task_flow/freeze_approval.py', 'task_flow/frozen_inputs.json']
    actual = dependency_versions()
    lock = freeze_approval.binding(approval_id, actual, SUPPORTED)
    core = dict(mode=mode, policy=POLICY, required=dict(SUPPORTED), installed=actual,
                approval_id=approval_id, freeze=lock,
                whitelist=PRIMARY_SHA256, normalization='raw-crlf-to-lf-only-v1',
                files={key:hashlib.sha256((ROOT/key).read_bytes()).hexdigest() for key in files})
    body=json.dumps(core,sort_keys=True,separators=(',',':')).encode('utf8')
    return dict(core, policy_identity=hashlib.sha256(body).hexdigest())


def require_same(old, current):
    if not old:
        raise ValueError('Run has no verifiable validation policy; use a fresh Run')
    for key in ('mode', 'policy', 'installed', 'required', 'files', 'policy_identity'):
        if old.get(key) != current.get(key):
            raise ValueError('validation policy mismatch: ' + key)
    if old != current:
        raise ValueError('validation identity differs')


def check_resume(directory, binding):
    authority = directory/'commit.json'
    if authority.is_file():
        current = json.loads(authority.read_bytes())
        require_same(current.get('experiment_definition',{}).get('validation'), binding)


def authorize_score(output, mode, supplied):
    mode_of({'mode':mode})
    # output = Run/stages/task/<target>/score/<revision>/payload
    out = Path(output).resolve()
    if supplied is None:
        if mode != DEFAULT or any((p/'commit.json').is_file() for p in out.parents):
            raise ValueError('managed score requires a controller policy')
        return identity(mode)
    if out.name != 'payload':
        raise ValueError('score policy identity differs')
    directory=out.parents[5]
    if out.parent.parent.name!='score' or out.parents[4].name!='stages' or out.parents[3].name!='task':
        raise ValueError('score output not bound to a task revision')
    authority=json.loads((directory/'commit.json').read_bytes())
    intended=authority['experiment_definition']['validation']
    binding=identity(mode,intended.get('approval_id'))
    if supplied!=binding['policy_identity']:
        raise ValueError('score policy identity differs')
    require_same(intended,binding)
    return binding


@contextmanager
def invocation(binding, role, events):
    if role not in ROLES or len(events) != ROLES.index(role):
        raise ValueError('registry validation order changed')
    require_same(binding,renewed(binding))
    token=_ACTIVE.set((binding,role,events))
    try:
        yield
        if len(events)!=ROLES.index(role)+1:
            raise ValueError('missing independent registry check: '+role)
    finally:
        _ACTIVE.reset(token)


def active_mode():
    current=_ACTIVE.get()
    return DEFAULT if current is None else current[0]['mode']


def record(path, raw, normalized, branch, reason):
    current=_ACTIVE.get()
    if current is None:
        return
    binding,role,events=current
    digest=hashlib.sha256(raw).hexdigest()
    if binding['files']['task_flow/'+path.name]!=digest:
        raise ValueError('rule bytes changed since preflight')
    events.append(dict(call=role, mode=binding['mode'], policy_identity=binding['policy_identity'],
                       rule=path.name, raw_sha256=digest, eligibility_sha256=normalized,
                       validator=branch, reason=reason))


def check_events(binding, events):
    if not isinstance(events,list) or len(events)!=2:
        raise ValueError('incomplete scoring validation evidence')
    for phase,entry in zip(ROLES, events):
        rule=entry['rule']
        if rule not in RULES or entry['call']!=phase or entry['mode']!=binding['mode'] or entry['policy_identity']!=binding['policy_identity']:
            raise ValueError('inconsistent scoring validation evidence')
        raw=(ROOT/'task_flow'/rule).read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        normalized=hashlib.sha256(raw.replace(b'\r\n',b'\n')).hexdigest()
        if digest!=entry['raw_sha256'] or digest!=binding['files']['task_flow/'+rule] or normalized!=entry['eligibility_sha256']:
            raise ValueError('rule identity mismatch')
        if entry['validator']=='full-primary':
            if (binding['mode']!='production' or rule!=RULES[0] or normalized!=PRIMARY_SHA256
                    or entry['reason']!='eligible' or binding['installed']!=binding['required']):
                raise ValueError('invalid fast-path claim')
        elif entry['validator']!='legacy' or entry['reason'] not in ('development','legacy-mode','unapproved-rule','dependency','special-input','diagnostic'):
            raise ValueError('unknown fallback or invalid validation claim')
        elif (binding['mode']=='development')!=(entry['reason']=='development'):
            raise ValueError('development routing differs')
    return all(e['validator']=='full-primary' for e in events)

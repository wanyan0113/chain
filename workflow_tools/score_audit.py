"""Opt-in, private audit workspace. The controller owns the approved input bindings."""
from hashlib import sha256
import math
from pathlib import Path
import tempfile
from time import monotonic

from fdna.formation_source import parse, file_hash, require
from fdna.workflow_common import dumps
from .formation_runtime import atomic_json, run_lock, ProcessStateUncertain
from .score_audit_job import AuditJob, supervise


def fingerprint(value):
    return sha256(dumps(value, compact=True).encode('utf8')).hexdigest()


def measure_scoring(generate, verify):
    """Observe the two real calls without repeating or substituting either."""
    start = monotonic()
    result = generate()
    boundary = monotonic()
    verification = verify(result)
    return result, verification, dict(generation=[start,boundary],
                                      verification=[boundary,monotonic()])


def plan(config, inputs, limits):
    """inputs comes from the approved native reports, never the scored outputs."""
    tasks = list(config['tasks'])
    require(tasks and all(type(t) is str and t for t in tasks) and
            len(set(tasks)) == len(tasks) and set(tasks) == set(inputs), 'audit coverage differs')
    require(set(limits) == {'attempts', 'seconds', 'memory_bytes'} and
            all(type(n) is int and n > 0 for n in limits.values()) and
            limits['attempts'] >= len(tasks), 'invalid audit limits')
    for item in inputs.values():
        require(set(item) == {'revision', 'sha256'} and item['revision'] and
                len(item['sha256']) == 64 and bytes.fromhex(item['sha256']).hex() == item['sha256'],
                'invalid native identity')
    worker = Path(__file__).with_name('score_audit_worker.py')
    return dict(version='score-audit-1.1', config_hash=fingerprint(config),
                scoring_hashes={p.name:file_hash(p) for p in sorted(
                    (worker.parents[1]/'task_flow').glob('*.py'))},
                inputs={t: dict(inputs[t]) for t in tasks}, limits=dict(limits),
                worker_hash=file_hash(worker))


def first_difference(expected, actual, path=''):
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(expected.keys() | actual.keys()):
            here = path+'/'+key.replace('~','~0').replace('/','~1')
            if key not in expected or key not in actual:
                return here
            diff = first_difference(expected[key], actual[key], here)
            if diff:
                return diff
    elif isinstance(expected, list) and isinstance(actual, list) and len(expected)==len(actual):
        for index, (left, right) in enumerate(zip(expected, actual)):
            diff = first_difference(left, right, path+'/'+str(index))
            if diff:
                return diff
    elif expected != actual or isinstance(expected, bool) != isinstance(actual, bool):
        return path or '/'


def diagnostics_ok(events, start):
    if not isinstance(events, dict) or set(events) != {'generation','verification'}:
        return False
    last = 0
    for name in ('generation','verification'):
        span = events[name]
        if not isinstance(span, list) or len(span)!=2 or not all(
                type(t) in (int,float) and math.isfinite(t) for t in span):
            return False
        if not last <= span[0] <= span[1] <= start:
            return False
        last = span[1]
    return True


def initialize(directory, contract):
    """Create once. Never recreate a lost ledger during resume."""
    root = Path(directory)
    root.mkdir()
    job = AuditJob(contract['limits']['memory_bytes'])
    job.close()
    atomic_json(root/'ledger.json', dict(contract=contract, attempts=[], reservation=None))


def replay(root, contract, task, source, official, events):
    """One writer, serial extra jobs. Caller provides already accepted business objects."""
    root = Path(root).resolve()
    with run_lock(root):
        ledger = root/'ledger.json'
        book = parse(ledger.read_bytes())
        require(book['contract']==contract and task in contract['inputs'], 'audit identity changed')
        if book['reservation'] is not None:
            raise ProcessStateUncertain('unsettled audit reservation; inspect tree before restart')
        rows = book['attempts']
        require(all(row['active_processes']==0 and row['seconds'] >= 0 and
                    math.isfinite(row['seconds']) for row in rows), 'unknown prior consumption')
        previous = [r for r in rows if r['task']==task]
        require(not previous or previous[-1]['status']=='incomplete', 'settled audit is immutable')
        limits = contract['limits']
        remaining = limits['seconds'] - sum(r['seconds'] for r in rows)
        binding = contract['inputs'][task]
        blob = Path(source).read_bytes()
        require(sha256(blob).hexdigest()==binding['sha256'], 'native input changed')
        worker = Path(__file__).with_name('score_audit_worker.py')
        require(file_hash(worker)==contract['worker_hash'] and
                {p.name:file_hash(p) for p in sorted((worker.parents[1]/'task_flow').glob('*.py'))}
                == contract['scoring_hashes'],
                'worker changed')
        require(set(official)=={'registry','raw_metrics','evaluation'} and
                all(isinstance(v,dict) and v for v in official.values()),'missing business evidence')
        if len(rows)>=limits['attempts'] or remaining<=0:
            return dict(task=task,status='incomplete',reason='budget_exhausted')
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            work = Path(tmp)
            (work/'input.json').write_bytes(blob)
            del blob
            row = dict(task=task, binding=binding, attempt=len(rows)+1, reserved_seconds=remaining,
                       official_hash=fingerprint(official), events=events)
            book['reservation'] = row
            atomic_json(ledger, book)
            try:
                row.update(supervise(work, remaining, limits['memory_bytes']))
            except ProcessStateUncertain:
                raise
            except Exception as exc:
                # No reliable end timestamp. Keep the reservation across re-entry.
                raise ProcessStateUncertain('unsettled audit costs') from exc
            complete = row['reason']=='completed'
            if row['reason']=='completed' and not row['peak_bytes']:
                row['reason']='missing_peak'
            row['event_hash']=fingerprint(events)
            row['S-11_reason']='invalid diagnostic intervals' if not diagnostics_ok(events,row['start']) else row['reason']
            row['S-11'] = 'passed' if (diagnostics_ok(events,row['start']) and
                                       row['peak_bytes'] and complete) else 'incomplete'
            row['S-12'] = 'incomplete'
            if complete:
                try:
                    actual = parse((work/'result.json').read_bytes())
                    row['replay_hash'] = fingerprint(actual)
                    row['difference'] = first_difference(official, actual)
                    row['S-12'] = 'failed' if row['difference'] else 'passed'
                except (ValueError,OSError,TypeError) as exc:
                    row['reason'] = 'result unavailable: '+str(exc)
            row['status'] = 'failed' if row['S-12']=='failed' else (
                'passed' if row['S-11']==row['S-12']=='passed' else 'incomplete')
            rows.append(row)
            book['reservation'] = None
            atomic_json(ledger, book)
            return row


def delivery(root, contract, business):
    """Return an audit gate only. Final authority remains with the controller."""
    book = parse((Path(root)/'ledger.json').read_bytes())
    require(book['contract']==contract, 'audit contract changed')
    rows = book['attempts']
    latest = {r['task']:r for r in rows}
    required = contract['inputs']
    limits = contract['limits']
    if any(r['S-12']=='failed' for r in rows):
        status, business = 'failed','review_required'
    elif business != 'passed':
        status = 'blocked'
    elif (book['reservation'] is not None or set(latest)!=set(required)
          or any(r['attempt']!=i or r['task'] not in required or r['active_processes']!=0
                 or not 0 <= r['seconds'] == r['end']-r['start'] or not math.isfinite(r['seconds'])
                 or r['reserved_seconds'] != limits['seconds']-sum(q['seconds'] for q in rows[:i-1])
                 for i,r in enumerate(rows,1))
          or len(rows)>limits['attempts'] or sum(r['seconds'] for r in rows)>limits['seconds']
          or any(r['binding']!=required[t] or r['S-11']!='passed' or r['S-12']!='passed'
                 or r['status']!='passed' or r['active_processes']!=0 or r['reason']!='completed'
                 or not 0 < (r['peak_bytes'] or 0) <= limits['memory_bytes']
                 or r['event_hash']!=fingerprint(r['events']) or r['difference'] is not None
                 or not r.get('replay_hash') or not r.get('official_hash')
                 or not diagnostics_ok(r['events'],r['start']) for t,r in latest.items())):
        status = 'incomplete'
    else:
        status = 'passed'
    return dict(business=business, audit=status, eligible=status=='passed')

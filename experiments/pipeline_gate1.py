"""Gate-one synthetic scheduler probe. Not a production controller entry point.

Only probe/ stages are accepted. Uses existing stage revisions, publications,
atomic authority and Job supervision contracts; never loads formation inputs.
"""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import get_ident
from time import perf_counter
from uuid import uuid4

from fdna.formation_source import parse, file_hash, require
from fdna.formation_publication import verify
from workflow_tools.formation_runtime import Runtime, run_lock, atomic_json, ProcessStateUncertain, BlockedError


class CommitUncertain(ProcessStateUncertain):
    """Distinct reason; reuse the existing conservative durable-lock boundary."""


@dataclass(frozen=True)
class Spec:
    name: str
    task_index: int
    kind: str
    parents: tuple
    action: object
    inputs: object
    supervised: bool = False

    @property
    def priority(self):
        return (0 if self.kind == 'score' else 1, self.task_index, self.name)


class PipelineProbe:
    """Main-thread lifecycle owner with three execution slots/recovery credits."""
    def __init__(self, root, *, resume=False, sample_memory=None, memory_floor=1,
                 before_accept=None, before_admit=None, after_confirm=None, read_authority=None):
        self.runtime = Runtime(root, 'synthetic-pipeline-gate1', resume=resume)
        self.main_thread = get_ident()
        self.sample_memory = sample_memory or (lambda: 2**63)
        self.memory_floor = memory_floor
        self.before_accept = before_accept or (lambda *_: None)
        self.before_admit = before_admit or (lambda *_: None)
        self.after_confirm = after_confirm or (lambda *_: None)
        self.read_authority = read_authority or (lambda: parse(self.runtime.authority.read_bytes()))
        self.entries = {}; self.events = []; self.errors = []; self.barrier = False
        self.ready_seen = {}; self.memory_paused = False
        self.started = perf_counter()
        self.invocation_id = uuid4().hex
        self.lock_acquired = False

    def _main(self):
        require(get_ident() == self.main_thread, 'authority lifecycle must run on main thread')

    def counts(self):
        states = [e['state'] for e in self.entries.values()]
        return dict(executing=sum(s in ('running', 'process_uncertain') for s in states),
                    buffered=sum(s in ('returned', 'accepting') for s in states),
                    credits=sum(s in ('prepared', 'running', 'returned', 'accepting', 'process_uncertain', 'commit_uncertain') for s in states))

    def event(self, kind, entry=None, **details):
        self._main(); counts = self.counts()
        require(counts['executing'] <= 3 and counts['buffered'] <= 3 and counts['credits'] <= 3, 'probe capacity exceeded')
        spec = entry['spec'] if entry else None
        row = dict(sequence=len(self.events), event=kind, utc=datetime.now(timezone.utc).isoformat(),
                   offset_seconds=perf_counter()-self.started, thread_id=get_ident(), **counts, **details)
        if spec:
            row.update(stage=spec.name, task_index=spec.task_index, stage_type=spec.kind,
                       revision_id=entry.get('revision_id'), ready_sequence=self.ready_seen.get(spec.name),
                       parent_commit_id=deepcopy(entry.get('parents', {})))
            if kind in ('committed','reused_verified'):
                pointer=self.runtime.used[spec.name]
                row['commit_id']=dict(run_id=self.runtime.commit['run_id'],parent_stage=spec.name,
                    parent_revision=pointer['revision'],parent_publication_sha256=pointer['publication_sha256'])
        self.events.append(row)

    def _parents(self, spec):
        return {n: dict(run_id=self.runtime.commit['run_id'], parent_stage=n,
                        parent_revision=self.runtime.used[n]['revision'],
                        parent_publication_sha256=self.runtime.used[n]['publication_sha256']) for n in spec.parents}

    def _closed(self, entry):
        if not entry['spec'].supervised:
            return True  # Declared no-child synthetic action, not an OS proof.
        journals = list(entry['path'].rglob('*.process.json'))
        return bool(journals) and all((j := parse(p.read_bytes())).get('state') == 'quiescent'
                                     and j.get('active_processes') == 0 for p in journals)

    def _execute(self, entry):
        # Workers have no Runtime lifecycle or authority callback.
        required, warnings = entry['spec'].action(entry['path'])
        owned_required = tuple(required)
        hashes = {}
        for relative in owned_required:
            p = (entry['path']/relative).resolve()
            require(p.is_relative_to(entry['path'].resolve()), 'probe receipt escapes revision')
            hashes[relative] = file_hash(p)
        for relative in self._expected_required(entry,dict(required=owned_required)):
            hashes[relative]=file_hash(entry['path']/relative)
        return dict(required=owned_required, warnings=deepcopy(warnings), hashes=hashes)

    def _expected_required(self,entry,receipt):
        # Runtime adds root-level command supervision journals after action.
        # Match that exact ordered augmentation, not arbitrary extra files.
        required=list(receipt['required'])
        for relative in list(required):
            if relative.endswith('.log') and Path(relative).name==relative:
                journal=entry['path']/(relative[:-4]+'.process.json')
                if journal.exists():required.append(journal.name)
        return required

    def _throw(self, entry, error):
        try:
            entry['lifecycle'].throw(error)
        except BaseException:
            pass  # Original error remains recorded by the probe and Runtime.

    def _fail(self, entry, error, *, uncertain=False, commit=False):
        self._main(); self.barrier = True
        entry['state'] = 'commit_uncertain' if commit else 'process_uncertain' if uncertain else 'failed'
        self.errors.append((entry['spec'], error))
        self.event('commit_uncertain' if commit else 'process_uncertain' if uncertain else 'failed', entry,
                   error_type=type(error).__name__, error=str(error))

    def _admit(self, spec, pool):
        self._main(); self.before_admit(self, spec)
        require(not self.barrier, 'admission after failure barrier')
        require(all(p in self.runtime.used for p in spec.parents), 'uncommitted parent')
        owner = parse((self.runtime.root/'lock_owner.json').read_bytes())
        entry = dict(spec=spec, state='prepared', parents=self._parents(spec), owner_token=owner['token'])
        self.entries[spec.name] = entry
        lifecycle = self.runtime._stage_steps(spec.name, spec.parents, spec.inputs)
        entry['lifecycle'] = lifecycle
        try:
            entry['path'] = next(lifecycle)
        except StopIteration as reused:
            entry['path'] = reused.value; entry['revision_id'] = reused.value.relative_to(self.runtime.root).as_posix()
            entry['state'] = 'committed'; self.event('reused_verified', entry); return None
        except BaseException as exc:
            self._fail(entry, exc); return None
        entry['revision_id'] = entry['path'].relative_to(self.runtime.root).as_posix()
        entry['state'] = 'running'; self.event('admitted', entry, admission_decision='start')
        return pool.submit(self._execute, entry)

    def _ready(self, specs):
        ready = sorted((s for s in specs if s.name not in self.entries and all(p in self.runtime.used for p in s.parents)), key=lambda s:s.priority)
        for spec in ready:
            if spec.name not in self.ready_seen:
                self.ready_seen[spec.name] = len(self.ready_seen); self.event('ready', dict(spec=spec))
        return ready

    def _reconcile(self, entry, receipt, old, exception):
        """Confirm authority; do not infer success from a revision directory."""
        self._main()
        try:
            actual = self.read_authority()
            owner = parse((self.runtime.root/'lock_owner.json').read_bytes())
            require(owner['token'] == entry['owner_token'] and owner['state'] == 'held', 'writer ownership changed')
            if actual == old:
                require(self.runtime.commit == old, 'authority reverted after reported commit')
                self.event('not_committed_confirmed', entry)
                return False
            pointer = actual['stages'].get(entry['spec'].name)
            require(pointer is not None and pointer['revision'] == entry['revision_id'], 'unexpected authority pointer')
            expected = deepcopy(old); expected['stages'][entry['spec'].name] = pointer; expected['final'] = None
            require(actual == expected, 'unrelated authority state changed')
            acceptance = parse((entry['path']/'acceptance.json').read_bytes())
            publication = file_hash(entry['path']/'publication_manifest.json')
            require(pointer['publication_sha256'] == publication and acceptance['run_id'] == old['run_id'], 'release/run differs')
            require(pointer['required'] == self._expected_required(entry,receipt) and pointer['warnings'] == receipt['warnings'], 'output commitment differs')
            require(pointer['status'] == ('completed_with_warnings' if receipt['warnings'] else 'completed'), 'unexpected commitment status')
            require(all(acceptance[k] == pointer[k] for k in ('required','warnings','status')), 'acceptance differs from commitment')
            require(acceptance['signature'] == pointer['signature'] and entry['spec'].inputs() == pointer['signature']['inputs'], 'signature differs')
            require(pointer['signature']['parents'] == {n: dict(revision=p['parent_revision'], publication_sha256=p['parent_publication_sha256'])
                                                       for n, p in entry['parents'].items()}, 'parent signature differs')
            for parent, binding in entry['parents'].items():
                p = actual['stages'].get(parent, {})
                require(p.get('revision') == binding['parent_revision'] and p.get('publication_sha256') == binding['parent_publication_sha256'], 'parent authority changed')
            verify(entry['path'], ['acceptance.json', *receipt['required']])
            self.runtime.commit = actual; self.runtime.used[entry['spec'].name] = pointer
            if exception != 'normal_return':
                try:
                    diagnostic_path=self.runtime.root/'probe_diagnostics'/entry['spec'].name/entry['path'].name/'probe_commit_reconciled.json'
                    diagnostic_path.parent.mkdir(parents=True,exist_ok=True)
                    atomic_json(diagnostic_path, dict(reason=str(exception), authority_confirmed=True))
                except OSError as diagnostic:
                    self.event('diagnostic_write_failed_after_commit', entry, error=str(diagnostic))
            self.event('authority_commit_confirmed' if exception == 'normal_return' else 'committed_confirmed_after_error', entry)
            return True
        except BaseException as exc:
            raise CommitUncertain('commit result cannot be confirmed: '+str(exc)) from exc

    def _accept(self, entry):
        self._main(); entry['state'] = 'accepting'; self.event('accepting', entry)
        old = deepcopy(self.runtime.commit); receipt = entry['receipt']
        try:
            self.before_accept(self, entry)
            require(self._closed(entry), 'child tree not quiescent at acceptance')
            require(all(file_hash(entry['path']/n) == h for n, h in receipt['hashes'].items()), 'payload changed after handoff')
            # Exactly this parent release must still be active, not just present on disk.
            require(self._parents(entry['spec']) == entry['parents'], 'parent identity changed after admission')
            try:
                require(self.read_authority()==old,'authority differs before commit')
            except BaseException as unknown:
                raise CommitUncertain('authority cannot be confirmed before commit: '+str(unknown)) from unknown
            try:
                entry['lifecycle'].send((list(receipt['required']), receipt['warnings']))
            except StopIteration:
                pass
            else:
                raise RuntimeError('stage lifecycle did not complete')
            # Even a normally returned commit is checked against durable authority.
            require(self._reconcile(entry, receipt, old, 'normal_return'), 'normal commit missing from authority')
        except CommitUncertain as exc:
            self._throw(entry, exc)
            self._fail(entry, exc, commit=True); return
        except BaseException as exc:
            try:
                if self._reconcile(entry, receipt, old, exc):
                    entry['state'] = 'committed'; self.event('committed', entry)
                    return
            except CommitUncertain as uncertain:
                self._throw(entry, uncertain)
                self._fail(entry, uncertain, commit=True); return
            self._throw(entry, exc); self._fail(entry, exc); return
        entry['state'] = 'committed'; self.event('committed', entry)
        try:
            self.after_confirm(self, entry)
        except BaseException as exc:
            self.event('diagnostic_write_failed_after_commit', entry, error=str(exc))

    def _run_locked(self, specs):
        active = {}; receipts = []
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix='gate1-probe') as pool:
            while True:
                # Finish one receipt, then allow replenishment: no full-batch barrier.
                if receipts:
                    receipts.sort(key=lambda e: e['spec'].priority)
                    entry = receipts.pop(0)
                    if any(isinstance(error, ProcessStateUncertain) for _, error in self.errors):
                        self._throw(entry, BlockedError('uncertainty barrier'))
                        entry['state'] = 'blocked'; self.event('blocked_after_uncertainty', entry)
                    else:
                        self._accept(entry)
                ready = self._ready(specs)
                while ready and not self.barrier and self.counts()['credits'] < 3:
                    sample = self.sample_memory()
                    self.event('memory_sample', admission_decision='allow' if sample >= self.memory_floor else 'pause',
                               available_physical_bytes=sample, sample_kind='probe_provider',
                               active_tasks=[e['spec'].name for e in self.entries.values() if e['state'] in ('running','process_uncertain')])
                    if sample < self.memory_floor:
                        if not self.memory_paused:self.event('admission_paused_memory')
                        self.memory_paused = True
                        if not active and not receipts:
                            self.errors.append((ready[0], BlockedError('memory admission blocked while idle'))); self.barrier = True
                        break
                    if self.memory_paused:self.event('admission_resumed_memory')
                    self.memory_paused = False
                    spec = ready.pop(0); future = self._admit(spec, pool)
                    if future is not None:active[future] = self.entries[spec.name]
                    else:ready = self._ready(specs)
                if receipts:
                    continue
                if not active:
                    if not self.barrier and len(self.entries) < len(specs):
                        newly_ready = any(s.name not in self.entries and all(p in self.runtime.used for p in s.parents) for s in specs)
                        if newly_ready:continue
                        self.errors.append((next(s for s in specs if s.name not in self.entries), BlockedError('unresolved dependency'))); self.barrier = True
                    break
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in sorted(done, key=lambda f: active[f]['spec'].priority):
                    entry = active.pop(future)
                    try:
                        receipt = future.result()
                        if not self._closed(entry):raise ProcessStateUncertain('worker returned without quiescent child evidence')
                    except BaseException as exc:
                        uncertain = isinstance(exc, ProcessStateUncertain) or not self._closed(entry)
                        if uncertain and not isinstance(exc, ProcessStateUncertain):exc = ProcessStateUncertain(str(exc))
                        self._throw(entry, exc); self._fail(entry, exc, uncertain=uncertain)
                    else:
                        entry['receipt'] = receipt; entry['state'] = 'returned'; receipts.append(entry)
                        self.event('returned_quiescent', entry)
        for spec in specs:
            if spec.name not in self.entries:
                self.entries[spec.name] = dict(spec=spec, state='blocked' if any(p not in self.runtime.used for p in spec.parents) else 'cancelled')
                self.event('not_started', self.entries[spec.name], decision=self.entries[spec.name]['state'])
        if self.errors:
            self.errors.sort(key=lambda pair: (0 if isinstance(pair[1], ProcessStateUncertain) else 1, pair[0].task_index, pair[0].priority))
            raise self.errors[0][1]
        self.runtime.finish([s.name for s in specs], dict(scope='synthetic_pipeline_gate1_only', performance_claimed=False))
        return [self.runtime.used[s.name]['revision'] for s in sorted(specs, key=lambda s: (s.task_index, 0 if s.kind=='native' else 1))]

    def run(self, specs):
        self._main(); require(specs and len({s.name for s in specs}) == len(specs), 'unique probe stages required')
        require(all(s.name.startswith('probe/') and s.kind in ('native','score') for s in specs), 'only synthetic probe stages allowed')
        require(all(all(part not in ('','..','.') for part in s.name.split('/')) for s in specs), 'unsafe probe stage path')
        require(all(p in {s.name for s in specs} for s in specs for p in s.parents), 'unknown probe dependency')
        try:
            with run_lock(self.runtime.root):
                self.lock_acquired = True
                return self._run_locked(specs)
        finally:
            try:
                record=dict(invocation_id=self.invocation_id,scope='synthetic_gate1_only',lock_acquired=self.lock_acquired,
                    counts_scope='this_probe_invocation_only',events=self.events,
                    states={n:e['state'] for n,e in self.entries.items()}, counts=self.counts(),
                    errors=[dict(stage=s.name,type=type(e).__name__,message=str(e)) for s,e in self.errors])
                atomic_json(self.runtime.root/('probe_events-'+self.invocation_id+'.json'), record)
                atomic_json(self.runtime.root/'probe_events.json', record)
            except OSError as diagnostic:
                self.event('probe_journal_write_failed', error=str(diagnostic))


def replay_events(events):
    """Independent event consumer: infer slot/credit changes and parent gates."""
    state={};committed={};samples=[];admissions=[];executing=buffered=credits=0
    for sequence,row in enumerate(events):
        require(row['sequence']==sequence,'event sequence gap')
        kind=row['event'];name=row.get('stage');previous=state.get(name)
        if kind=='memory_sample':samples.append(row)
        elif kind=='admitted':
            require(previous is None,'revision admitted twice')
            require(samples and samples[-1]['admission_decision']=='allow','admission without current memory permission')
            require(not admissions or samples[-1]['sequence']>admissions[-1],'reused memory sample')
            for parent,binding in row['parent_commit_id'].items():
                require(parent in committed and committed[parent]==binding,'score admitted before exact parent commit')
            require(not any(e['event'] in ('failed','process_uncertain','commit_uncertain') for e in events[:sequence]),'admission after failure barrier')
            state[name]='running';admissions.append(sequence)
        elif kind=='returned_quiescent':
            require(previous=='running','return without active action');state[name]='buffered'
        elif kind=='accepting':
            require(previous=='buffered','acceptance without quiescent receipt')
        elif kind in ('committed','reused_verified'):
            require(previous=='buffered' or kind=='reused_verified','commit without receipt')
            require(row['commit_id']['parent_revision']==row['revision_id'],'commit identity differs from revision')
            state[name]='committed';committed[name]=row['commit_id']
        elif kind=='failed':state[name]='failed'
        elif kind=='blocked_after_uncertainty':state[name]='blocked'
        elif kind=='process_uncertain':state[name]='process_uncertain'
        elif kind=='commit_uncertain':state[name]='commit_uncertain'
        elif kind=='not_started':state[name]=row['decision']
        executing=sum(s in ('running','process_uncertain') for s in state.values())
        buffered=sum(s=='buffered' for s in state.values())
        credits=sum(s in ('running','buffered','process_uncertain','commit_uncertain') for s in state.values())
        require((executing,buffered,credits)==(row['executing'],row['buffered'],row['credits']),'event counter disagrees with transitions')
        require(executing<=3 and buffered<=3 and credits<=3,'replayed capacity exceeded')
    return dict(admissions=len(admissions),committed=committed,counts=dict(executing=executing,buffered=buffered,credits=credits))

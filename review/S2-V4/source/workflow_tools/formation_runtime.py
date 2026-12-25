"""Serial same-run stage revisions and one authoritative atomic commit record.

Local trusted single-user deployment. Byte hashes, no logical canonical hashes,
cross-run reuse or automatic stale-process takeover. Crash-uncertain locks block.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import socket
import sys
import uuid
from time import perf_counter

from fdna.formation_source import parse, file_hash, require, within
from fdna.formation_publication import publish, verify
from fdna.workflow_common import dumps

VERSION='formation-stage-acceptance-1.0'


class BlockedError(ValueError):
    """A missing input/policy/approval, distinct from execution/audit failure."""


class ProcessStateUncertain(RuntimeError):
    """Do not release the durable writer identity after uncertain child cleanup."""


def now():
    return datetime.now(timezone.utc).isoformat()


def process_created(handle=None):
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.GetCurrentProcess.restype=wintypes.HANDLE
        kernel.GetProcessTimes.argtypes=[wintypes.HANDLE,*([ctypes.POINTER(wintypes.FILETIME)]*4)]
        times=[wintypes.FILETIME() for _ in range(4)]
        require(kernel.GetProcessTimes(handle or kernel.GetCurrentProcess(),*(ctypes.byref(v) for v in times)),
                'cannot determine writer process creation time')
        return dict(representation='Windows FILETIME',value=(times[0].dwHighDateTime<<32)|times[0].dwLowDateTime)
    # First production deployment is Windows. Other systems get a distinct
    # invocation identity; no PID-based takeover is attempted on any platform.
    return dict(representation='not_supported_on_this_platform',value=None)


def atomic_json(path, value):
    path=Path(path);tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    with tmp.open('x',encoding='utf-8',newline='\n') as stream:
        stream.write(dumps(value));stream.flush();os.fsync(stream.fileno())
    # Failed replacement leaves the old authority intact and the temp for diagnosis.
    os.replace(tmp,path)


def validate_released_owner(owner):
    """A released flag alone is not a valid writer identity."""
    require(isinstance(owner,dict),'invalid writer identity')
    require(owner.get('state')=='released' and owner.get('host')==socket.gethostname(),'writer host or release state differs')
    token=owner.get('token')
    require(isinstance(token,str) and len(token)==32 and all(c in '0123456789abcdef' for c in token),'invalid writer token')
    require(type(owner.get('pid')) is int and owner['pid']>0,'invalid writer PID')
    require(all(isinstance(owner.get(k),str) and owner[k] for k in ('acquired','released')),'missing writer lifecycle times')
    created=owner.get('process_created')
    require(isinstance(created,dict),'missing writer creation identity')
    if os.name=='nt':
        require(created.get('representation')=='Windows FILETIME' and type(created.get('value')) is int and created['value']>0,
            'missing Windows process creation identity')


@contextmanager
def run_lock(root):
    root=Path(root);path=root/'writer.lock'
    with path.open('a+b') as stream:
        stream.seek(0,2)
        if stream.tell()==0:stream.write(b' ');stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('run already locked by another writer') from exc
        metadata=root/'lock_owner.json'
        token=uuid.uuid4().hex
        try:
            if metadata.exists():
                old=parse(metadata.read_bytes())
                require(isinstance(old,dict) and old.get('state')=='released',
                    'crash-uncertain owner/child process state; automatic lock takeover is unsupported; retain evidence and inspect processes')
                validate_released_owner(old)
            for journal in (root/'stages').rglob('*.process.json'):
                child=parse(journal.read_bytes())
                require(isinstance(child,dict) and child.get('state')=='quiescent' and child.get('active_processes')==0,
                    'child process journal is uncertain; refuse writer takeover: '+str(journal))
            owner=dict(token=token,host=socket.gethostname(),pid=os.getpid(),
                process_created=process_created(),acquired=now(),process_identity='OS exclusive lock plus this invocation UUID',state='held')
            atomic_json(metadata,owner)
            uncertain=False
            try:yield
            except (KeyboardInterrupt,SystemExit,ProcessStateUncertain):
                uncertain=True
                atomic_json(metadata,dict(owner,state='uncertain',reason='interrupted; child process state requires inspection'))
                raise
            finally:
                # Called only after synchronous stage calls have returned.
                current=parse(metadata.read_bytes())
                require(current['token']==token,'lock ownership changed')
                if not uncertain:atomic_json(metadata,dict(owner,state='released',released=now()))
        finally:
            stream.seek(0)
            if os.name=='nt':
                msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


class Runtime:
    def __init__(self,root,experiment_id,*,resume=False):
        self.root=Path(root).resolve()
        require(resume == self.root.exists(),'use a new run directory, or explicit --resume for an existing run')
        if not resume:self.root.mkdir(parents=True)
        self.experiment_id=experiment_id
        self.authority=self.root/'commit.json'
        if self.authority.exists():
            self.commit=parse(self.authority.read_bytes())
            require(self.commit['experiment_id']==experiment_id,'experiment identity changed')
        else:
            self.commit=dict(format_version='formation-run-commit-1.0',experiment_id=experiment_id,
                run_id=uuid.uuid4().hex,stages={},final=None)
        self.used={};self.plan=[];self.input_checks={}
        self.timing_started=perf_counter();self.preflight_seconds=0.0;self.timing_events=[]
        self.timing_path=self.root/('timing-'+uuid.uuid4().hex+'.json')
        self.timing_write_errors=[]

    def timing_summary(self):
        from .formation_timing import summarize_stages
        return dict(summarize_stages(self.timing_events,elapsed_seconds=perf_counter()-self.timing_started,
            preflight_seconds=self.preflight_seconds),run_id=self.commit['run_id'],experiment_id=self.experiment_id,
            invocation_id=self.timing_path.stem,observed_at_utc=now(),observation_write_errors=list(self.timing_write_errors))

    def stage(self,name,dependencies,inputs,action):
        start=perf_counter();self._stage_mode='not_started';status='failed'
        try:
            result=self._stage(name,dependencies,inputs,action)
            status='completed';return result
        finally:
            end=perf_counter()
            self.timing_events.append(dict(stage=name,mode=self._stage_mode,status=status,
                revision=self.used[name]['revision'] if status=='completed' else None,
                wall_seconds=end-start,start_offset_seconds=start-self.timing_started,end_offset_seconds=end-self.timing_started))
            try:atomic_json(self.timing_path,self.timing_summary())
            except OSError as exc:
                # A diagnostic write must not mask a stage failure or undo a
                # successfully committed publication. Final authority keeps the
                # in-memory observations and records this diagnostic failure.
                self.timing_write_errors.append(dict(error_type=type(exc).__name__,error=str(exc)))
                print('Timing observation write failed: '+str(exc),file=sys.stderr,flush=True)

    def _stage(self,name,dependencies,inputs,action):
        lifecycle=self._stage_steps(name,dependencies,inputs)
        try:revision=next(lifecycle)
        except StopIteration as complete:return complete.value
        try:outputs=action(revision)
        except BaseException as exc:
            lifecycle.throw(exc)
            raise
        try:lifecycle.send(outputs)
        except StopIteration as complete:return complete.value
        raise RuntimeError('stage lifecycle did not finish')

    def stage_batch(self,specs,*,max_workers=2):
        """Independent actions run concurrently; only this caller publishes state.

        Batches are deliberately limited to three and committed in supplied order.
        Every child has drained before an error can release the outer run lock.
        """
        from concurrent.futures import ThreadPoolExecutor,wait
        require(type(max_workers) is int and max_workers in (1,2,3),'supported task workers are 1, 2 or 3')
        require(0<len(specs)<=max_workers,'batch exceeds configured workers')
        names=[s[0] for s in specs]
        require(len(names)==len(set(names)) and all(not set(s[1])&set(names) for s in specs),'batch stages must be independent')
        opened=[];results=[None]*len(specs);errors=[]
        def record(entry,status):
            end=perf_counter();name=entry['name']
            event=dict(stage=name,mode=entry['mode'],status=status,
                revision=self.used[name]['revision'] if status=='completed' else None,
                wall_seconds=end-entry['started'],start_offset_seconds=entry['started']-self.timing_started,
                end_offset_seconds=end-self.timing_started,parallel_batch=list(names))
            if 'action_started' in entry:
                event.update(action_start_offset_seconds=entry['action_started']-self.timing_started,
                    action_end_offset_seconds=entry['action_finished']-self.timing_started,
                    action_wall_seconds=entry['action_finished']-entry['action_started'])
            self.timing_events.append(event);entry['recorded']=True
            try:atomic_json(self.timing_path,self.timing_summary())
            except OSError as exc:self.timing_write_errors.append(dict(error_type=type(exc).__name__,error=str(exc)))
        def action(entry):
            entry['action_started']=perf_counter()
            try:return entry['action'](entry['revision'])
            finally:entry['action_finished']=perf_counter()
        try:
            for i,(name,deps,inputs,fn) in enumerate(specs):
                entry=dict(index=i,name=name,started=perf_counter(),mode='not_started',action=fn,recorded=False)
                opened.append(entry);self._stage_mode='not_started'
                lifecycle=self._stage_steps(name,deps,inputs);entry['lifecycle']=lifecycle
                try:entry['revision']=next(lifecycle)
                except StopIteration as complete:
                    entry['mode']=self._stage_mode;results[i]=complete.value;record(entry,'completed')
                else:entry['mode']=self._stage_mode
            pending=[e for e in opened if not e['recorded']]
            with ThreadPoolExecutor(max_workers=max_workers,thread_name_prefix='formation-action') as pool:
                futures=[pool.submit(action,e) for e in pending]
                wait(futures)
                for entry,future in zip(pending,futures):
                    lifecycle=entry['lifecycle']
                    try:outputs=future.result()
                    except BaseException as exc:
                        try:lifecycle.throw(exc)
                        except BaseException as recorded:errors.append(recorded)
                        record(entry,'failed');continue
                    try:lifecycle.send(outputs)
                    except StopIteration as complete:
                        results[entry['index']]=complete.value;record(entry,'completed')
                    except BaseException as exc:errors.append(exc);record(entry,'failed')
                    else:raise RuntimeError('batch stage lifecycle did not finish')
            if errors:
                raise next((e for e in errors if isinstance(e,ProcessStateUncertain)),errors[0])
            return results
        except BaseException as exc:
            for entry in opened:
                if not entry['recorded']:
                    try:entry['lifecycle'].throw(exc)
                    except BaseException:pass
                    record(entry,'failed')
            raise

    def _stage_steps(self,name,dependencies,inputs):
        """Prepare/yield/validate/publish lifecycle, always driven by one writer."""
        require(all(d in self.used for d in dependencies),'unpublished parent stage')
        def check_parents():
            for d in dependencies:
                pointer=self.used[d];parent=within(self.root,pointer['revision'])
                require(file_hash(parent/'publication_manifest.json')==pointer['publication_sha256'],'parent release changed: '+d)
                verify(parent,['acceptance.json',*pointer['required']])
        check_parents()
        self.input_checks[name]=inputs
        self.plan.append(dict(stage=name,parents=list(dependencies)))
        signature=dict(acceptance_version=VERSION,inputs=inputs(),parents={d:{k:self.used[d][k] for k in
            ('revision','publication_sha256')} for d in dependencies})
        old=self.commit['stages'].get(name)
        if old and old['signature']==signature:
            directory=within(self.root,old['revision'])
            try:
                require(file_hash(directory/'publication_manifest.json')==old['publication_sha256'],'stage release changed')
                verify(directory,['acceptance.json',*old['required']])
                acceptance=parse((directory/'acceptance.json').read_bytes())
                require(acceptance['format_version']==VERSION and acceptance['signature']==signature
                    and acceptance['status']==old['status'] and acceptance['warnings']==old['warnings']
                    and acceptance['required']==old['required']
                    and acceptance['status'] in ('completed','completed_with_warnings'),'stage acceptance differs')
            except (ValueError,OSError,KeyError):pass
            else:
                self.used[name]=old
                self._stage_mode='reused'
                print('Reused '+name,flush=True)
                return directory
        stage_root=self.root/'stages'/name
        self._stage_mode='executed'
        stage_root.mkdir(parents=True,exist_ok=True)
        numbers=[int(p.name[1:]) for p in stage_root.iterdir() if p.is_dir() and p.name.startswith('r') and p.name[1:].isdigit()]
        revision=stage_root/('r%04d'%(max(numbers,default=0)+1));revision.mkdir()
        started=now()
        action_started=perf_counter()
        record=dict(stage=name,run_id=self.commit['run_id'],revision=revision.relative_to(self.root).as_posix(),
            signature=signature,started=started,attempt_kind='recovery_retry' if numbers else 'initial',
            retry_of_revision=old['revision'] if old else (str((stage_root/('r%04d'%max(numbers))).relative_to(self.root)) if numbers else None),
            execution_type='report_only' if name=='final_report' else 'verification_only' if name=='input_preflight' else 'generation')
        # Any invalidated parent is removed from active authority before work starts.
        if old:
            atomic_json(revision/'invalidation.json',dict(previous=old,reason='dependencies_or_release_changed'))
        invalid={name}
        while True:
            more={n for n,row in self.commit['stages'].items() if set(row['signature']['parents'])&invalid}
            if more<=invalid:break
            invalid.update(more)
        for n in invalid:self.commit['stages'].pop(n,None)
        self.commit['final']=None
        atomic_json(self.authority,self.commit)
        atomic_json(self.root/'progress.json',dict(record,status='running',non_final=True))
        try:
            required,warnings=yield revision
            required=list(required)
            for artifact_path in list(required):
                if artifact_path.endswith('.log') and Path(artifact_path).name==artifact_path:
                    journal=revision/(artifact_path[:-4]+'.process.json')
                    if journal.exists():
                        child=parse(journal.read_bytes())
                        require(child['state']=='quiescent' and child['active_processes']==0,'child job not quiescent')
                        required.append(journal.name)
            check_parents()
            require(inputs()==signature['inputs'],'stage inputs changed during execution')
            require(all(w.get('decision')=='allowed' for w in warnings),'unapproved structured warning')
            status='completed_with_warnings' if warnings else 'completed'
            acceptance=dict(record,format_version=VERSION,status=status,finished=now(),warnings=warnings,
                elapsed_seconds=perf_counter()-action_started,
                required=required,checks='stage-specific semantic gates completed before return',
                limits='Local trusted account; byte integrity is not authenticated provenance. No cross-run reuse.')
            atomic_json(revision/'acceptance.json',acceptance)
            publication=publish(revision,['acceptance.json',*required],additional=['invalidation.json'] if old else [])
            require(inputs()==signature['inputs'],'stage dependencies changed before commit')
            pointer=dict(revision=record['revision'],publication_sha256=publication,signature=signature,
                required=required,status=status,warnings=warnings)
            new=dict(self.commit,stages=dict(self.commit['stages'],**{name:pointer}),final=None)
            atomic_json(self.authority,new);self.commit=new;self.used[name]=pointer
            print('Published '+name,flush=True)
            return revision
        except BaseException as exc:
            state='blocked' if isinstance(exc,BlockedError) else 'failed'
            atomic_json(revision/'failure.json',dict(record,status=state,finished=now(),error_type=type(exc).__name__,error=str(exc)))
            atomic_json(self.root/'progress.json',dict(record,status=state,non_final=True,error=str(exc),
                execution_integrity=dict(status=state,required_stages_complete=False,blockers=[dict(stage=name,error=str(exc))])))
            raise

    def finish(self,required_stages,conclusion):
        require(set(required_stages)==set(self.used),'required stage coverage incomplete')
        for name,row in self.used.items():
            require(self.input_checks[name]()==row['signature']['inputs'],'final input/dependency snapshot changed: '+name)
            directory=within(self.root,row['revision'])
            require(file_hash(directory/'publication_manifest.json')==row['publication_sha256'],'final stage release changed')
            verify(directory,['acceptance.json',*row['required']])
        audit={}
        validation=self.commit.get('experiment_definition',{}).get('validation')
        if validation is not None:
            from task_flow.registry_policy import identity, require_same, check_events
            require_same(validation,identity(validation['mode']))
            persisted=parse(self.authority.read_bytes())
            require(persisted==self.commit and persisted['stages']==self.used,'authority changed at final validation')
            pre=self.root/self.used['input_preflight']['revision']/'payload'
            require_same(parse((pre/'validation_policy.json').read_bytes()),validation)
            require_same(parse((pre/'preflight.json').read_bytes())['validation'],validation)
            require(parse((pre/'effective_config.json').read_bytes())['mode']==validation['mode'],'effective mode changed')
            routed={}
            for key,item in self.used.items():
                require_same(item['signature']['inputs']['validation'],validation)
                if key.endswith('/score'):
                    require('registry_dispatch.json' in item['required'],'dispatch missing from signed outputs')
                    evidence=parse((within(self.root,item['revision'])/'registry_dispatch.json').read_bytes())
                    require_same(evidence['identity'],validation)
                    check_events(validation,evidence['checks'])
                    routed[key]=evidence['checks']
            expected={'task/'+t+'/score' for t in self.commit['experiment_definition']['tasks']}
            require(set(routed)==expected,'incomplete scoring evidence')
            audit=dict(validation=validation,registry_routes=routed,
                       target_covered=all(check_events(validation,e) for e in routed.values()))
        warnings=[dict(stage=n,**w) for n,r in self.used.items() for w in r['warnings']]
        result=dict(format_version='formation-run-manifest-1.0',run_id=self.commit['run_id'],
            stages=self.used,plan=self.plan,timing=self.timing_summary(),execution_integrity=dict(status='completed_with_warnings' if warnings else 'completed',
                required_stages_complete=True,evidence_verified=True,blockers=[],warnings=warnings),research_conclusion=conclusion,**audit)
        # Immutable final revisions; only commit.json makes one authoritative.
        target=self.root/('run_manifest-'+uuid.uuid4().hex+'.json');atomic_json(target,result)
        new=dict(self.commit,final=dict(path=target.name,sha256=file_hash(target)))
        atomic_json(self.authority,new);self.commit=new
        return result

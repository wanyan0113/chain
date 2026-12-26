"""Production native/score pipeline; calculation and authority remain separate.

This module does not import experimental probes or expose fault injection.
Only task action scheduling is changed; the controller owns joint/downstream
stages and final Run publication.
"""
from pathlib import Path
from threading import current_thread,main_thread
from time import perf_counter
import json,os,re
from fdna.formation_source import parse,require,file_hash
from workflow_tools.formation_process import available_physical_memory
from workflow_tools.formation_runtime import atomic_json,ProcessStateUncertain,BlockedError
from workflow_tools.formation_pipeline_state import DEFAULT_PIPELINE_WORKERS, PipelineLifecycle,StageSpec,replay_events


class _TaskRuntime:
    """Delegate lifecycle to actual Runtime; task scheduling cannot finalize Run."""
    def __init__(self,runtime):self._runtime=runtime
    def __getattr__(self,key):return getattr(self._runtime,key)
    @property
    def commit(self):return self._runtime.commit
    @commit.setter
    def commit(self,value):self._runtime.commit=value
    def finish(self,required,conclusion):
        require(all(s in self._runtime.used for s in required),'pipeline task coverage incomplete')
        # Actual controller finishes only after joint selection and requested
        # downstream stages. This is an internal task-queue completion barrier.


class _CommittedParent:
    def __init__(self):self.path=None
    def bind(self,path):
        path=Path(path)
        require(self.path is None or self.path==path,'score parent rebound within invocation')
        self.path=path
    def __truediv__(self,other):
        require(self.path is not None,'score used an unpublished parent')
        return self.path/other


class TaskPipeline(PipelineLifecycle):
    def __init__(self,runtime,memory_floor,parents,*,workers=DEFAULT_PIPELINE_WORKERS):
        super().__init__(_TaskRuntime(runtime),sample_memory=available_physical_memory,memory_floor=memory_floor,
            before_admit=self._bind_parent,workers=workers)
        self.parents=parents;self.stage_starts={};self.recorded=set();self.event_io_seconds=0.
        self.event_path=runtime.root/('pipeline-events-'+self.invocation_id+'.jsonl')
        self.stream=self.event_path.open('x',encoding='utf-8',newline='\n')
        self.event_error=None

    def _bind_parent(self,_,spec):
        self.stage_starts[spec.name]=perf_counter()
        if spec.kind=='score':
            parent=spec.parents[0];pointer=self.runtime.used[parent]
            self.parents[spec.name].bind(self.runtime.root/pointer['revision'])

    def _execute(self,entry):
        entry['action_started']=perf_counter()
        try:return super()._execute(entry)
        finally:entry['action_finished']=perf_counter()

    def event(self,kind,entry=None,**details):
        super().event(kind,entry,**details)
        if kind=='memory_sample':self.events[-1]['sample_kind']='GlobalMemoryStatusEx/current_physical_memory'
        begin=perf_counter()
        if self.event_error is None:
            try:
                self._persist_last_event()
            except OSError as exc:
                self.event_error=str(exc)
                raise ProcessStateUncertain('pipeline event persistence failed: '+str(exc)) from exc
            finally:self.event_io_seconds+=perf_counter()-begin
        if kind in ('committed','reused_verified','failed','process_uncertain','commit_uncertain','blocked_after_uncertainty') and entry and entry['spec'].name not in self.recorded:
            name=entry['spec'].name
            if name not in self.stage_starts:return
            end=perf_counter();start=self.stage_starts[name];success=kind in ('committed','reused_verified')
            row=dict(stage=name,mode='reused' if kind=='reused_verified' else 'executed',status='completed' if success else 'failed',
                revision=self.runtime.used[name]['revision'] if success else None,wall_seconds=end-start,
                start_offset_seconds=start-self.runtime.timing_started,end_offset_seconds=end-self.runtime.timing_started,
                scheduler='pipeline_v1')
            if 'action_started' in entry:
                row.update(action_start_offset_seconds=entry['action_started']-self.runtime.timing_started,
                    action_end_offset_seconds=entry['action_finished']-self.runtime.timing_started,
                    action_wall_seconds=entry['action_finished']-entry['action_started'])
            self.runtime.timing_events.append(row);self.recorded.add(name)
            try:atomic_json(self.runtime.timing_path,self.runtime.timing_summary())
            except OSError as exc:self.runtime.timing_write_errors.append(dict(error_type=type(exc).__name__,error=str(exc)))

    def _persist_last_event(self):
        self.stream.write(json.dumps(self.events[-1],ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n')
        self.stream.flush();os.fsync(self.stream.fileno())

    def close(self):
        self.stream.close()
        replay=replay_events(self.events,workers=self.workers)
        durable_replay='not_claimed_incomplete_log'
        if self.event_error is None:
            durable=[parse(line) for line in self.event_path.read_text(encoding='utf-8').splitlines()]
            require(durable==self.events,'persisted scheduling events differ')
            replay_events(durable,workers=self.workers);durable_replay='passed'
        summary_path=self.runtime.root/('pipeline-summary-'+self.invocation_id+'.json')
        atomic_json(summary_path,dict(
            scope='formation_task_pipeline_v1',workers=self.workers,events_file=self.event_path.name,event_io_seconds=self.event_io_seconds,
            event_replay=durable_replay,memory_event_replay='passed',replay=replay,counts=self.counts(),
            states={n:e['state'] for n,e in self.entries.items()},
            event_persistence_error=self.event_error,
            errors=[dict(stage=s.name,type=type(e).__name__,message=str(e)) for s,e in self.errors]))
        return self.event_path,summary_path

    def abort_open_lifecycles(self,reason):
        # _run_locked's executor context has waited for every submitted worker.
        # A prepared stage whose admission event failed never started a child.
        for entry in self.entries.values():
            if entry['state'] in ('prepared','running','returned','accepting'):
                if 'action_started' in entry and not self._closed(entry):
                    self._throw(entry,ProcessStateUncertain(str(reason)))
                    self._fail(entry,ProcessStateUncertain(str(reason)),uncertain=True)
                else:
                    self._throw(entry,BlockedError('pipeline abort: '+str(reason)))
                    entry['state']='blocked';self.event('blocked_after_uncertainty',entry)


def run_pipeline(runtime,tasks,native_spec,score_spec,stage_spec,*,memory_floor,evidence_files=None,workers=DEFAULT_PIPELINE_WORKERS):
    require(current_thread() is main_thread(),'pipeline lifecycle requires main thread')
    require(type(memory_floor) is int and memory_floor>0,'pipeline requires a positive memory admission floor')
    require(isinstance(tasks,list) and tasks and all(isinstance(t,str) and re.fullmatch(r'[A-Za-z0-9_-]+',t) for t in tasks)
        and len({t.casefold() for t in tasks})==len(tasks),'invalid configured task list')
    owner=parse((runtime.root/'lock_owner.json').read_bytes())
    require(owner['state']=='held' and owner['pid']==os.getpid(),'existing controller writer lock required')
    specs=[];parents={}
    for index,target in enumerate(tasks):
        raw=native_spec(target);name,deps,inputs,action=stage_spec(*raw)
        require(name==f'task/{target}/native' and not deps,'unexpected native adapter')
        specs.append(StageSpec(name,index,'native',tuple(deps),action,inputs,True))
        parent=_CommittedParent();raw=score_spec(target,parent);sname,deps,inputs,action=stage_spec(*raw)
        require(sname==f'task/{target}/score' and deps==[name],'unexpected score adapter')
        parents[sname]=parent;specs.append(StageSpec(sname,index,'score',tuple(deps),action,inputs,True))
    pipeline=TaskPipeline(runtime,memory_floor,parents,workers=workers)
    problem=None;artifacts=()
    try:pipeline._run_locked(specs)
    except BaseException as exc:
        problem=exc
        try:pipeline.abort_open_lifecycles(exc)
        except BaseException as cleanup:
            if isinstance(cleanup,ProcessStateUncertain) and not isinstance(problem,ProcessStateUncertain):problem=cleanup
            else:problem.add_note('pipeline abort diagnostic: '+str(cleanup))
        if not isinstance(problem,ProcessStateUncertain):
            uncertain=next((error for _,error in pipeline.errors if isinstance(error,ProcessStateUncertain)),None)
            if uncertain is not None:
                uncertain.add_note('original scheduler failure: '+str(problem));problem=uncertain
    finally:
        try:artifacts=pipeline.close()
        except BaseException as closing:
            if problem is None:problem=closing
            else:problem.add_note('pipeline evidence finalization: '+str(closing))
    if problem is not None:raise problem
    if evidence_files is not None:evidence_files.extend((path,file_hash(path)) for path in artifacts)
    result=[]
    for target in tasks:
        result.append(tuple(runtime.root/runtime.used[f'task/{target}/{kind}']['revision'] for kind in ('native','score')))
    return result

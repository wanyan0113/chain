"""Isolated real-task adapter for gate two; never imported by production code.

Only a controller copied under a marked frozen experimental workspace may call
this adapter. Gate-one logic is reused without enabling its synthetic CLI.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import get_ident
from time import perf_counter
from uuid import uuid4
import json,os

from experiments.pipeline_gate1 import PipelineProbe,Spec,replay_events
from fdna.formation_source import parse,require
from workflow_tools.formation_process import available_physical_memory
from workflow_tools.formation_runtime import atomic_json,ProcessStateUncertain,BlockedError

REQUESTED_FAULT_STAGE=None  # Set only by the isolated experiment CLI wrapper.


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


class _Pipeline(PipelineProbe):
    def __init__(self,runtime,memory_floor,parents):
        self.runtime=_TaskRuntime(runtime);self.main_thread=get_ident()
        self.sample_memory=available_physical_memory;self.memory_floor=memory_floor
        self.before_accept=self._before_accept;self.before_admit=self._bind_parent;self.after_confirm=lambda *_:None
        self.read_authority=lambda:parse(self.runtime.authority.read_bytes())
        self.entries={};self.events=[];self.errors=[];self.barrier=False;self.ready_seen={};self.memory_paused=False
        self.started=perf_counter();self.invocation_id=uuid4().hex;self.lock_acquired=True
        self.parents=parents;self.stage_starts={};self.recorded=set();self.event_io_seconds=0.
        self.event_path=runtime.root/('pipeline-events-'+self.invocation_id+'.jsonl')
        self.stream=self.event_path.open('x',encoding='utf-8',newline='\n')
        self.event_error=None
        self.fault_stage=REQUESTED_FAULT_STAGE;self.fault_fired=False

    def _before_accept(self,_,entry):
        if self.fault_stage==entry['spec'].name and not self.fault_fired:
            self.fault_fired=True
            self.event('controlled_failure_injection',entry,scope='gate2_recovery_test_only')
            raise RuntimeError('gate2 controlled acceptance failure: '+entry['spec'].name)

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
                scheduler='isolated_ready_queue_v1')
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
        replay=replay_events(self.events)
        durable_replay='not_claimed_incomplete_log'
        if self.event_error is None:
            durable=[parse(line) for line in self.event_path.read_text(encoding='utf-8').splitlines()]
            require(durable==self.events,'persisted scheduling events differ')
            replay_events(durable);durable_replay='passed'
        atomic_json(self.runtime.root/('pipeline-summary-'+self.invocation_id+'.json'),dict(
            scope='isolated_gate2_real_tasks',events_file=self.event_path.name,event_io_seconds=self.event_io_seconds,
            event_replay=durable_replay,memory_event_replay='passed',replay=replay,counts=self.counts(),
            states={n:e['state'] for n,e in self.entries.items()},
            event_persistence_error=self.event_error,
            controlled_fault_stage=self.fault_stage,controlled_fault_triggered=self.fault_fired,
            errors=[dict(stage=s.name,type=type(e).__name__,message=str(e)) for s,e in self.errors]))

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


def run_pipeline(runtime,tasks,native_spec,score_spec,stage_spec,*,memory_floor,workspace):
    workspace=Path(workspace).resolve();marker=workspace/'experiments/pipeline_gate2_context.json'
    require(marker.is_file(),'isolated pipeline marker missing')
    context=parse(marker.read_bytes())
    require(context['mode']=='pipeline' and context['workspace']==workspace.as_posix(),'pipeline can only run in frozen candidate workspace')
    require(runtime.root.is_relative_to(Path(context['allowed_run_parent']).resolve()),'pipeline output outside experiment namespace')
    owner=parse((runtime.root/'lock_owner.json').read_bytes())
    require(owner['state']=='held' and owner['pid']==os.getpid(),'existing controller writer lock required')
    require(tasks and len(set(tasks))==len(tasks),'invalid configured task list')
    if REQUESTED_FAULT_STAGE is not None:require(REQUESTED_FAULT_STAGE in {f'task/{t}/score' for t in tasks},'fault injection must name a configured score stage')
    specs=[];parents={}
    for index,target in enumerate(tasks):
        raw=native_spec(target);name,deps,inputs,action=stage_spec(*raw)
        require(name==f'task/{target}/native' and not deps,'unexpected native adapter')
        specs.append(Spec(name,index,'native',tuple(deps),action,inputs,True))
        parent=_CommittedParent();raw=score_spec(target,parent);sname,deps,inputs,action=stage_spec(*raw)
        require(sname==f'task/{target}/score' and deps==[name],'unexpected score adapter')
        parents[sname]=parent;specs.append(Spec(sname,index,'score',tuple(deps),action,inputs,True))
    pipeline=_Pipeline(runtime,memory_floor,parents)
    try:pipeline._run_locked(specs)
    except BaseException as exc:
        pipeline.abort_open_lifecycles(exc)
        raise
    finally:pipeline.close()
    result=[]
    for target in tasks:
        result.append(tuple(runtime.root/runtime.used[f'task/{target}/{kind}']['revision'] for kind in ('native','score')))
    return result

"""Wall-clock observations only; no effect on acceptance or scientific results."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter

ACTIVE=ContextVar('formation_timing',default=None)


class Timings:
    def __init__(self):self.rows={};self.started=perf_counter()

    @contextmanager
    def measure(self,name):
        start=perf_counter()
        try:yield
        finally:
            row=self.rows.setdefault(name,dict(calls=0,seconds=0.0))
            row['calls']+=1;row['seconds']+=perf_counter()-start

    @contextmanager
    def activate(self):
        token=ACTIVE.set(self)
        try:yield self
        finally:ACTIVE.reset(token)

    def report(self):
        return dict(format_version='formation-timing-1.0',clock='perf_counter/seconds',
            elapsed_seconds=perf_counter()-self.started,measurements=self.rows,
            interpretation='inclusive nested measurements; do not sum parent and child; wall time is not CPU time')


def measured(name):
    def decorate(fn):
        @wraps(fn)
        def invoke(*args,**kwargs):
            timing=ACTIVE.get()
            if timing is None:return fn(*args,**kwargs)
            with timing.measure(name):return fn(*args,**kwargs)
        return invoke
    return decorate


@contextmanager
def measure(name):
    timing=ACTIVE.get()
    if timing is None:yield
    else:
        with timing.measure(name):yield


def stage_group(name):
    if name=='input_preflight' or name.endswith('/native'):return 'input_and_native_chains'
    if name.endswith('/score') or name=='joint_network':return 'scoring_and_joint_network'
    return 'source_and_dependency_analysis'


def summarize_stages(events,*,elapsed_seconds,preflight_seconds=0.0):
    groups={name:dict(executed_seconds=0.0,reuse_check_seconds=0.0,failed_seconds=0.0)
        for name in ('input_and_native_chains','scoring_and_joint_network','source_and_dependency_analysis')}
    for event in events:
        key='failed_seconds' if event['status']=='failed' else 'reuse_check_seconds' if event['mode']=='reused' else 'executed_seconds'
        groups[stage_group(event['stage'])][key]+=event['wall_seconds']
    native=[e for e in events if e['stage'].endswith('/native') and e['status']=='completed']
    joint=[e for e in events if e['stage']=='joint_network' and e['status']=='completed']
    analysis=[e for e in events if stage_group(e['stage'])=='source_and_dependency_analysis']
    for name,row in groups.items():
        intervals=sorted((e['start_offset_seconds'],e['end_offset_seconds']) for e in events
                         if stage_group(e['stage'])==name and e['status']=='completed' and e['mode']!='reused')
        merged=[]
        for start,end in intervals:
            if merged and start<=merged[-1][1]:merged[-1][1]=max(end,merged[-1][1])
            else:merged.append([start,end])
        row['executed_wall_seconds']=sum(end-start for start,end in merged)
    return dict(format_version='formation-run-timing-1.0',clock='perf_counter/seconds',
        invocation_wall_seconds=elapsed_seconds,initial_preflight_seconds=preflight_seconds,
        groups=groups,stages=events,
        input_to_last_native_wall_seconds=native[-1]['end_offset_seconds'] if native else None,
        input_to_joint_network_wall_seconds=joint[-1]['end_offset_seconds'] if joint else None,
        source_and_dependency_analysis_wall_seconds=(analysis[-1]['end_offset_seconds']-analysis[0]['start_offset_seconds']) if analysis else None,
        input_to_last_native_scope='invocation start to last completed native stage, including interleaved scoring and reuse checks',
        interpretation='current invocation only; executed_seconds sums task intervals and may overlap; executed_wall_seconds unions intervals per group; reused stages are checks; nested task timers are separate')

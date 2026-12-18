"""Supervise a Windows child tree before it can execute or write stage output.

The primary thread starts suspended, is attached to a kill-on-close Job Object,
then resumes. A normal return also stops and drains remaining descendants. No
PID-only liveness inference or automatic takeover of an uncertain owner.
"""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import time

from fdna.formation_source import file_hash
from .formation_runtime import atomic_json,process_created,ProcessStateUncertain,BlockedError


def available_physical_memory():
    """Read current available RAM; not a peak or guaranteed reservation."""
    class Memory(ctypes.Structure):
        _fields_=[('length',w.DWORD),('load',w.DWORD),*[(n,ctypes.c_ulonglong) for n in
            ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]]
    if os.name!='nt':raise BlockedError('Parallel task memory check currently requires Windows')
    row=Memory();row.length=ctypes.sizeof(row)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(row)):raise ctypes.WinError()
    return row.available


class _BasicLimits(ctypes.Structure):
    _fields_=[('process_time',ctypes.c_longlong),('job_time',ctypes.c_longlong),('flags',w.DWORD),
        ('min_working_set',ctypes.c_size_t),('max_working_set',ctypes.c_size_t),('active_limit',w.DWORD),
        ('affinity',ctypes.c_size_t),('priority',w.DWORD),('scheduling',w.DWORD)]


class _IOCounters(ctypes.Structure):
    _fields_=[(name,ctypes.c_ulonglong) for name in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]


class _ExtendedLimits(ctypes.Structure):
    _fields_=[('basic',_BasicLimits),('io',_IOCounters),('process_memory',ctypes.c_size_t),
        ('job_memory',ctypes.c_size_t),('peak_process_memory',ctypes.c_size_t),('peak_job_memory',ctypes.c_size_t)]


class _Accounting(ctypes.Structure):
    _fields_=[(name,ctypes.c_longlong) for name in ('user_time','kernel_time','period_user','period_kernel')]+[
        ('page_faults',w.DWORD),('total_processes',w.DWORD),('active_processes',w.DWORD),('terminated_processes',w.DWORD)]


class _ThreadEntry(ctypes.Structure):
    _fields_=[('size',w.DWORD),('usage',w.DWORD),('thread_id',w.DWORD),('owner_pid',w.DWORD),
        ('base_priority',w.LONG),('delta_priority',w.LONG),('flags',w.DWORD)]


class WindowsJob:
    def __init__(self):
        if os.name!='nt':raise BlockedError('Supervised formation launch currently requires Windows')
        self.kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        signatures={
            'CreateJobObjectW':([w.LPVOID,w.LPCWSTR],w.HANDLE),
            'SetInformationJobObject':([w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD],w.BOOL),
            'AssignProcessToJobObject':([w.HANDLE,w.HANDLE],w.BOOL),
            'TerminateJobObject':([w.HANDLE,w.UINT],w.BOOL),
            'QueryInformationJobObject':([w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD,w.LPVOID],w.BOOL),
            'CreateToolhelp32Snapshot':([w.DWORD,w.DWORD],w.HANDLE),
            'Thread32First':([w.HANDLE,ctypes.POINTER(_ThreadEntry)],w.BOOL),
            'Thread32Next':([w.HANDLE,ctypes.POINTER(_ThreadEntry)],w.BOOL),
            'OpenThread':([w.DWORD,w.BOOL,w.DWORD],w.HANDLE),
            'ResumeThread':([w.HANDLE],w.DWORD),'CloseHandle':([w.HANDLE],w.BOOL)}
        for name,(args,result) in signatures.items():
            method=getattr(self.kernel,name);method.argtypes=args;method.restype=result
        self.handle=self.kernel.CreateJobObjectW(None,None)
        if not self.handle:raise ctypes.WinError(ctypes.get_last_error())
        limits=_ExtendedLimits();limits.basic.flags=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle,9,ctypes.byref(limits),ctypes.sizeof(limits)):
            error=ctypes.WinError(ctypes.get_last_error());self.close();raise error

    def attach(self,process):
        if not self.kernel.AssignProcessToJobObject(self.handle,w.HANDLE(int(process._handle))):
            raise ctypes.WinError(ctypes.get_last_error())

    def resume(self,pid):
        # The interpreter has not run: this is its sole initial thread. Only
        # documented Toolhelp/OpenThread/ResumeThread APIs are used.
        snapshot=self.kernel.CreateToolhelp32Snapshot(4,0)  # TH32CS_SNAPTHREAD
        if snapshot==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
        try:
            row=_ThreadEntry();row.size=ctypes.sizeof(row);ok=self.kernel.Thread32First(snapshot,ctypes.byref(row));threads=[]
            while ok:
                if row.owner_pid==pid:threads.append(row.thread_id)
                ok=self.kernel.Thread32Next(snapshot,ctypes.byref(row))
            if len(threads)!=1:raise ProcessStateUncertain('Cannot identify the suspended primary thread')
            thread=self.kernel.OpenThread(2,False,threads[0])  # THREAD_SUSPEND_RESUME
            if not thread:raise ctypes.WinError(ctypes.get_last_error())
            try:
                previous=self.kernel.ResumeThread(thread)
                if previous!=1:raise ProcessStateUncertain('Unexpected primary thread suspend count')
            finally:self.kernel.CloseHandle(thread)
        finally:self.kernel.CloseHandle(snapshot)

    def stop_and_drain(self):
        if not self.kernel.TerminateJobObject(self.handle,1):raise ctypes.WinError(ctypes.get_last_error())
        deadline=time.monotonic()+5
        while True:
            record=_Accounting()
            if not self.kernel.QueryInformationJobObject(self.handle,1,ctypes.byref(record),ctypes.sizeof(record),None):
                raise ctypes.WinError(ctypes.get_last_error())
            if record.active_processes==0:return dict(active_processes=0,total_processes=record.total_processes)
            if time.monotonic()>=deadline:raise ProcessStateUncertain('Child job did not drain; keep writer identity blocked')
            time.sleep(.02)

    def close(self):
        if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None


def run_supervised(argv,log,journal,*,cwd):
    """Return the direct exit code only after the entire attached job is empty."""
    job=None;process=None;attached=False
    record=dict(format_version='formation-supervised-child-1.0',argv=list(map(str,argv)),cwd=str(cwd),
        state='preparing',supervisor_sha256=file_hash(Path(__file__)),supervision='Windows Job Object; suspended launch; kill-on-close')
    atomic_json(journal,record)
    try:
        job=WindowsJob()
        with Path(log).open('xb') as stream:
            process=subprocess.Popen(argv,cwd=cwd,stdout=stream,stderr=subprocess.STDOUT,
                env=dict(os.environ,PYTHONUTF8='1'),creationflags=0x08000004)  # NO_WINDOW | SUSPENDED
            record.update(pid=process.pid,process_created=process_created(w.HANDLE(int(process._handle))))
            job.attach(process);attached=True
            atomic_json(journal,dict(record,state='attached_before_execution'))
            job.resume(process.pid)
            record['returncode']=process.wait()
    finally:
        try:
            if attached:record.update(job.stop_and_drain())
            else:record.update(active_processes=0,total_processes=0)
            if process is not None:
                if process.poll() is None:process.kill()
                process.wait(timeout=5)
            atomic_json(journal,dict(record,state='quiescent'))
        except BaseException as exc:
            atomic_json(journal,dict(record,state='uncertain',cleanup_error=str(exc)))
            raise ProcessStateUncertain('Cannot prove child job exited; automatic resume is blocked') from exc
        finally:
            if job is not None:job.close()
    return record['returncode']

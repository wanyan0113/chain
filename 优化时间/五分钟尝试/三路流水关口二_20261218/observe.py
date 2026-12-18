"""Sample own controller process tree; counters are not physical disk waits."""
import ctypes as c
from ctypes import wintypes as w
import threading,time
from workflow_tools.formation_process import available_physical_memory

class Entry(c.Structure):
    _fields_=[('size',w.DWORD),('uses',w.DWORD),('pid',w.DWORD),('heap',c.c_size_t),('module',w.DWORD),
        ('threads',w.DWORD),('parent',w.DWORD),('priority',w.LONG),('flags',w.DWORD),('name',w.WCHAR*260)]
class Memory(c.Structure):
    _fields_=[('size',w.DWORD),('faults',w.DWORD)]+[(n,c.c_size_t) for n in ('peak_ws','ws','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private')]
class IO(c.Structure):
    _fields_=[(n,c.c_ulonglong) for n in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]

class Observer:
    def __init__(self,pid):
        self.pid=pid;self.rows=[];self.errors=[];self.stop=threading.Event();self.started=time.perf_counter()
        self.k=c.WinDLL('kernel32',use_last_error=True);self.ps=c.WinDLL('psapi',use_last_error=True)
        for name,args,result in [('CreateToolhelp32Snapshot',[w.DWORD,w.DWORD],w.HANDLE),('Process32FirstW',[w.HANDLE,c.POINTER(Entry)],w.BOOL),
            ('Process32NextW',[w.HANDLE,c.POINTER(Entry)],w.BOOL),('OpenProcess',[w.DWORD,w.BOOL,w.DWORD],w.HANDLE),
            ('GetProcessTimes',[w.HANDLE,*([c.POINTER(c.c_ulonglong)]*4)],w.BOOL),('GetProcessIoCounters',[w.HANDLE,c.POINTER(IO)],w.BOOL),
            ('CloseHandle',[w.HANDLE],w.BOOL)]:
            fn=getattr(self.k,name);fn.argtypes=args;fn.restype=result
        self.ps.GetProcessMemoryInfo.argtypes=[w.HANDLE,c.POINTER(Memory),w.DWORD];self.ps.GetProcessMemoryInfo.restype=w.BOOL
        self.thread=threading.Thread(target=self.loop,daemon=True)
    def sample(self):
        snapshot=self.k.CreateToolhelp32Snapshot(2,0)
        if snapshot==c.c_void_p(-1).value:raise OSError('cannot enumerate process tree')
        all_rows={}
        try:
            row=Entry();row.size=c.sizeof(row);ok=self.k.Process32FirstW(snapshot,c.byref(row))
            while ok:
                all_rows[row.pid]=(row.parent,row.name);ok=self.k.Process32NextW(snapshot,c.byref(row))
        finally:self.k.CloseHandle(snapshot)
        own={self.pid}
        while True:
            children={pid for pid,(parent,_) in all_rows.items() if parent in own}
            if children<=own:break
            own.update(children)
        processes=[]
        for pid in own:
            handle=self.k.OpenProcess(0x1010,False,pid)
            if not handle:continue
            try:
                mem=Memory();mem.size=c.sizeof(mem)
                if not self.ps.GetProcessMemoryInfo(handle,c.byref(mem),c.sizeof(mem)):continue
                times=[c.c_ulonglong() for _ in range(4)];self.k.GetProcessTimes(handle,*[c.byref(t) for t in times])
                io=IO();self.k.GetProcessIoCounters(handle,c.byref(io))
                processes.append(dict(pid=pid,name=all_rows.get(pid,(0,''))[1],created=times[0].value,
                    working_set_bytes=mem.ws,private_commit_bytes=mem.private,cpu_seconds=(times[2].value+times[3].value)/10**7,
                    io_read_bytes=io.read_bytes,io_write_bytes=io.write_bytes))
            finally:self.k.CloseHandle(handle)
        self.rows.append(dict(seconds=time.perf_counter()-self.started,available_physical_bytes=available_physical_memory(),processes=processes,
            sampled_tree_working_set_bytes=sum(p['working_set_bytes'] for p in processes),sampled_tree_private_commit_bytes=sum(p['private_commit_bytes'] for p in processes)))
    def loop(self):
        while not self.stop.is_set():
            try:self.sample()
            except Exception as exc:self.errors.append(str(exc))
            self.stop.wait(.5)
    def start(self):self.thread.start()
    def finish(self):
        self.stop.set();self.thread.join();return dict(interval_seconds=.5,samples=self.rows,errors=self.errors,
            limits='Sampled tree may miss short-lived processes. Working set/private commit differ; IO includes cache and is not physical disk throughput or wait.')

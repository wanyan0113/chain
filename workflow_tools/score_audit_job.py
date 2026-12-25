"""Serial Windows Job supervision for additional replay work only."""
import ctypes as ct
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import sys
import time

from .formation_process import WindowsJob, _ExtendedLimits
from .formation_runtime import ProcessStateUncertain


class AuditJob(WindowsJob):
    def __init__(self, limit):
        super().__init__()
        self.limit = limit
        self.port = None
        try:
            create = self.kernel.CreateIoCompletionPort
            create.argtypes = [w.HANDLE, w.HANDLE, ct.c_size_t, w.DWORD]
            create.restype = w.HANDLE
            self.port = create(w.HANDLE(-1), None, 0, 1)
            if not self.port:
                raise ct.WinError(ct.get_last_error())
            self.pop = self.kernel.GetQueuedCompletionStatus
            self.pop.argtypes = [w.HANDLE, ct.POINTER(w.DWORD), ct.POINTER(ct.c_size_t),
                                 ct.POINTER(w.LPVOID), w.DWORD]
            self.pop.restype = w.BOOL
            self.set_info(7, (w.HANDLE * 2)(1, self.port))
            limits = _ExtendedLimits()
            limits.basic.flags = 0x2000 | 0x200  # kill on close and JOB_MEMORY
            limits.job_memory = limit
            self.set_info(9, limits)
            actual = self.limits()
            if actual.job_memory != limit or actual.basic.flags & 0x2200 != 0x2200:
                raise ValueError('job limits unavailable')
        except BaseException:
            self.close()
            raise

    def set_info(self, kind, record):
        if not self.kernel.SetInformationJobObject(self.handle, kind, ct.byref(record), ct.sizeof(record)):
            raise ct.WinError(ct.get_last_error())

    def limits(self):
        row = _ExtendedLimits()
        if not self.kernel.QueryInformationJobObject(self.handle, 9, ct.byref(row), ct.sizeof(row), None):
            raise ct.WinError(ct.get_last_error())
        return row

    def memory_denied(self):
        if self.limits().peak_job_memory >= self.limit:
            return True
        code, key, ptr = w.DWORD(), ct.c_size_t(), w.LPVOID()
        while self.pop(self.port, ct.byref(code), ct.byref(key), ct.byref(ptr), 0):
            if code.value in (9,10):  # PROCESS_MEMORY_LIMIT or JOB_MEMORY_LIMIT
                return True
        if ct.get_last_error() != 258:  # WAIT_TIMEOUT
            raise ct.WinError(ct.get_last_error())
        return False

    def close(self):
        super().close()
        if self.port:
            self.kernel.CloseHandle(self.port)
            self.port = None


def supervise(folder, seconds, limit, *, worker=None):
    worker = worker or Path(__file__).with_name('score_audit_worker.py').resolve()
    job = AuditJob(limit)
    child = None
    attached = False
    reason = 'completed'
    try:
        with (folder/'input.json').open('rb') as src, (folder/'result.json').open('xb') as out, (
                folder/'stderr.log').open('xb') as err:
            start = time.monotonic()
            deadline = start + seconds
            try:
                child = subprocess.Popen([sys.executable, '-I', '-B', str(worker)], cwd=folder,
                    stdin=src, stdout=out, stderr=err, creationflags=0x08000004,
                    env=dict(os.environ, TEMP=str(folder), TMP=str(folder)))
                job.attach(child)
                attached = True
                if time.monotonic() < deadline:
                    job.resume(child.pid)
                while True:
                    if job.memory_denied():
                        reason = 'memory_limit'
                        break
                    left = deadline - time.monotonic()
                    if left <= 0:
                        reason = 'timeout'
                        break
                    try:
                        child.wait(timeout=min(.02, left))
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                try:
                    if attached:
                        tree = job.stop_and_drain()
                    if child is not None:
                        if child.poll() is None:
                            child.kill()
                        child.wait(timeout=5)
                except BaseException as exc:
                    raise ProcessStateUncertain('audit tree exit not confirmed') from exc
            end = time.monotonic()
            if job.memory_denied():
                reason = 'memory_limit'
            elif end >= deadline:
                reason = 'timeout'
            elif child.returncode:
                reason = 'worker_error'
            peak = job.limits().peak_job_memory
            if not peak and reason == 'completed':
                reason = 'missing_peak'
            return dict(start=start, end=end, seconds=end-start, peak_bytes=peak or None,
                        reason=reason, exit_code=child.returncode, **tree)
    finally:
        job.close()

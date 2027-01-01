"""Single-machine queue. Only a process launched by this queue may be stopped."""
import datetime
import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import uuid
from pathlib import Path

ACTIVE = {'queued','running','cancelling'}


def results_folder(value, default, workspace):
    if not value:
        return default.resolve()
    if not isinstance(value,str) or len(value)>230:
        raise ValueError('请填写本机结果目录')
    folder=Path(value.strip())
    if not folder.is_absolute() or '..' in folder.parts or str(folder).startswith(('//',chr(92)*2)):
        raise ValueError('请选择本机磁盘上的绝对目录')
    folder=folder.resolve()
    if os.name=='nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(folder.anchor)) not in (2,3):
            raise ValueError('请选择本机可写磁盘')
        if any(':' in part or part.endswith(('.',' ')) or Path(part).is_reserved() for part in folder.parts[1:]):
            raise ValueError('目录名无效')
    if folder.is_relative_to(workspace) or folder==Path(folder.anchor):
        raise ValueError('请选择工程之外的结果子目录')
    if not folder.is_dir():
        raise ValueError('请先创建保存目录，或点击选择文件夹')
    if not os.access(folder,os.W_OK):
        raise ValueError('没有目录写入权限')
    return folder


def choose_folder(default):
    import tkinter as tk
    from tkinter.filedialog import askdirectory
    window=tk.Tk()
    try:
        window.withdraw()
        window.attributes('-topmost',True)
        return askdirectory(parent=window,title='选择完整分析结果目录',initialdir=str(default),mustexist=True)
    finally:
        window.destroy()


class OwnedRun:
    """Bind the launcher before it spawns the preparation and analysis trees."""
    def __init__(self,cmd,cwd):
        self.group=None
        flags={}
        if os.name=='nt':
            from workflow_tools.formation_process import WindowsJob
            self.group=WindowsJob()
            flags['creationflags']=subprocess.CREATE_NO_WINDOW | 4  # CREATE_SUSPENDED
        else:
            flags['start_new_session']=True
        try:
            self.process=subprocess.Popen(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            encoding='utf8',errors='replace',**flags)
            if self.group:
                self.group.attach(self.process)
                self.group.resume(self.process.pid)
        except Exception:
            if self.group:self.group.close()
            if hasattr(self,'process'):
                self.process.kill()
                self.process.wait()
                self.process.stdout.close()
            raise

    def cancel(self):
        if self.group:
            self.group.stop_and_drain()
        else:
            import signal
            os.killpg(self.process.pid,signal.SIGTERM)

    def close(self):
        if self.group:self.group.close()


class RunQueue:
    def __init__(self,runtime,source_for):
        self.runtime=runtime
        self.source_for=source_for
        self.lock=threading.Lock()
        self.items={}
        self.pending=queue.Queue()
        self.running={}

    def enqueue(self,settings):
        raw=self.source_for(settings['input']).read_bytes()
        digest=hashlib.sha256(raw).hexdigest()
        signature=dict(settings,input=digest)
        with self.lock:
            for key,job in self.items.items():
                if job['state'] in ACTIVE and job['signature']==signature:
                    return dict(id=key,duplicate=True)
            key=uuid.uuid4().hex
            self.items[key]=dict(**settings,id=key,signature=signature,state='queued',stage='等待启动',
                                 created=datetime.datetime.now().isoformat(timespec='seconds'))
            self.pending.put(key)
            return dict(id=key,duplicate=False)

    def public(self):
        with self.lock:
            items=[dict({k:v for k,v in job.items() if k not in ('signature','input')},
                        source_hash=job['signature']['input']) for job in self.items.values()]
        for item in items:
            if item['state']!='running' or 'path' not in item:
                continue
            root=Path(item['path'])
            try:
                progress=json.loads((root/'progress.json').read_bytes())
                if progress.get('status')=='running':item['current']=progress['stage']
                item['published_count']=len(json.loads((root/'commit.json').read_bytes())['stages'])
            except (OSError,KeyError,ValueError):
                pass  # Input preparation precedes the first published stage.
        return items

    def cancel(self,key):
        with self.lock:
            job=self.items.get(key)
            if not job:raise ValueError('未找到本轮提交，请刷新')
            if job['state']=='queued':
                job.update(state='cancelled',stage='已取消排队')
            elif job['state']=='running':
                proc=self.running.get(key)
                if proc is not None and proc.process.poll() is not None:
                    raise ValueError('进程已退出，正在整理结果')
                job['state']='cancelling'
                if proc is not None:
                    try:proc.cancel()
                    except Exception:
                        job['state']='running'
                        raise
            return dict(id=key,state=job['state'])

    def worker(self):
        while True:
            key=self.pending.get()
            try:
                self.execute(key)
            except Exception as exc:
                with self.lock:
                    self.items[key].update(state='failed',reason=str(exc)[:240])
            finally:
                self.pending.task_done()

    def execute(self,key):
        with self.lock:
            job=self.items[key]
            if job['state']!='queued':return
            job.update(state='running',stage='装备推理')
        case_path=self.source_for(job['input'])
        raw=case_path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=job['signature']['input']:
            raise ValueError('排队期间输入变化，请重新载入')
        saved=json.loads(raw)
        case=saved['source']
        case['data']['config']['standby']=dict(limit=job['standby'],max_checks=100000 if job['standby'] else 1)
        source=case_path.with_name(key+'.json')
        source.write_text(json.dumps(case,ensure_ascii=False),encoding='utf8')
        cmd=[sys.executable,'-B','-X','utf8','start.py','--run','--'+job['mode'],
             '--workers',str(job['workers']),'--environment',*map(str,job['environment']),
             '--web-case',str(source),'--results-dir',job['directory']]
        with self.lock:
            if job['state']=='cancelling':
                job.update(state='cancelled',stage='已取消')
                return
            owned=OwnedRun(cmd,self.runtime)
            proc=owned.process
            self.running[key]=owned
        last=''
        try:
            with proc:
                for line in proc.stdout:
                    line=line.strip()
                    if not line:continue
                    last=line
                    with self.lock:
                        if line.startswith('Output:'):
                            folder=Path(line[7:].strip()).resolve()
                            if folder.parent==(self.runtime/'generated').resolve():
                                job['run']=folder.name
                                job['path']=str(Path(job['directory'])/folder.name)
                        if line.startswith('Published '):
                            job['published']=line[10:]
                            job['stage']='分析计算'
                code=proc.wait()
        finally:
            with self.lock:
                self.running.pop(key,None)
                owned.close()
        with self.lock:
            if code and job['state']=='cancelling':
                job.update(state='cancelled',stage='已停止，保留已写文件')
                return
            if code:
                job.update(state='failed',reason=last[:200])
                return
        folder=self.runtime/'generated'/job['run']
        details=dict(names=saved['names'],standby=job['standby'])
        (folder/'web_settings.json').write_text(json.dumps(details,ensure_ascii=False),encoding='utf8')
        with self.lock:job.update(state='complete',stage='已完成')


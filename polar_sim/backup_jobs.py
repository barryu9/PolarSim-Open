"""Bounded background backup queue. The child reads only the captured data prefix."""
import shutil
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import os
import re
import threading
import time
import uuid

from . import backup_service
from .access import current_id, visible
from contextvars import copy_context
from .file_paths import StoragePath as Path
from .io_utils import atomic_json, file_sha
from .silent_spawn import worker_context

TERMINAL = {'ready','failed','cancelled','downloaded'}
KEEP_SECONDS = 24 * 3600


class SnapshotSource:
    """Only paths to the pinned source are needed; do not open a second live Store."""
    def __init__(self, root):
        self.root = Path(root)

    def sequence_dir(self, sid):
        return self.root/'sequences'/sid


def write_snapshot(root, snapshots, output, pipe, cancel, rate_limit):
    try:
        if os.name == 'nt':
            import psutil
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        last = 0.
        checked = 0.
        previous_size = 0
        files_written = bytes_written = 0
        next_write = time.monotonic()
        def report(files, size):
            nonlocal last, checked, previous_size, next_write, files_written, bytes_written
            files_written,bytes_written=files,size
            if cancel.is_set():raise InterruptedError('备份已取消')
            now=time.monotonic()
            if rate_limit:
                next_write=max(next_write,now)+(size-previous_size)/(rate_limit*1024**2)
                previous_size=size
                if cancel.wait(max(0.,next_write-now)):raise InterruptedError('备份已取消')
            if now-checked>=1:
                checked=now
                if shutil.disk_usage(root).free<256*1024**2:
                    raise OSError('备份可用空间不足，已为仿真保留磁盘空间')
            if now-last >= .5:
                pipe.send(('progress', files, size))
                last=now
        backup_service.pack(SnapshotSource(root), snapshots, progress=report, output=Path(output))
        pipe.send(('done',files_written,bytes_written))
    except BaseException as exc:
        with contextlib.suppress(BrokenPipeError,OSError):pipe.send(('error', str(exc) or type(exc).__name__))
    finally:
        pipe.close()


class BackupJobs:
    def __init__(self, store, leases):
        self.store=store
        self.leases=leases
        self.directory=store.root/'exports'/'backup_jobs'
        self.directory.mkdir(exist_ok=True)
        self.lock=threading.RLock()
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='sequence-backup')
        self.jobs={}
        self.cancelled={}
        self.transfers=set()
        self.closed=False
        for path in self.directory.glob('*.json'):
            if not re.fullmatch('[0-9a-f]{32}',path.stem):continue
            try:
                row=json.loads(path.read_text(encoding='utf-8'))
                if row['id']!=path.stem:continue
                self.jobs[row['id']]=row
                if row['status'] not in TERMINAL:
                    if self.archive(row['id']).is_file():self._update(row['id'],status='ready')
                    else:self._update(row['id'],status='failed',error='服务已重启，请重新提交备份')
                self.archive(row['id']).with_suffix('.part').unlink(missing_ok=True)
            except (OSError,KeyError,ValueError):
                continue
        self._expire()

    def archive(self, key):
        return self.directory/(key+'.zip')

    def _expire(self):
        now=time.time()
        with self.lock:
            for key,row in list(self.jobs.items()):
                if row['status'] in TERMINAL and key not in self.transfers and now-row['updated']>KEEP_SECONDS:
                    self.archive(key).unlink(missing_ok=True)
                    (self.directory/(key+'.json')).unlink(missing_ok=True)
                    del self.jobs[key]

    def _update(self,key,persist=True,**changes):
        with self.lock:
            row=self.jobs[key]
            row.update(updated=time.time(),**changes)
            if persist:atomic_json(self.directory/(key+'.json'),row)

    def submit(self, identities, rate_limit=64):
        backup_service.validate_selection(identities)
        sequences=self.store._seqs.copy()
        if any(i not in sequences or not visible(sequences[i]) for i in identities):
            raise ValueError('所选序列不存在')
        if type(rate_limit) is not int or not 0<=rate_limit<=4096:
            raise ValueError('备份带宽应在 0～4096 MiB/s，0 表示不限速')
        self._expire()
        with self.lock:
            if self.closed:raise ValueError('服务正在退出')
            if sum(r['status'] not in TERMINAL for r in self.jobs.values())>=8:
                raise ValueError('备份队列已满，请稍后重试')
            key=uuid.uuid4().hex
            self.jobs[key]=dict(id=key,owner_id=current_id(),status='queued', sequence_ids=identities,files=0,
                                bytes=0,created=time.time(),error=None,rate_mib_s=rate_limit)
            self._update(key)
            self.cancelled[key]=threading.Event()
            self.pool.submit(copy_context().run,self._run,key)
            return self.get(key)

    def get(self,key):
        with self.lock:
            if key not in self.jobs or not visible(self.jobs[key]):raise ValueError('备份任务不存在或已过期')
            return dict(self.jobs[key])

    def list(self):
        self._expire()
        with self.lock:return [dict(r) for r in reversed(self.jobs.values()) if visible(r)]

    def cancel(self,key):
        with self.lock:
            row=self.get(key)
            if row['status'] not in TERMINAL:
                self.cancelled[key].set()
                self._update(key,status='cancelling')
            return self.get(key)

    def _run(self,key):
        leases=[]
        cancel=self.cancelled[key]
        try:
            if cancel.is_set():raise InterruptedError('备份已取消')
            self._update(key,status='capturing')
            ids=self.get(key)['sequence_ids']
            with self.store.lock:
                from .compact_jobs import check_read
                check_read(self.store,ids)
                snaps,_,tasks=backup_service.capture(self.store,ids)
                leases=[*ids,*tasks]
                for item in leases:self.leases[item]=self.leases.get(item,0)+1
            self._update(key,status='writing',names=[s.sequence['name'] for s in snaps],
                         snapshot_at=time.time(),frames=sum(r['points'][0]['frames'] for s in snaps for r in s.rows))
            ctx=worker_context()
            read,write=ctx.Pipe(duplex=False)
            stop=ctx.Event()
            child=ctx.Process(target=write_snapshot,args=(str(self.store.root),snaps,str(self.archive(key)),write,stop,self.get(key)['rate_mib_s']),daemon=True)
            complete=False
            try:
                child.start()
                write.close()
                while not complete:
                    if cancel.is_set():stop.set()
                    if read.poll(.2):
                        try:msg=read.recv()
                        except EOFError:break
                        if msg[0]=='done':
                            self._update(key,False,files=msg[1],bytes=msg[2]);complete=True
                        elif msg[0]=='progress':self._update(key,False,files=msg[1],bytes=msg[2])
                        elif msg[0]=='error':raise ValueError(msg[1])
                    elif not child.is_alive():break
                if not complete:raise RuntimeError('备份进程意外退出')
            finally:
                read.close();write.close()
                if child.pid:
                    stop.set();child.join(5)
                    if child.is_alive():child.terminate();child.join()
                    child.close()
            if cancel.is_set():raise InterruptedError('备份已取消')
            self._update(key,status='ready',archive_bytes=self.archive(key).stat().st_size,sha256=file_sha(self.archive(key)))
        except Exception as exc:
            self.archive(key).unlink(missing_ok=True)
            self._update(key,status='cancelled' if cancel.is_set() else 'failed',error=str(exc))
        finally:
            self.archive(key).with_suffix('.part').unlink(missing_ok=True)
            with self.store.lock:
                for item in leases:
                    self.leases[item]-=1
                    if not self.leases[item]:del self.leases[item]
            with self.lock:self.cancelled.pop(key,None)

    def claim(self,key):
        with self.lock:
            if self.get(key)['status']!='ready' or key in self.transfers:raise ValueError('备份未就绪或正在下载')
            self.transfers.add(key)
            return self.archive(key)

    def finish_transfer(self,key,discard=False):
        with self.lock:
            self.transfers.discard(key)
            if discard:
                self.archive(key).unlink(missing_ok=True)
                self._update(key,status='downloaded')

    def close(self):
        with self.lock:
            self.closed=True
            for event in self.cancelled.values():event.set()
        self.pool.shutdown(wait=True)


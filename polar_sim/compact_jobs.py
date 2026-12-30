"""Durable, explicitly confirmed maintenance of selected sequence chunk prefixes."""
from concurrent.futures import ThreadPoolExecutor
import hmac
import json
import re
import secrets
import threading
import time
import uuid

from .backup_service import validate_selection
from .access import current_id, visible
from contextvars import copy_context
from .io_utils import atomic_json


ACTIVE = {'queued', 'organizing', 'deleting'}


def check_read(store, identities):
    """Call with Store.lock during acquisition of a raw-data read lease."""
    archiving = getattr(store, 'archiving_tasks', frozenset())
    if archiving and set(identities).intersection(archiving.union(store._rows.get(i, {}).get('sequence_id') for i in archiving)):
        raise ValueError('正在归档或还原样本，请稍后重试')
    active = getattr(store, 'compacting_sequences', frozenset())
    if not active:
        return
    if any(i in active or store._rows.get(i, {}).get('sequence_id') in active for i in identities):
        raise ValueError('所选序列正在整理 chunks，操作完成后可读取样本文件')


class CompactJobs:
    def __init__(self, store, engine, leases):
        self.store = store
        self.engine = engine
        self.leases = leases
        self.lock = threading.RLock()
        self.directory = store.root / 'exports' / 'compact_jobs'
        self.directory.mkdir(exist_ok=True)
        self.jobs = {}
        self.stops = {}
        self.closed = False
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='chunk-organizer')
        self.store.compacting_sequences = frozenset()
        for path in sorted(self.directory.glob('*.json')):
            if not re.fullmatch('[0-9a-f]{32}', path.stem):
                continue
            try:
                job = json.loads(path.read_text(encoding='utf-8'))
                if job['id'] != path.stem:
                    continue
                validate_selection(job['sequence_ids'])
                self.jobs[job['id']] = job
                if job['status'] in ACTIVE:
                    self._update(job['id'], status='interrupted', confirmation_token=None,
                                 message='服务中断，请重新整理。下次删除前会再次校验并要求确认。')
            except (KeyError, ValueError, OSError):
                continue

    def _update(self, key, persist=True, **changes):
        with self.lock:
            new = dict(self.jobs[key], updated=time.time(), **changes)
            if persist:
                atomic_json(self.directory / (key+'.json'), new)
            self.jobs[key] = new

    @staticmethod
    def _public(job):
        return {k: v for k, v in job.items() if k != 'receipts'}

    def get(self, key):
        with self.lock:
            if key not in self.jobs or not visible(self.jobs[key]):
                raise ValueError('整理作业不存在')
            return self._public(self.jobs[key])

    def list(self):
        with self.lock:
            return [self._public(row) for row in sorted(self.jobs.values(), key=lambda r:r['created'], reverse=True) if visible(row)]

    def submit(self, ids):
        validate_selection(ids)
        with self.lock:
            if self.closed:
                raise ValueError('服务正在退出')
            selected = set(ids)
            if any(selected.intersection(row['sequence_ids']) and row['status'] in ACTIVE
                   for row in self.jobs.values()):
                raise ValueError('所选序列已有整理作业在执行')
            if sum(row['status'] in ACTIVE for row in self.jobs.values()) >= 8:
                raise ValueError('整理队列已满，请稍后重试')
            # The worker validates membership again when pinning this selection.
            sequences = self.store._seqs.copy()
            if any(i not in sequences or not visible(sequences[i]) for i in ids):
                raise ValueError('所选序列不存在')
            names = [sequences[i]['name'] for i in ids]
            key = uuid.uuid4().hex
            self.jobs[key] = dict(id=key, owner_id=current_id(), created=time.time(), sequence_ids=list(ids), names=names,
                                  receipts=[], confirmation_token=None, phase='prepare', status='queued',
                                  task_count=0, finished_tasks=0, checked_chunks=0, total_chunks=0,
                                  frames=0, segments=0, source_files=0, source_bytes=0,
                                  deleted_files=0, deleted_bytes=0, error=None, message='等待整理')
            self._update(key)
            for other, row in list(self.jobs.items()):
                if row['status'] == 'awaiting_confirmation' and selected.intersection(row['sequence_ids']):
                    self._update(other, status='kept', confirmation_token=None,
                                 message='已重新发起整理。请查看新作业并确认需要清理的文件。')
            self.stops[key] = threading.Event()
            self.pool.submit(copy_context().run, self._run, key, False)
            return self.get(key)

    def keep(self, key):
        with self.lock:
            if self.get(key)['status'] != 'awaiting_confirmation':
                raise ValueError('当前没有待确认的删除操作')
            self._update(key, status='kept', confirmation_token=None, message='已保留原文件，可随时重新整理')
            return self.get(key)

    def confirm(self, key, token, ids):
        validate_selection(ids)
        with self.lock:
            row = self.get(key)
            if (row['status'] != 'awaiting_confirmation' or row['sequence_ids'] != ids or
                not isinstance(token, str) or not token.isascii() or
                not hmac.compare_digest(row['confirmation_token'], token)):
                raise ValueError('确认已失效或序列选择已改变，请刷新作业')
            if self.closed:
                raise ValueError('服务正在退出')
            self._update(key, status='queued', phase='delete', confirmation_token=None,
                         checked_chunks=0, finished_tasks=0, message='已确认，等待读取原件并复核')
            self.stops[key] = threading.Event()
            self.pool.submit(copy_context().run, self._run, key, True)
            return self.get(key)

    def cancel(self, key):
        with self.lock:
            row = self.get(key)
            if row['status'] not in ACTIVE or key not in self.stops:
                raise ValueError('当前作业无法取消')
            self.stops[key].set()
            self._update(key, message='等待当前安全边界后取消')
            return self.get(key)

    def _reserve(self, ids):
        with self.engine.lock, self.store.lock:
            if any(i not in self.store._seqs or not visible(self.store._seqs[i]) for i in ids):
                raise ValueError('序列已被移除')
            tasks = [r for r in self.store._rows.values() if r['sequence_id'] in ids]
            protected = {*ids, *(t['id'] for t in tasks)}
            if protected.intersection(self.engine.audit_ids):
                raise ValueError('所选序列正在校验，请待完成后重试')
            if any(self.leases.get(i) for i in protected):
                raise ValueError('所选序列的样本正在备份或导出，请待完成后重试')
            self.store.compacting_sequences = self.store.compacting_sequences.union(ids)
            for i in protected:
                self.leases[i] = 1
            return protected, [t['id'] for t in tasks if not t['chunks_deleted']]

    def _release(self, protected, ids):
        with self.store.lock:
            self.store.compacting_sequences = self.store.compacting_sequences.difference(ids)
            for i in protected:
                self.leases[i] -= 1
                if not self.leases[i]:
                    del self.leases[i]

    def _run(self, key, deleting):
        stop = self.stops[key]
        ids = self.get(key)['sequence_ids']
        protected = set()
        def ensure_running():
            if stop.is_set():
                raise InterruptedError('已在安全边界停止，重新整理可继续核验剩余原件')
        try:
            from . import compaction
            ensure_running()
            protected, tasks = self._reserve(ids)
            if deleting:
                self._delete(key, tasks, stop, compaction)
                final = dict(status='completed',message='核对一致，已清理确认范围内的原文件')
            else:
                final = self._prepare(key, tasks, stop, compaction)
        except InterruptedError as exc:
            final = dict(status='cancelled',error=str(exc),message=str(exc),confirmation_token=None)
        except Exception as exc:
            final = dict(status='failed',error=str(exc),message='请检查提示，可重新整理并核验',confirmation_token=None)
        finally:
            if protected:
                self._release(protected, ids)
        with self.lock:
            self.stops.pop(key, None)
            self._update(key, **final)

    def _progress(self, key, before, stop, passes=1):
        """Count logical chunks after the final pass, regardless of how many scans the core needs."""
        last = 0.
        def report(done, total):
            nonlocal last
            if stop.is_set():
                raise InterruptedError('作业已停止，重新整理可从已发布的分段继续')
            now = time.monotonic()
            if now-last >= .25:
                logical = total // passes
                checked = max(0, done-(total-logical))
                self._update(key, False, checked_chunks=before+checked,
                             total_chunks=max(self.get(key)['total_chunks'],before+logical))
                last = now
        return report

    def _prepare(self, key, tasks, stop, core):
        receipts = []
        totals = dict(frames=0, segments=0, source_files=0, source_bytes=0)
        chunks = 0
        self._update(key,status='organizing',task_count=len(tasks),message='合并旧 chunks 并逐批核对')
        for number, tid in enumerate(tasks, 1):
            if stop.is_set():
                raise InterruptedError('整理已取消')
            passes = 1 if core.find_receipt(self.store,tid) else 2
            report = core.compact_task(self.store, tid, self._progress(key,chunks,stop,passes), stop.is_set)
            if not report['verified']:
                raise ValueError('样本校验失败：'+tid)
            if report.get('receipt_id') and not report.get('cleaned') and report['files']:
                receipts.append(dict(task_id=tid, receipt_id=report['receipt_id'], chunks=report['chunks']))
                for dst, src in [('frames','frames'),('segments','segments'),('source_files','files'),('source_bytes','bytes')]:
                    totals[dst] += report[src]
            chunks += report['chunks']
            self._update(key,False,checked_chunks=chunks,total_chunks=chunks,finished_tasks=number,**totals)
        if not receipts:
            return dict(status='noop',message='未发现需要清理的旧版散文件')
        return dict(status='awaiting_confirmation',message='校验通过。原文件仍在，等待选择',
                    receipts=receipts, confirmation_token=secrets.token_urlsafe(32))

    def _delete(self, key, tasks, stop, core):
        entries = self.jobs[key]['receipts']
        if not {r['task_id'] for r in entries}.issubset(tasks):
            raise ValueError('待清理任务已移除或已删除 chunks，请重新整理')
        total = sum(r['chunks'] for r in entries)
        self._update(key,status='deleting',phase='recheck',task_count=len(entries),total_chunks=total,
                     message='正在对全部待清理任务复核')
        chunks = 0
        for item in entries:
            core.preflight_delete(self.store, item['task_id'], item['receipt_id'],
                                  self._progress(key,chunks,stop), stop.is_set)
            chunks += item['chunks']
        self._update(key,phase='delete',checked_chunks=0,total_chunks=total,
                     message='正在按核验清单清理原文件')
        chunks = files = size = 0
        for number, item in enumerate(entries,1):
            result = core.delete_originals(self.store, item['task_id'], item['receipt_id'],
                                           self._progress(key,chunks,stop,passes=2), stop.is_set)
            files += result['deleted_files']
            size += result['deleted_bytes']
            chunks += item['chunks']
            self._update(key,False,checked_chunks=chunks,finished_tasks=number,deleted_files=files,deleted_bytes=size)

    def close(self):
        with self.lock:
            self.closed = True
            for stop in self.stops.values():
                stop.set()
        self.pool.shutdown(wait=True)

"""Authenticated incremental task archive jobs and checked downloads."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import secrets
import threading
import time
import uuid

from fastapi import Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from . import frame_archive as frames
from .compact_jobs import check_read
from .verification import signature


class ArchiveJobs:
    def __init__(self, store, engine, leases):
        self.store, self.engine, self.leases = store, engine, leases
        store.archiving_tasks = frozenset()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='frame-archive')
        self.jobs, self.stops, self.intents = {}, {}, {}
        self.lock = threading.RLock()
        self.closed = False

    def _available(self, task, action):
        frames.check_target(task, action)
        identity, sid = task['id'], task['sequence_id']
        check_read(self.store, [identity, sid])
        if (self.engine.busy(identity) or self.leases.get(identity)
                or self.leases.get(sid) or identity in self.engine.contexts):
            raise ValueError('任务在计算、校验、备份或导出中，完成后再操作')

    def preview(self, identity, action, session):
        with self.engine.lock, self.store.lock, self.lock:
            task = self.store.get_task(identity)
            self._available(task, action)
            self.intents = {k:v for k,v in self.intents.items() if v['expires'] > time.time()}
            token = secrets.token_urlsafe(32)
            if len(self.intents) >= 256:
                self.intents.pop(next(iter(self.intents)))
            self.intents[token] = dict(task_id=identity, session=session, action=action,
                                       expires=time.time()+180, name=task['name'], version=signature(task))
            return dict(token=token, expires_seconds=180, task_id=identity, action=action,
                        irreversible=action in ('statistics', 'cleanup'), name=task['name'],
                        frames=task['total_frames'], chunks=task['points'][0]['next_chunk'],
                        mode=(task.get('archive') or {}).get('mode'),
                        warning=('永久删除原始帧，不可撤销。以后重建需要相同程序、采样快照和运行环境。'
                                 if action in ('statistics', 'cleanup') else None))

    def confirm(self, identity, body, session):
        with self.engine.lock, self.store.lock, self.lock:
            token = body.get('token')
            intent = self.intents.get(token) if isinstance(token, str) else None
            task = self.store.get_task(identity)
            if (not intent or intent['session'] != session or intent['expires'] < time.time()
                    or intent['task_id'] != identity or intent['version'] != signature(task)
                    or intent['name'] != task['name'] or body.get('action') != intent['action']):
                raise ValueError('归档预览已失效，请重新核对')
            action = intent['action']
            if action in ('statistics', 'cleanup') and (body.get('confirm_name') != task['name']
                                                       or body.get('confirm_delete') is not True):
                raise ValueError('请确认不可逆删除原件，并输入完整任务名称')
            del self.intents[token]
            return self.submit(identity, action)

    def submit(self, identity, action):
        with self.engine.lock, self.store.lock, self.lock:
            task = self.store.get_task(identity)
            self._available(task, action)
            if self.closed or len(self.stops) >= 16:
                raise ValueError('归档队列繁忙或服务正在退出')
            key = uuid.uuid4().hex
            while len(self.jobs) >= 100:
                del self.jobs[next(i for i in self.jobs if i not in self.stops)]
            self.jobs[key] = dict(id=key, task_id=identity, action=action, created=time.time(),
                                  status='queued', phase='queued', done=0, total=task['points'][0]['next_chunk'])
            self.stops[key] = threading.Event()
            self.store.archiving_tasks = self.store.archiving_tasks.union([identity])
            self.leases[identity] = 1
            self.pool.submit(copy_context().run, self._run, key, identity, action, self.stops[key])
            return dict(self.jobs[key])

    def _run(self, key, identity, action, stop):
        def progress(phase, done, total):
            with self.lock:
                if stop.is_set():
                    raise InterruptedError('已停止，原始数据未改变')
                self.jobs[key].update(status='running', phase=phase, done=done, total=total)
        try:
            progress('prepare', 0, self.jobs[key]['total'])
            if action == 'restore':
                saved = frames.restore_task(self.store, identity, progress)
            else:
                saved = frames.archive_task(self.store, identity, action, progress)
            result = dict(status='completed', phase='done', done=self.jobs[key]['total'],
                          archive=saved.get('archive'))
        except InterruptedError as exc:
            result = dict(status='cancelled', error=str(exc))
        except Exception as exc:
            result = dict(status='failed', error=str(exc))
            self.store.event(identity, 'archive_failed', str(exc), level='error', category='storage')
        finally:
            with self.store.lock, self.lock:
                self.store.archiving_tasks = self.store.archiving_tasks.difference([identity])
                self.leases.pop(identity, None)
                self.stops.pop(key, None)
                self.jobs[key].update(finished=time.time(), **result)

    def get(self, key):
        with self.lock:
            if key not in self.jobs:
                raise KeyError('归档操作记录不存在')
            value = dict(self.jobs[key])
        self.store.get_task(value['task_id'], False)
        return value

    def cancel(self, key):
        self.get(key)
        with self.lock:
            if key not in self.stops or self.jobs[key]['phase'] == 'commit':
                raise ValueError('归档已结束或正在提交')
            self.stops[key].set()
            return dict(self.jobs[key])

    def close(self):
        with self.lock:
            self.closed = True
            for stop in self.stops.values():
                stop.set()
        self.pool.shutdown(wait=True)


def attach(app, store, engine, leases, attachment):
    jobs = app.state.archive_jobs = ArchiveJobs(store, engine, leases)

    @app.post('/api/tasks/{task_id}/archive/preview')
    def preview_archive(task_id: str, request: Request, body: dict):
        return jobs.preview(task_id, body.get('action'), request.cookies.get('polar_session'))

    @app.post('/api/tasks/{task_id}/archive', status_code=202)
    def archive_frames(task_id: str, request: Request, body: dict):
        return jobs.confirm(task_id, body, request.cookies.get('polar_session'))

    @app.get('/api/archives/jobs')
    def list_archive_jobs():
        with jobs.lock:
            values = [dict(v) for v in reversed(jobs.jobs.values())]
        with store.lock:
            return [v for v in values if store.can_read_task(v['task_id'])]

    @app.get('/api/archives/jobs/{key}')
    def archive_status(key: str):
        return jobs.get(key)

    @app.post('/api/archives/jobs/{key}/cancel')
    def cancel_archive(key: str):
        return jobs.cancel(key)

    @app.get('/api/tasks/{task_id}/archive/download')
    def download_archive(task_id: str):
        with store.lock:
            task = store.get_task(task_id)
            check_read(store, [task_id])
            info = task.get('archive')
            if not info or info['mode'] != 'compressed':
                raise ValueError('无可下载的压缩原始帧，请先还原或重建')
            path = frames._path(frames._dir(store, task_id), task_id)
            leases[task_id] = leases.get(task_id, 0) + 1

        def release():
            with store.lock:
                leases[task_id] -= 1
                if not leases[task_id]:
                    del leases[task_id]
        try:
            frames.verified_file(path, info)
            return FileResponse(path, media_type='application/zip', headers=attachment(path.name),
                                background=BackgroundTask(release))
        except BaseException:
            release()
            raise

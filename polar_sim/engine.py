"""One shared pool across sequences, with ordered stopping and safe pause barriers."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from .silent_spawn import worker_context
from .access import principal, owner, is_active, weight
from .accounts import access_state
from .comparisons import isolated, rotation
from collections import deque
import errno
import shutil
import os
import threading
import time

import psutil
import numpy as np

from .decoder import run_chunk, worker_init
from .model import integer, point_summary, normalize_config
from .scl_diagnostics import truncate as truncate_diagnostics,accumulate as accumulate_diagnostics


def hardware():
    process = psutil.Process()
    allowed = process.cpu_affinity() if hasattr(process, 'cpu_affinity') else list(range(os.cpu_count() or 1))
    memory = psutil.virtual_memory()
    available = len(allowed)
    recommended = max(1, min(available, int(available*.8), int(memory.available/(256*1024**2))))
    return dict(platform=os.name, logical_cpus=psutil.cpu_count(), physical_cores=psutil.cpu_count(logical=False),
        allowed_cpus=allowed, available_cpus=available, recommended_workers=recommended,
        memory_total=memory.total, memory_available=memory.available,
        recommendation='默认使用约 80% 可用逻辑核心，并为 Web 服务保留资源；每个解码 worker 单线程。')


class Sequence:
    def __init__(self, task, workers):
        self.task, self.workers, self.cursor = task, workers, 0
        self.points = {(p['code_hash'], p['snr_index']): dict(p) for p in task['points']}
        self.keys = list(self.points)
        self.codes = {c['code_hash']: c for c in task['codes']}
        self.reserved = {k: {} for k in self.keys}
        self.buffer = {k: {} for k in self.keys}
        self.valid = True

    def reserve(self):
        eligible = []
        for offset in range(len(self.keys)):
            index = (self.cursor+offset) % len(self.keys)
            key = self.keys[index]
            point = self.points[key]
            outstanding = self.reserved[key]
            remaining = self.task['cap']-point['frames']-sum(outstanding.values())
            if point['status'] == 'running' and remaining > 0 and len(outstanding) < self.workers:
                eligible.append((len(outstanding), offset, index, key, remaining))
        if not eligible or not self.valid:
            return None
        _, _, position, key, remaining = min(eligible)
        self.cursor = (position+1) % len(self.keys)
        chunk = self.points[key]['next_chunk']+len(self.reserved[key])
        count = min(self.task['config']['chunk_size'], remaining)
        self.reserved[key][chunk] = count
        return key, chunk, count

    def wanted(self, key, chunk):
        return self.valid and chunk in self.reserved[key]

    def receive(self, result, store):
        key, chunk = (result['code_hash'], result['snr_index']), result['chunk']
        if not self.wanted(key, chunk):
            return 0
        if result['frames'] != self.reserved[key][chunk] or chunk in self.buffer[key]:
            raise ValueError('worker 返回重复或不一致的批次')
        self.buffer[key][chunk] = result
        point, committed = self.points[key], 0
        if point['status']!='running':
            self.reserved[key].clear();self.buffer[key].clear()
            return 0
        while point['next_chunk'] in self.buffer[key]:
            current = self.buffer[key].pop(point['next_chunk'])
            remaining=self.task['cap']-point['frames']
            if current['frames']>remaining:
                flags=np.unpackbits(current['packed'],bitorder='little')[:remaining]
                current=dict(current,frames=remaining,errors=int(flags.sum()),packed=np.packbits(flags,bitorder='little'))
                if 'packed_bit_errors' in current:
                    counts=current['packed_bit_errors'][:remaining]
                    current.update(packed_bit_errors=counts,bit_errors=int(counts.sum()),ber_frames=remaining,bit_total=remaining*self.codes[key[0]]['N' if self.task['config']['decoder']=='hard_bits' else 'payload'])
                truncate_diagnostics(current,remaining)
            from .stopping import truncate_at_stop
            current = truncate_at_stop(current, point, self.task['config'], self.task['cap'], self.codes[key[0]]['N' if self.task['config']['decoder']=='hard_bits' else 'payload'])
            store.commit(self.task, current)
            if 'temporal_after' in current:point['temporal'] = current['temporal_after']
            del self.reserved[key][point['next_chunk']]
            point['next_chunk'] += 1
            point['seconds'] += current['seconds']
            point.update(point_summary(point['errors']+current['errors'], point['frames']+current['frames'],
                                       self.task['config'], self.task['cap'], point.get('temporal')))
            if 'bit_errors' in current:
                for field in ('bit_errors','ber_frames','bit_total'):point[field]=point.get(field,0)+current[field]
            accumulate_diagnostics(point,current)
            if 'measurements' in current:
                from .measurements import merge
                merge(point,current)
            committed += 1
            if point['status'] != 'running':
                self.reserved[key].clear()
                self.buffer[key].clear()
                break
        return committed

    def done(self):
        return all(p['status'] != 'running' for p in self.points.values())


class Engine:
    def __init__(self, store):
        self.store = store
        self.info = hardware()
        self.baseline_cpus = self.info['allowed_cpus']
        default = dict(mode='process', workers=self.info['recommended_workers'], core_count=len(self.baseline_cpus), max_active_sequences=2)
        saved = store.setting('resources')
        existing = saved is not None or bool(store._seqs or store._codes or store._settings)
        self.resources = {**default, 'scheduling': 'legacy' if existing else 'balanced', 'disk_reserve_mib': 256, **(saved or {})}
        if saved != self.resources:
            store.set_setting('resources', self.resources)
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None
        self.contexts, self.pending = {}, {}
        self.pool, self.pool_settings, self.cursor = None, None, 0
        self.isolation_pool = self.isolation_waiting = self.isolation_future = None
        self.error = None
        self.rates={}
        self.job_cursor={}
        self.last_tick=time.monotonic()
        self.last_flush=self.last_tick
        self.last_heartbeat=time.time();self.last_commit_at=None
        self.cpu_percent=0.;self.cpu_per_core=[];self.last_cpu_sample=0
        self.last_progress={}
        self.audit_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='chunk-verifier')
        self.audit_future=None;self.audit_ids=[];self.audit_manual=False
        self.startup_checks=set()
        self.dispatch_count = 0
        self.last_turn, self.last_dispatch = {}, {}
        self.user_service, self.user_estimate = {}, {}
        self.charges = {}
        self.admission_since = {}
        self.owner_by_seq = {}
        self.wake = threading.Event()
        self.admission = None
        self.window_started = 0
        self.window_count = 0
        self.rotating_out = set()
        self.retry_counts, self.disk_recoveries = {}, set()
        self.disk_checked_at = 0
        self.disk_free = shutil.disk_usage(self.store.root).free
        self.disk_guard = {}
        self.dirty_csv = set()
        self.last_csv = 0
        self.published_rates, self.task_progress, self.extension_blockers = {}, {}, {}
        self.disk_latched = False
        self._runtime = {}
        self._publish_runtime()

    def start(self):
        self.store.progress_index.start()
        self.startup_checks={t['id'] for t in self.store.tasks() if t['status'] in ('queued','running','pausing')}
        self.store.recover(audit=False)
        self.pause_unauthorized()
        self.thread = threading.Thread(target=self.loop, name='fer-scheduler', daemon=True)
        self.thread.start()

    def set_resources(self, raw):
        mode = raw.get('mode', 'process')
        if mode not in ('process', 'thread'):
            raise ValueError('执行模式应为 process 或 thread')
        workers = integer(raw.get('workers'), '并行数', 1, min(256, max(1, len(self.baseline_cpus)*2)))
        core_count = integer(raw.get('core_count', len(self.baseline_cpus)), '核心数', 1, len(self.baseline_cpus))
        sequences = integer(raw.get('max_active_sequences', 2), '并发序列数', 1, 100)
        policy = raw.get('scheduling', self.resources['scheduling'])
        if policy not in ('balanced', 'legacy'):
            raise ValueError('调度模式应为 balanced 或 legacy')
        disk_mib = integer(raw.get('disk_reserve_mib', self.resources['disk_reserve_mib']), '磁盘预留 MiB', 64, 1_048_576)
        with self.lock:
            if self.resources['scheduling'] != policy:
                self.admission = None
            self.resources = dict(mode=mode, workers=workers, core_count=core_count, max_active_sequences=sequences,
                                  scheduling=policy, disk_reserve_mib=disk_mib)
            self.store.set_setting('resources', self.resources)
            self.store.event(None, 'resources', '资源配置已更新；调度策略从下次派发生效')
            self._publish_runtime()
            return self.snapshot()

    def busy(self, task_id):
        return task_id in getattr(self.store,'archiving_tasks',()) or task_id in self.audit_ids or any(item[0] == task_id for item in self.pending.values())

    def pause(self, task_id):
        with self.lock:
            task = self.store.get_task(task_id)
            if task['status'] in ('running', 'pausing'):
                self.store.status(task_id, 'pausing')
            elif task['status'] in ('queued','initial_done'):
                self.store.status(task_id, 'paused')
            else:raise ValueError('此任务当前不可暂停，请刷新状态')
            self.store.event(task_id, 'pause_requested', '暂停请求：已提交样本保留，等待当前批次完成')
            return self.store.get_task(task_id)

    def pause_unauthorized(self):
        # Administrative suspension is a safe pause. In-flight batches may commit.
        token=principal.set(None)
        try:
            with self.lock,self.store.lock:
                state=access_state(self.store._settings)
                for row in list(self.store._rows.values()):
                    user=owner(self.store._seqs[row['sequence_id']])
                    if row['status'] in ('running','queued','initial_done') and not is_active(user,state):
                        self.pause(row['id'])
        finally:
            principal.reset(token)

    def pause_sequence(self,identity):
        with self.lock:
            for task in self.store.get_sequence(identity)['tasks']:
                if task['status'] in ('running','queued','initial_done'):self.pause(task['id'])
            return self.store.get_sequence(identity)

    def resume_sequence(self,identity):
        with self.lock:
            tasks=self.store.get_sequence(identity)['tasks']
            if any(t['status'] in ('running','queued','pausing') for t in tasks):raise ValueError('序列仍在运行或暂停处理中，不能同时续跑')
            for task in tasks:
                if task['status'] in ('paused','failed') and not task['chunks_deleted']:self.resume(task['id'])
            return self.store.get_sequence(identity)

    def resume(self, task_id):
        with self.lock:
            task = self.store.get_task(task_id)
            if task['chunks_deleted']:raise ValueError('请先还原归档或重建原始帧再续跑')
            if self.busy(task_id):
                raise ValueError('当前批次尚未结束，请稍后续跑')
            if task['status'] not in ('paused', 'failed'):
                raise ValueError('只能续跑暂停或失败的任务')
            self.retry_counts.pop(task_id, None)
            self.store.verification.invalidate(task_id)
            self.contexts.pop(task_id, None)
            self.store.status(task_id, 'queued')
            self.store.event(task_id, 'resumed', '排队等待增量核验，随后从连续批次前缀继续；采样条件保持不变')
            return self.store.get_task(task_id)

    def update_budgets(self,identity,body,sequence=False):
        with self.lock, self.store.lock:
            tasks=self.store.get_sequence(identity)['tasks'] if sequence else [self.store.get_task(identity)]
            if sequence and body.get('task_ids') is not None:
                tasks=self.store.selected_tasks(identity,body['task_ids'])
            if not tasks:raise ValueError('没有可调整预算的任务')
            if any(t.get('task_type')=='comparison' for t in tasks):
                raise ValueError('对比任务的帧数已固定，请新建对比序列')
            changes=body.get('budget')
            if not isinstance(changes,dict) or not changes or set(changes)-{'min_frames','max_frames','extended_max_frames','auto_extend','adaptive'}:raise ValueError('budget 只能修改帧数、自适应和自动扩展')
            expected=body.get('expected_revisions',{})
            if not isinstance(expected,dict):raise ValueError('expected_revisions 应为对象')
            prepared=[]
            for task in tasks:
                if task['id'] in self.audit_ids and task['id'] not in self.contexts:raise ValueError('任务正在核验，待统计恢复后再调整预算')
                if task['id'] in getattr(self.store,'archiving_tasks',()):raise ValueError('正在归档或还原，暂时无法调整预算')
                if task['chunks_deleted']:raise ValueError('请先还原归档或重建原始帧再调整预算')
                if task['id'] in expected and expected[task['id']]!=task['budget_revision']:raise ValueError('预算已被另一操作更新，请刷新后重试')
                config=self.store.get_task(task['id'])['config']
                config=normalize_config(dict(config,**changes),task['codes'])
                budget={k:config[k] for k in task['budget']}
                cap=budget['extended_max_frames'] if task['stage']=='extended' else budget['max_frames']
                if cap<task['total_frames']:raise ValueError(f"{task['name']} 已提交 {task['total_frames']} 帧，上限不能低于该值")
                prepared.append((task,budget))
            for task,budget in prepared:
                updated=self.store.update_task(task['id'],budget=budget,budget_revision=task['budget_revision']+1)
                context=self.contexts.get(task['id'])
                if context:
                    context.task=updated
                    for point in context.points.values():
                        point.update(point_summary(point['errors'],point['frames'],updated['config'],updated['cap'],point.get('temporal')))
                        if point['status']!='running':
                            key=(point['code_hash'],point['snr_index'])
                            context.reserved[key].clear();context.buffer[key].clear()
                elif task['status'] in ('completed','initial_done') and any(p['status']=='running' for p in updated['points']):
                    self.store.status(task['id'],'queued')
                self.store.publish(task['id'])
                self.store.event(task['id'],'budget_updated','运行预算已调整；已提交样本和随机流保持')
            return [self.store.get_task(t['id']) for t,_ in prepared]

    def _pool_matches(self):
        return self.pool_settings is not None and all(
            self.resources[k] == self.pool_settings[k] for k in ('mode','workers','core_count'))

    def _publish_runtime(self):
        assignments = {}
        for identity, _, _ in self.pending.values():
            assignments[identity] = assignments.get(identity, 0) + 1
        progress = {}
        # HTTP batch creation can insert rows while this read-only view is built.
        for identity, row in self.store._rows.copy().items():
            if identity not in self.last_dispatch and row['status'] not in ('queued','running','pausing'):
                continue
            context = self.contexts.get(identity)
            reserved = sum(sum(parts.values()) for parts in context.reserved.values()) if context else 0
            status = row['status']
            if reserved:
                state = 'computing'
            elif status in ('running','queued'):
                state = ('scheduled' if row['scheduled'] > time.time() else 'verifying' if identity in self.audit_ids
                         else 'disk_wait' if self.disk_guard.get('blocked') else 'rotating')
            else:
                state = status
            progress[identity] = dict(inflight_frames=reserved, last_dispatch_at=self.last_dispatch.get(identity), state=state)
        self.task_progress = progress
        self._runtime = dict(resources=self.resources, effective_resources=self.pool_settings,
            pending=len(self.pending), assignments=assignments,
            isolated_comparison=self.isolation_future in self.pending,
            reconfiguring=self.pool_settings is not None and not self._pool_matches(),
            scheduler_alive=bool(self.thread and self.thread.is_alive()), error=self.error,
            heartbeat_at=self.last_heartbeat, last_commit_at=self.last_commit_at,
            cpu_percent=self.cpu_percent, cpu_per_core=self.cpu_per_core, disk_guard=self.disk_guard,
            activity='error' if self.error else 'computing' if self.pending else
                     'disk_wait' if self.disk_guard.get('blocked') else
                     'verifying' if self.audit_future and not self.audit_future.done() else 'preparing' if self.contexts else 'idle')

    def snapshot(self, include_points=True):
        runtime = dict(self._runtime, verification=self.store.verification.snapshot())
        if include_points:
            runtime.update(task_progress=self.task_progress, extension_blockers=self.extension_blockers)
        return runtime

    def verify_all(self,mode='full'):
        if mode not in ('fast','full'):raise ValueError('校验模式应为 fast 或 full')
        with self.lock:
            if getattr(self.store,'archiving_tasks',None):raise ValueError('正在归档或还原，完成后再校验')
            if getattr(self.store, 'compacting_sequences', None):
                raise ValueError('序列正在整理 chunks，请完成后再开始全库校验')
            if self.stop_event.is_set():raise ValueError('服务正在退出')
            if self.audit_future is not None:raise ValueError('已有校验在进行，请等待完成')
            tasks=self.store.tasks()
            if self.pending or any(t['status'] in ('running','queued','pausing') for t in tasks):raise ValueError('请先暂停活动任务，并等待所有在途批次提交，再开始完整数据校验')
            ids=[t['id'] for t in tasks if not t['chunks_deleted'] or t.get('archive')]
            self.audit_ids=ids;self.audit_manual=True
            self.audit_future=self.audit_pool.submit(self.store.verification.batch,ids,mode,'manual')
            return dict(started=True,tasks=len(ids),mode=mode)

    def sequence_metrics(self,sequence):
        with self.lock:
            identity=sequence['id']
            state=self.rates.get(identity,{})
            samples=state.get('samples',[])
            seconds=sequence['active_seconds']+state.get('unflushed',0)
            average=max(0,sequence['total_frames']-sequence.get('timing_base_frames',0))/seconds if seconds>0 else None
            speed=None
            if len(samples)>1 and samples[-1][0]>samples[0][0]:
                speed=(samples[-1][1]-samples[0][1])/(samples[-1][0]-samples[0][0])
            running=sequence['status'] in ('running','pausing')
            if not running:speed=0.
            remaining=0
            blocked=False
            for task in sequence.get('tasks',[]):
                if task['status']=='completed':continue
                blocked |= task['status'] in ('paused','failed')
                cap=task['config']['extended_max_frames'] if task['config']['auto_extend'] else task['config']['max_frames']
                remaining+=sum(max(0,cap-p['frames']) for p in task['points'] if not task['config'].get('adaptive',True) or not p['precision_met'])
            effective=speed if speed and speed>0 else average if running else None
            eta=remaining/effective if effective and not blocked else None
            return dict(current_frames_per_second=speed,average_frames_per_second=average,active_seconds=seconds,
                remaining_budget_frames=remaining,budget_eta_seconds=0 if sequence['status']=='completed' else eta,
                eta_basis='按当前资源分配及平均速度估计剩余帧数预算；收敛可提前结束',
                eta_status='completed' if sequence['status']=='completed' else 'paused_or_failed' if blocked else 'estimating' if eta is None else 'available')

    def update_rates(self,tasks):
        now=time.monotonic()
        delta=max(0,now-self.last_tick)
        self.last_tick=now
        totals={}
        active=set()
        for task in tasks:
            identity=task['sequence_id']
            totals[identity]=totals.get(identity,0)+task['total_frames']
            if task['status'] in ('running','pausing'):active.add(identity)
        for identity,total in totals.items():
            state=self.rates.setdefault(identity,dict(samples=deque(),unflushed=0,active=False))
            if identity in active:
                if not state['active']:state['samples'].clear()
                state['samples'].append((now,total))
                while len(state['samples'])>2 and state['samples'][1][0]<now-60:state['samples'].popleft()
            if state['active']:state['unflushed']+=delta
            state['active']=identity in active
        if now-self.last_flush>=5 or not active or self.stop_event.is_set():
            with self.store.lock:
                for identity,state in self.rates.items():
                    if state['unflushed']:
                        self.store.add_active_seconds(identity,state['unflushed'])
                        state['unflushed']=0
            self.last_flush=now

    def fail(self, task_id, error):
        context = self.contexts.get(task_id)
        if context:
            context.valid = False
        self.store.status(task_id, 'failed', str(error))
        self.store.event(task_id, 'failed', str(error))
        self.store.publish(task_id)

    def _comparison_pool(self):
        # Keep measurements on one worker across arms. Never change the
        # affinity of the web process to pin an individual worker thread.
        if self.isolation_pool is None:
            if self.resources['mode']=='process':
                self.isolation_pool=ProcessPoolExecutor(max_workers=1,initializer=worker_init,
                    initargs=(self.baseline_cpus[:1],),mp_context=worker_context())
            else:
                self.isolation_pool=ThreadPoolExecutor(max_workers=1,initializer=worker_init,
                    initargs=(None,),thread_name_prefix='comparison-worker')
        return self.isolation_pool

    def _close_comparison_pool(self):
        if self.isolation_pool is not None:
            self.isolation_pool.shutdown(wait=True,cancel_futures=True)
        self.isolation_pool=self.isolation_waiting=self.isolation_future=None

    def configure_pool(self):
        if self.pool and self._pool_matches():
            self.pool_settings = dict(self.resources)
            return
        if self.pending:
            return
        self._close_comparison_pool()
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)
        if hasattr(psutil.Process(), 'cpu_affinity'):
            psutil.Process().cpu_affinity(self.baseline_cpus)
        cpus = self.baseline_cpus[:self.resources['core_count']]
        parameters = dict(max_workers=self.resources['workers'], initializer=worker_init, initargs=(cpus,))
        if self.resources['mode'] == 'process':
            self.pool = ProcessPoolExecutor(**parameters, mp_context=worker_context())
        else:
            self.pool = ThreadPoolExecutor(**parameters, thread_name_prefix='scl-worker')
        self.pool_settings = dict(self.resources)
        for context in self.contexts.values():
            context.workers = self.resources['workers']

    def tick(self):
        with self.lock:
            try:
                self._tick()
                self.error = None
            except Exception as exc:
                self.error = str(exc)
                raise
            finally:
                self._publish_runtime()

    def _tick(self):

        if self.audit_future is not None and self.audit_future.done():
            try:
                audited=self.audit_future.result()
                for identity,result in audited.items():
                    if 'error' in result:self.fail(identity,ValueError(result['error']))
                self.startup_checks.difference_update(self.audit_ids)
            finally:
                self.audit_future=None;self.audit_ids=[];self.audit_manual=False
        self.last_heartbeat=time.time()
        if time.monotonic()-self.last_cpu_sample>=1:
            self.cpu_per_core=psutil.cpu_percent(percpu=True)
            self.cpu_percent=sum(self.cpu_per_core)/len(self.cpu_per_core) if self.cpu_per_core else 0.
            self.last_cpu_sample=time.monotonic()
        self._recently_active = {item[0] for item in self.pending.values()}
        self._collect()
        self._disk_check()
        if self.disk_guard['blocked']:
            return
        with self.store.lock:
            self.store.reload(False)
            rows = dict(self.store._rows)
            priorities = {k: s['priority'] for k, s in self.store._seqs.items()}
        self._finish_contexts(rows)
        groups = {}
        for row in rows.values():
            groups.setdefault(row['sequence_id'], []).append(row)
        self._barriers(rows, groups)
        self._update_activity(groups)
        self._flush_csv(force=self.stop_event.is_set())
        if self.stop_event.is_set():
            return
        self._resume_after_disk(rows)
        if not self.pool and not self.startup_checks and not any(r['status'] in ('queued','running') for r in rows.values()):
            return
        self.configure_pool()
        if not self._pool_matches():
            return
        self._dispatch(rows, priorities)

    def _collect(self):
        for future in [item for item in self.pending if item.done()]:
            if future not in self.pending:
                continue
            task_id, key, chunk = self.pending.pop(future)
            context = self.contexts.get(task_id)
            charge = self.charges.pop(future,None)
            if future.cancelled() or not context or not context.wanted(key, chunk):
                continue
            try:
                result = future.result()
                if charge:
                    user,expected,priority=charge
                    seconds=max(.001,result.get('seconds',expected))
                    self.user_service[user]=max(0.,self.user_service.get(user,0.)+(seconds-expected)/priority)
                    self.user_estimate[user]=.65*expected+.35*seconds
                if (result['task_id'], result['code_hash'], result['snr_index'], result['chunk']) != (task_id, *key, chunk):
                    raise ValueError('worker 身份与任务分配不一致')
                if context.receive(result, self.store):
                    self.dirty_csv.add(task_id)
                    self.last_commit_at = time.time()
            except BrokenProcessPool as exc:
                self._broken_pool(task_id, exc)
            except OSError as exc:
                if exc.errno != errno.ENOSPC and getattr(exc, 'winerror', None) not in (39, 112):
                    self.fail(task_id, exc)
                    continue
                self._defer_disk(task_id)
            except Exception as exc:
                self.fail(task_id, exc)
        for future, (task_id, key, chunk) in list(self.pending.items()):
            context = self.contexts.get(task_id)
            if (not context or not context.wanted(key, chunk)) and future.cancel():
                del self.pending[future]

    def _broken_pool(self, task_id, error):
        affected = {task_id, *(item[0] for item in self.pending.values())}
        for future in self.pending:
            future.cancel()
        self.pending.clear()
        self.charges.clear()
        if self.pool is not None:
            self.pool.shutdown(wait=True, cancel_futures=True)
        self._close_comparison_pool()
        self.pool = self.pool_settings = None
        for identity in affected:
            self.contexts.pop(identity, None)
            row = self.store._rows.get(identity)
            if not row:
                continue
            if row['status'] == 'pausing':
                self.store.status(identity, 'paused')
            if row['status'] != 'running':
                continue
            count = self.retry_counts.get(identity, 0) + 1
            self.retry_counts[identity] = count
            if count > 2:
                self.fail(identity, '进程池异常退出，已用完两次自动重试：' + str(error))
                continue
            self.store.verification.invalidate(identity)
            self.store.status(identity, 'queued')
            self.store.event(identity, 'worker_retry', f'进程池退出，按已提交前缀重试（{count}/2）',
                             level='warning', category='task')

    def _defer_disk(self, identity):
        # The raw commit may have succeeded before its derived counter update.
        # Discard volatile results and re-audit the durable prefix before reuse.
        self.contexts.pop(identity, None)
        self.disk_recoveries.add(identity)
        self.store.verification.invalidate(identity)
        self.disk_checked_at = 0
        self.disk_latched = True

    def _disk_check(self):
        now = time.monotonic()
        if now - self.disk_checked_at >= 1:
            self.disk_free = shutil.disk_usage(self.store.root).free
            self.disk_checked_at = now
        outstanding = sum(sum(sum(v.values()) for v in c.reserved.values()) for c in self.contexts.values())
        # Worst-case sparse SCL record + BER count + bitmap, with container overhead.
        required = (self.resources['disk_reserve_mib'] << 20) + 64 * outstanding + (len(self.pending) << 16)
        if self.disk_latched:
            required += 64 << 20
        blocked = self.disk_free < required
        self.disk_latched = blocked
        self.disk_guard = dict(blocked=blocked, free_bytes=self.disk_free, required_bytes=required,
                               awaiting_audit=len(self.disk_recoveries), reserve_mib=self.resources['disk_reserve_mib'])

    def _resume_after_disk(self, rows):
        for identity in tuple(self.disk_recoveries):
            if self.busy(identity):
                continue
            row = rows.get(identity)
            if row and row['status'] in ('running', 'pausing'):
                self.store.status(identity, 'queued' if row['status'] == 'running' else 'paused')
                rows[identity] = self.store._rows[identity]
                self.startup_checks.add(identity)
                self.store.event(identity, 'disk_recovered', '磁盘空间已恢复，将按已提交前缀核验', category='storage')
            self.disk_recoveries.remove(identity)

    def _finish_contexts(self, rows):
        busy = {item[0] for item in self.pending.values()} | set(self.audit_ids)
        for identity, row in list(rows.items()):
            if row['status'] == 'pausing' and identity not in self.contexts and identity not in busy and identity not in self.disk_recoveries:
                self.store.status(identity, 'paused')
                rows[identity] = self.store._rows[identity]
                self.dirty_csv.add(identity)
                self.store.event(identity, 'paused', '在途批次已处理')
        for identity, context in list(self.contexts.items()):
            row = rows.get(identity)
            if identity in busy:
                continue
            if not row or row['status'] in ('paused', 'failed', 'completed'):
                del self.contexts[identity]
                continue
            if row['status'] == 'pausing':
                state, event, message = 'paused', 'paused', '所有在途批次已处理，可安全导出/删除/续跑'
            elif context.done():
                converged = all(p['precision_met'] for p in context.points.values())
                if row['stage'] == 'initial' and row['budget']['auto_extend'] and not converged:
                    state, event, message = 'initial_done', 'initial_done', '首轮预算结束，等待本序列其他任务结束后扩展'
                else:
                    fixed = not row['budget']['adaptive']
                    state = 'completed'
                    event = 'fixed_complete' if fixed else 'completed' if converged else 'frame_cap'
                    message = '已完成固定帧数' if fixed else '达到精度判据，仿真完成' if converged else '达到最终帧数上限，精度仍未满足'
            else:
                # Release idle decoder/code copies outside the admitted sequences.
                # The per-task receipt still protects the durable prefix at re-entry.
                if self.admission is not None and row['sequence_id'] not in self.admission and not any(context.reserved.values()):
                    del self.contexts[identity]
                continue
            self.store.status(identity, state)
            rows[identity] = self.store._rows[identity]
            self.store.event(identity, event, message, details=dict(frames=sum(p['frames'] for p in context.points.values()),
                                                                    errors=sum(p['errors'] for p in context.points.values())))
            self.dirty_csv.add(identity)
            del self.contexts[identity]

    def _barriers(self, rows, groups):
        blockers = {}
        for sid, jobs in groups.items():
            waiting = [r for r in jobs if r['status'] == 'initial_done']
            if not waiting:
                continue
            outstanding = [r for r in jobs if r['status'] not in ('initial_done', 'completed') and not r.get('archive')]
            if outstanding:
                blockers[sid] = [dict(id=r['id'], name=r['name'], status=r['status']) for r in outstanding]
                continue
            if any(self.busy(r['id']) for r in jobs):
                continue
            with self.store.lock:
                self.store.update_sequence(sid, stage='extended')
                for row in waiting:
                    self.store.status(row['id'], 'queued', stage='extended')
                    rows[row['id']] = self.store._rows[row['id']]
            self.store.event(sid, 'extended', '本序列全部任务首轮结束；仅继续未收敛任务')
        self.extension_blockers = blockers

    def _update_activity(self, groups):
        totals = []
        now = time.monotonic()
        active_ids = self._recently_active | {item[0] for item in self.pending.values()}
        for sid, jobs in groups.items():
            frames = sum(p['frames'] for r in jobs for p in r['points'])
            active = any(r['id'] in active_ids for r in jobs)
            totals.append(dict(sequence_id=sid, status='running' if active else 'idle', total_frames=frames))
            if active and now - self.last_progress.setdefault(sid, now) >= 30:
                errors = sum(p['errors'] for r in jobs for p in r['points'])
                self.last_progress[sid] = now
                self.store.event(sid, 'progress', f'累计提交 {frames:,} 帧，错误 {errors:,}',
                                 details=dict(frames=frames,errors=errors))
        self.update_rates(totals)
        published = {}
        for t in totals:
            sid = t['sequence_id']
            state = self.rates.get(sid, {})
            seq = self.store._seqs.get(sid)
            if not seq:
                continue
            samples = state.get('samples', ())
            elapsed = seq['active_seconds'] + state.get('unflushed', 0)
            speed = None
            if len(samples) > 1 and samples[-1][0] > samples[0][0]:
                speed = (samples[-1][1] - samples[0][1]) / (samples[-1][0] - samples[0][0])
            published[sid] = dict(current_frames_per_second=speed if state.get('active') else 0.,
                                  average_frames_per_second=max(0,t['total_frames']-seq.get('timing_base_frames',0))/elapsed if elapsed else None,
                                  active_seconds=elapsed)
        self.published_rates = published

    def _flush_csv(self, force=False):
        if not self.dirty_csv or (not force and time.monotonic() - self.last_csv < 2):
            return
        with self.store.lock:
            groups = {self.store._paths[i]: i for i in self.dirty_csv if i in self.store._paths}
            for identity in groups.values():
                self.store.publish(identity)
            self.dirty_csv.clear()
        self.last_csv = time.monotonic()

    def _dispatch(self, rows, priorities):
        now = time.time()
        with self.store.verification.lock:
            receipts = set(self.store.verification.receipts)
        compacting = getattr(self.store, 'compacting_sequences', frozenset())
        self.owner_by_seq={sid:owner(s) for sid,s in self.store._seqs.copy().items()}
        self.account_state=access_state(self.store._settings)
        check = [i for i in self.startup_checks if i in rows and rows[i]['status'] == 'paused' and i not in receipts
                 and rows[i]['sequence_id'] not in compacting]
        jobs = []
        for row in rows.values():
            identity = row['id']
            if row['status'] not in ('queued','running') or row['scheduled'] > now or identity in self.disk_recoveries:
                continue
            if not is_active(self.owner_by_seq[row['sequence_id']],self.account_state):
                self.pause(identity)
                continue
            context = self.contexts.get(identity)
            if context and (not context.valid or context.done()):
                continue
            if not context and identity not in receipts:
                if row['sequence_id'] not in compacting:
                    check.append(identity)
                continue
            jobs.append(row)
        if check and not self.audit_future:
            self.audit_ids = check
            self.admission_grace_until=time.monotonic()+.5
            self.audit_manual = False
            self.audit_future = self.audit_pool.submit(self.store.verification.batch, check, 'fast', 'recovery')
        if check:
            # A receipt may arrive partway through recovery. Start a rotation
            # only after all runnable arms have passed verification.
            waiting={rows[i]['sequence_id'] for i in check if isolated(rows[i],self.store._seqs)}
            if waiting:
                jobs=[r for r in jobs if r['sequence_id'] not in waiting]
        if self.isolation_future in self.pending:
            return
        if self.isolation_future is not None:
            self.isolation_future=None
        if self.audit_manual or not jobs or len(self.pending) >= self.resources['workers']:
            return
        jobs.sort(key=lambda r: (-priorities[r['sequence_id']], -r['priority'], r['created'], r['id']))
        balanced = self.resources['scheduling'] == 'balanced'
        users={self.owner_by_seq[j['sequence_id']] for j in jobs}
        users.update(u for u,_,_ in self.charges.values())
        # The verifier issues receipts one task at a time. A large first chunk
        # must not take every thread just because its owner's receipt came first.
        slots=self.resources['workers']
        if check and slots>1 and self.resources['max_active_sequences']>1 and time.monotonic()<getattr(self,'admission_grace_until',0):
            waiting={self.owner_by_seq[rows[i]['sequence_id']] for i in check
                     if rows[i]['status'] in ('queued','running')}-users
            slots-=min(len(waiting),slots-1,self.resources['max_active_sequences']-1)
            users.update(waiting)
        low=min((self.user_service[u] for u in users if u in self.user_service),default=0.)
        self.user_service={u:self.user_service.get(u,low)-low for u in users}
        self.shared=len(users)>1
        while len(self.pending) < slots and jobs:
            # Only the chosen comparison group gets one isolated chunk.
            # Re-enter normal weighted scheduling as soon as it finishes.
            row=None
            if self.isolation_waiting:
                row=next((j for j in jobs if j['sequence_id']==self.isolation_waiting),None)
                self.isolation_waiting=None
            if row is None:
                row = self._select(jobs, priorities, balanced)
            if row is None:
                break
            exclusive=isolated(row,self.store._seqs)
            if exclusive:
                sid=row['sequence_id']
                if self.pending:
                    self.isolation_waiting=sid
                    break
                plan=self.store._seqs[sid]['comparison']
                row=min((j for j in jobs if j['sequence_id']==sid),key=lambda j:rotation(j,plan))
            identity = row['id']
            context = self.contexts.get(identity)
            if not context:
                task = self.store.get_task(identity)
                if task['status'] not in ('queued','running') or not self.store.verification.ready(task):
                    if task['status'] in ('queued','running'):
                        self.store.verification.invalidate(identity)
                    jobs.remove(row)
                    continue
                if task['status'] == 'queued':
                    task = self.store.status(identity, 'running')
                    self.store.event(identity, 'running', '进入共享动态任务池')
                context = self.contexts[identity] = Sequence(task, self.resources['workers'])
            reservation = context.reserve()
            if not reservation:
                jobs.remove(row)
                continue
            key, chunk, count = reservation
            available_at_commit = self.disk_guard['required_bytes'] + count * 64 + (1 << 16)
            if available_at_commit > self.disk_free:
                del context.reserved[key][chunk]
                self.disk_guard = dict(self.disk_guard, blocked=True, required_bytes=available_at_commit)
                break
            try:
                start_frame = context.points[key]['frames'] + sum(n for k,n in context.reserved[key].items() if k < chunk)
                executor=self._comparison_pool() if exclusive else self.pool
                future = executor.submit(run_chunk, identity, context.codes[key[0]], context.task['config'], key[1], chunk, count, start_frame)
                self.pending[future] = identity, key, chunk
                user=self.owner_by_seq[row['sequence_id']]
                expected=self.user_estimate.get(user,.025)
                priority=weight(user,self.account_state)
                self.charges[future]=(user,expected,priority)
                self.user_service[user]+=expected/priority
                if hasattr(future,'add_done_callback'):
                    future.add_done_callback(lambda _:self.wake.set())
                self.dispatch_count += 1
                self.last_turn[identity] = self.dispatch_count
                self.last_dispatch[identity] = time.time()
                self.disk_guard = dict(self.disk_guard, required_bytes=available_at_commit)
                if exclusive:
                    self.isolation_future=future
                    break
            except BrokenProcessPool as exc:
                self._broken_pool(identity, exc)
                break
            except Exception as exc:
                self.fail(identity, exc)
                break

    def _select(self, jobs, priorities, balanced):
        # A task is one code / SNR / L / channel point. Reservations include
        # completed out-of-order results that have not reached the durable prefix.
        ranked = []
        for row in jobs:
            identity = row['id']
            context = self.contexts.get(identity)
            point = row['points'][0]
            cap = row['budget']['extended_max_frames'] if row['stage'] == 'extended' else row['budget']['max_frames']
            effective = point['frames']
            if context:
                outstanding = next(iter(context.reserved.values()))
                if len(outstanding) >= context.workers:
                    continue
                effective = next(iter(context.points.values()))['frames'] + sum(outstanding.values())
            if effective >= cap and context:
                continue
            last = self.last_turn.get(identity, 0)
            rank = (effective, last, -priorities[row['sequence_id']], -row['priority'], row['created'], identity)
            ranked.append((rank, row))
        if not ranked:
            return None
        limit = self.resources['max_active_sequences']
        busy = {self.contexts[i].task['sequence_id'] for i,_,_ in self.pending.values() if i in self.contexts}
        candidates = {row['sequence_id'] for _,row in ranked} | busy
        if getattr(self,'shared',False):
            return self._select_shared(ranked,busy,limit,balanced)
        if balanced:
            live = {r['sequence_id'] for r in jobs} | busy
            target = self.admission
            if (target is None or not target.issubset(live) or len(target) != min(len(live), limit)
                    or (not (self.rotating_out & busy) and self.dispatch_count - self.window_started >= self.resources['workers'])):
                self.window_started = self.dispatch_count
                self.window_count += 1
                oldest = self.window_count % 8 == 0
                ordered = sorted(ranked, key=lambda v: (v[0][1], v[0]) if oldest else v[0])
                target = set()
                for _, row in ordered:
                    target.add(row['sequence_id'])
                    if len(target) == limit:
                        break
                self.admission = target
                self.rotating_out = busy - target
            available = [(rank,r) for rank,r in ranked if r['sequence_id'] in target and
                         (r['sequence_id'] in busy or len(busy) < limit)]
            if not available and not (busy - target):
                # Targets may have reached their budgets with their last chunks
                # still in flight. Admit a ready group if a sequence slot is free.
                available = [(rank,r) for rank,r in ranked if r['sequence_id'] in busy or len(busy) < limit]
                if available:
                    self.admission = None
            if not available:
                return None
            oldest = (self.dispatch_count + 1) % 8 == 0
            return min(available, key=lambda v: (v[0][1], v[0]) if oldest else v[0])[1]
        # Preserve admission until the admitted sequences have exhausted their work.
        target = (self.admission or set()).intersection(candidates)
        if len(target) > limit:
            target = set()
        target.update(busy)
        for row in jobs:
            if len(target) >= limit:
                break
            target.add(row['sequence_id'])
        self.admission = target
        groups = {}
        for _, row in ranked:
            sid = row['sequence_id']
            if sid in target and (sid in busy or len(busy) < limit):
                groups.setdefault(sid, []).append(row)
        if not groups:
            return None
        ids = list(groups)
        position = self.cursor % len(ids)
        sid = ids[position]
        self.cursor = (position + 1) % len(ids)
        group = groups[sid]
        index = self.job_cursor.get(sid,0) % len(group)
        self.job_cursor[sid] = (index + 1) % len(group)
        return group[index]

    def _select_shared(self, ranked, busy, limit, balanced):
        # Estimate in-flight service at dispatch, then bill actual worker time.
        # Ranking owners before tasks prevents a large sweep from earning extra slots.
        available={}
        for rank,row in ranked:
            user=self.owner_by_seq[row['sequence_id']]
            available.setdefault(user,[]).append((rank,row))
        def service(user):
            return (self.user_service.get(user,0.),-weight(user,self.account_state),user)
        user=min(available,key=service)
        oldest=(self.dispatch_count+1)%8==0
        def score(item):
            rank,row=item
            if oldest:return rank[1],rank
            return rank if balanced else (rank[2],rank[3],rank[1],rank[0],rank[4],rank[5])
        def sequence(item):
            return item[1]['sequence_id']
        self.admission_since={sid:n for sid,n in self.admission_since.items() if sid in busy}
        preferred=min(available[user],key=score)
        if sequence(preferred) not in busy and len(busy)>=limit:
            # Let each admitted sequence fill a first wave. Then drain enough
            # slots for the next eligible owner even if legacy policy is selected.
            active=[item for item in ranked if sequence(item) in busy and
                    self.dispatch_count-self.admission_since.get(sequence(item),0)<self.resources['workers']]
            if not active:
                self.rotating_out=busy.copy()
                return None
            preferred=min(active,key=lambda x:(service(self.owner_by_seq[sequence(x)]),score(x)))
        sid=sequence(preferred)
        self.admission_since.setdefault(sid,self.dispatch_count)
        self.admission=None
        self.rotating_out=set()
        return preferred[1]

    def loop(self):
        while not self.stop_event.is_set() or self.pending:
            try:
                self.tick()
            except Exception as exc:
                self.error = str(exc)
                self.store.event(None, 'scheduler_error', str(exc))
            # Workers wake the scheduler as soon as a result is ready. The
            # timeout remains for future reservations, UI requests and disk checks.
            self.wake.wait(.15)
            self.wake.clear()
        self._close_comparison_pool()
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)

        if hasattr(psutil.Process(), 'cpu_affinity'):
            psutil.Process().cpu_affinity(self.baseline_cpus)

    def stop(self):
        self.stop_event.set()
        self.wake.set()
        self.store.verification.cancel.set()
        if self.thread:
            self.thread.join() # Safe exit must finish every in-flight chunk and durable commit.
        self._close_comparison_pool()
        self.audit_pool.shutdown(wait=True,cancel_futures=True)
        self.store.verification.flush()
        self.store.progress_index.close()

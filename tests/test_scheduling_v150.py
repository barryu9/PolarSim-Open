"""Scheduling invariants use controllable worker completions and the production store."""
from collections import Counter
import io
import numpy as np
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from types import SimpleNamespace
import time

from polar_sim.engine import Engine
from polar_sim.store import Store


class ControlledPool:
    def submit(self, fn, *args):
        future = Future()
        future.set_running_or_notify_cancel()
        future.work = fn, args
        return future

    def shutdown(self, **kwargs):
        pass


def model(root, monkeypatch, *, workers=2, limit=2, sizes=(1,1,1), cap=256):
    store = Store(root)
    engine = Engine(store)
    assert engine.resources['scheduling'] == 'balanced'
    engine.set_resources(dict(mode='thread', workers=workers, core_count=1, max_active_sequences=limit))
    def configure():
        engine.pool = engine.pool or ControlledPool()
        engine.pool_settings = dict(engine.resources)
    monkeypatch.setattr(engine, 'configure_pool', configure)
    code = store.import_codes(dict(N=16, profile=list(range(8,16)), family='polar', name='scheduler'))[0]
    sequences = []
    tasks = []
    for i, count in enumerate(sizes):
        sid = store.create_sequence('experiment ' + str(i))['id']
        sequences.append(sid)
        tasks.extend(store.create_batch(sid,[code['code_hash']],[2],
            dict(snrs=list(range(count)), seed=55, chunk_size=8,batch_size=8,
                 min_frames=1,max_frames=cap,extended_max_frames=cap,adaptive=False,auto_extend=False)))
    store.verification.batch([r['id'] for r in tasks])
    return store,engine,sequences,tasks


def complete(engine):
    for future in list(engine.pending):
        fn, args = future.work
        future.set_result(fn(*args))
    engine.tick()


def test_global_fair_across_sequence_limit_and_backfill(tmp_path, monkeypatch):
    store,e,sids,tasks = model(tmp_path,monkeypatch,workers=4,limit=2,sizes=(2,2,2))
    e.tick()
    seen = Counter()
    for _ in range(10):
        seen.update(task for task,_,_ in e.pending.values())
        assert len(e.pending) == 4
        assert len({store._rows[task]['sequence_id'] for task,_,_ in e.pending.values()}) <= 2
        complete(e)
    totals = [store._rows[t['id']]['points'][0]['frames'] for t in tasks]
    assert min(totals) > 0 and max(totals)-min(totals) <= 2*8
    assert set(seen) == {t['id'] for t in tasks}
    for task in tasks[:-1]:
        if store._rows[task['id']]['status'] in ('queued','running'):
            e.pause(task['id'])
    complete(e)
    assert len(e.pending)==4 and {item[0] for item in e.pending.values()} == {tasks[-1]['id']}
    e.stop_event.set()
    complete(e)
    e.stop()


def test_switch_policy_while_running_preserves_pool_and_seed(tmp_path, monkeypatch):
    store,e,sids,tasks = model(tmp_path,monkeypatch,workers=2,limit=1)
    e.tick()
    original_pool = e.pool
    old = dict(e.pending)
    e.set_resources(dict(e.resources, scheduling='legacy'))
    assert old == e.pending and e.pool is original_pool
    complete(e)
    assert len({store._rows[id]['sequence_id'] for id,_,_ in e.pending.values()}) <= 1
    assert e.resources['scheduling'] == Engine(Store(tmp_path)).resources['scheduling']
    assert all(t['document']['sampling_hash']==store._rows[t['id']]['document']['sampling_hash'] for t in tasks)
    e.stop_event.set()
    complete(e);e.stop()


def test_worker_crash_retries_exact_prefix_and_validates_integrity(tmp_path, monkeypatch):
    store,e,sids,tasks = model(tmp_path,monkeypatch,workers=2,limit=1,sizes=(1,),cap=32)
    identity = tasks[0]['id']
    e.tick();complete(e)
    prefix = store._rows[identity]['points'][0]['frames']
    assert prefix==16
    pending=next(iter(e.pending))
    pending.set_exception(BrokenProcessPool('worker exited'))
    e.tick()
    assert e.retry_counts[identity]==1 and store._rows[identity]['points'][0]['frames']==prefix
    if e.audit_future: e.audit_future.result(timeout=10)
    e.tick()
    assert {job[2] for job in e.pending.values()} == {2,3}
    complete(e)
    assert store.get_task(identity)['total_frames']==32
    assert store.audit_task(identity)['chunks']==4
    assert store.get_task(identity)['status']=='completed'
    e.stop()


def test_failed_data_and_manual_pause_block_extension_with_reason(tmp_path,monkeypatch):
    store,e,sids,tasks = model(tmp_path,monkeypatch,workers=1,limit=1,sizes=(2,))
    a,b=tasks
    store.status(a['id'],'initial_done')
    e.tick()
    f=next(iter(e.pending))
    f.set_exception(ValueError('sampling_hash mismatch'))
    e.tick()
    assert store.get_task(b['id'])['status']=='failed' and not e.retry_counts
    assert e.snapshot()['extension_blockers'][sids[0]]==[dict(id=b['id'],name=b['name'],status='failed')]
    e.stop()


def test_disk_backpressure_and_legacy_upgrade_default(tmp_path,monkeypatch):
    old=Store(tmp_path/'old')
    old.create_sequence('pre-upgrade')
    assert Engine(old).resources['scheduling']=='legacy'
    store,e,sids,tasks = model(tmp_path/'new',monkeypatch,workers=1,sizes=(1,))
    free=[128<<20]
    monkeypatch.setattr('polar_sim.engine.shutil.disk_usage',lambda path:SimpleNamespace(free=free[0]))
    e.tick()
    assert not e.pending and e.snapshot()['activity']=='disk_wait'
    free[0]=1<<30
    e.disk_checked_at=0
    e.tick()
    assert e.pending and e.snapshot()['task_progress'][tasks[0]['id']]['inflight_frames']==8
    e.stop_event.set()
    complete(e);e.stop()


def test_broken_pool_stops_after_two_retries(tmp_path,monkeypatch):
    store,e,_,tasks=model(tmp_path,monkeypatch,workers=1,sizes=(1,))
    identity=tasks[0]['id']
    e.tick()
    for _ in range(3):
        next(iter(e.pending)).set_exception(BrokenProcessPool('lost'))
        e.tick()
        if e.audit_future:e.audit_future.result(timeout=10)
        e.tick()
    assert not e.pending and store.get_task(identity)['status']=='failed'
    assert store.get_task(identity)['total_frames']==0
    e.stop()

def crash_one_process(*args):
    """Spawn-importable test worker for a real abrupt process-pool exit."""
    import os
    from pathlib import Path
    from polar_sim.decoder import run_chunk
    marker = Path(os.environ['POLARSIM_TEST_CRASH_MARKER'])
    if args[4] == 1 and not marker.exists():
        marker.touch(exist_ok=False)
        os._exit(21)
    return run_chunk(*args)


def test_real_process_crash_replays_uncommitted_chunk(tmp_path,monkeypatch):
    from polar_sim.decoder import run_chunk
    from polar_sim.engine import Engine
    store = Store(tmp_path/'data')
    engine = Engine(store)
    engine.set_resources(dict(engine.resources,mode='process',workers=1,core_count=1))
    code = store.import_codes(dict(N=16, profile=list(range(8,16)), family='polar', name='crash'))[0]
    sid = store.create_sequence('actual lost process')['id']
    cfg = dict(snrs=[1],seed=71,chunk_size=8,batch_size=4,min_frames=1,max_frames=32,
               extended_max_frames=32,adaptive=False,auto_extend=False)
    task = store.create_batch(sid,[code['code_hash']],[2],cfg)[0]
    expected = [run_chunk(task['id'],code,task['config'],0,i,8,i*8) for i in range(4)]
    monkeypatch.setenv('POLARSIM_TEST_CRASH_MARKER', str(tmp_path/'crash-once'))
    monkeypatch.setattr('polar_sim.engine.run_chunk',crash_one_process)
    engine.start()
    try:
        deadline=time.monotonic()+60
        while store.get_task(task['id'])['status'] not in ('completed','failed') and time.monotonic()<deadline:
            time.sleep(.1)
        recovered=store.get_task(task['id'])
        assert recovered['status']=='completed', (recovered['status'],engine.snapshot(),recovered['error'])
        assert engine.retry_counts[task['id']]==1 and recovered['total_frames']==32
        for field in ['errors','bit_errors','scl_pruned','scl_competition']:
            assert recovered['points'][0][field] == sum(out[field] for out in expected)
        assert store.audit_task(task['id'])['chunks']==4
        for i,out in enumerate(expected):
            record=store.chunk_record(task['id'],i)
            with np.load(io.BytesIO(record.archive_bytes()),allow_pickle=False) as data:
                np.testing.assert_array_equal(data['packed_errors'],out['packed'])
                np.testing.assert_array_equal(data['bit_errors'],out['packed_bit_errors'])
                for name in data['scl_errors'].dtype.names:
                    np.testing.assert_array_equal(data['scl_errors'][name],out['scl_records'][name])
    finally:
        engine.stop()

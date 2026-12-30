"""Check web confirmation boundaries, reader isolation and recovery of maintenance jobs."""
import hashlib
import json
import threading
import time

from fastapi.testclient import TestClient
import pytest

from legacy_chunks import legacy_files
from polar_sim.compact_jobs import ACTIVE
from polar_sim.web import create_app
from test_dev_core import auth, commit, point


API = '/api/compactions/jobs'


def sample(store, count=1):
    _, sequence, tasks = point(store, snrs=tuple(range(count)))
    for task in tasks:
        commit(store, task)
        legacy_files(store, task['id'])
    return sequence, tasks


def wait(jobs, key):
    until = time.monotonic()+15
    while time.monotonic() < until:
        row = jobs.get(key)
        if row['status'] not in ACTIVE:
            return row
        time.sleep(.01)
    pytest.fail(str(row))


def original_paths(store, task):
    marker = store.task_dir(task['id'])/'chunks'/(task['id']+'_00000000.json')
    return [marker, marker.with_suffix('.npz')]


def approval(job):
    return dict(confirmation_token=job['confirmation_token'],sequence_ids=job['sequence_ids'])


def test_job_confirmation_scope_one_shot_and_keep_then_resume(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store
    s,(t,)=sample(store)
    paths = original_paths(store,t)
    original={path:hashlib.sha256(path.read_bytes()).digest() for path in paths}
    with TestClient(app) as c:
        assert c.post(API,json={'sequence_ids':[s['id']]}).status_code==401
        auth(c,app)
        def organize():
            r=c.post(API,json={'sequence_ids':[s['id']]})
            assert r.status_code==202,r.text
            j=wait(app.state.compact_jobs,r.json()['id'])
            assert j['status']=='awaiting_confirmation',j
            assert j['source_files']==2 and j['frames']==8 and j['segments']==1
            return j
        first=organize()
        assert c.post(f"{API}/{first['id']}/keep-originals",json={}).json()['status']=='kept'
        assert not c.post(f"{API}/{first['id']}/delete-originals",json=approval(first)).is_success
        second=organize()
        url=f"{API}/{second['id']}/delete-originals"
        other=store.create_sequence('different selection')['id']
        assert not c.post(url,json=dict(approval(second),sequence_ids=[other])).is_success
        assert not c.post(url,json=dict(approval(second),confirmation_token=first['confirmation_token'])).is_success
        assert all(hashlib.sha256(p.read_bytes()).digest()==original[p] for p in paths)
        commit(store,t,i=1)
        assert c.post(url,json=approval(second)).status_code==202
        finished=wait(app.state.compact_jobs,second['id'])
        assert finished['status']=='completed' and finished['deleted_files']==2,finished
        assert not c.post(url,json=approval(second)).is_success
        assert not any(p.exists() for p in paths)
        assert store.audit_task(t['id'],'full')['chunks']==2
        commit(store,t,i=2)
        assert store.get_task(t['id'])['total_frames']==24


def test_cross_task_preflight_detects_changes_before_any_delete(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store; jobs=app.state.compact_jobs
    s,tasks=sample(store,2)
    try:
        row=wait(jobs,jobs.submit([s['id']])['id'])
        assert row['status']=='awaiting_confirmation',row
        paths=[p for t in tasks for p in original_paths(store,t)]
        with paths[-1].open('ab') as f:
            f.write(b'changed after verification')
        jobs.confirm(row['id'],row['confirmation_token'],row['sequence_ids'])
        stopped=wait(jobs,row['id'])
        assert stopped['status']=='failed' and not stopped['confirmation_token']
        assert all(p.exists() for p in paths)
    finally:
        jobs.close()


def test_running_worker_commits_while_prefix_copied_and_deleted(tmp_path,monkeypatch):
    from polar_sim import compaction
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store; jobs=app.state.compact_jobs
    s,(task,)=sample(store)
    store.status(task['id'],'running')
    enter,leave=threading.Event(),threading.Event()
    original=compaction._step
    def gate(done,total,progress,cancel):
        if done==0 and not enter.is_set():
            enter.set()
            assert leave.wait(8)
        original(done,total,progress,cancel)
    monkeypatch.setattr(compaction,'_step',gate)
    try:
        key=jobs.submit([s['id']])['id']
        assert enter.wait(5)
        commit(store,task,i=1)
        leave.set()
        row=wait(jobs,key)
        assert row['status']=='awaiting_confirmation' and row['frames']==8,row
        enter.clear();leave.clear()
        jobs.confirm(key,row['confirmation_token'],row['sequence_ids'])
        assert enter.wait(5)
        commit(store,task,i=2)
        leave.set()
        assert wait(jobs,key)['status']=='completed'
        assert store.get_task(task['id'])['total_frames']==24
        assert store.audit_task(task['id'],'full')['chunks']==3
    finally:
        leave.set()
        jobs.close()


def test_submit_while_store_busy_and_block_only_raw_readers(tmp_path,monkeypatch):
    from polar_sim import compaction
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store; jobs=app.state.compact_jobs
    s,(t,)=sample(store)
    enter,leave=threading.Event(),threading.Event()
    real=compaction.compact_task
    def held(*args):
        enter.set()
        assert leave.wait(10)
        return real(*args)
    monkeypatch.setattr(compaction,'compact_task',held)
    with TestClient(app) as c:
        auth(c,app)
        with store.lock:
            response=c.post(API,json={'sequence_ids':[s['id']]})
            assert response.status_code==202
        key=response.json()['id']
        assert enter.wait(5)
        try:
            assert c.get('/api/health').is_success
            assert c.get('/api/live/sequences').is_success
            raw=f"/api/tasks/{t['id']}/chunks?code_hash={t['codes'][0]['code_hash']}&snr_index=0"
            assert c.get(raw).status_code==400
            assert c.post(API,json={'sequence_ids':[s['id']]}).status_code==400
            assert c.post('/api/verification/start',json={'mode':'full'}).status_code==400
            assert c.post('/api/delete-intents',json={'kind':'task','id':t['id']}).status_code==400
            queued=c.post('/api/backups/jobs',json={'sequence_ids':[s['id']]}).json()
            until=time.monotonic()+5
            while time.monotonic()<until:
                backup=app.state.backup_jobs.get(queued['id'])
                if backup['status']=='failed':break
                time.sleep(.01)
            assert backup['status']=='failed' and '整理' in backup['error'],backup
            assert c.post(f'{API}/{key}/cancel',json={}).is_success
        finally:
            leave.set()
        assert wait(jobs,key)['status']=='cancelled'
        assert c.get(raw).is_success


def test_persisted_receipt_and_interrupted_delete_never_auto_cleanup(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store; jobs=app.state.compact_jobs
    s,(t,)=sample(store)
    row=wait(jobs,jobs.submit([s['id']])['id'])
    assert row['status']=='awaiting_confirmation',row
    jobs.close()
    # Reopening retains the verified review; a service crash in the separate
    # deletion operation requires fresh verification/consent even if files remain.
    another=create_app(tmp_path,start_engine=False)
    jobs=another.state.compact_jobs
    assert jobs.get(row['id'])['confirmation_token']==row['confirmation_token']
    jobs.close()
    path=jobs.directory/(row['id']+'.json')
    state=json.loads(path.read_text(encoding='utf-8'))
    state.update(status='deleting',confirmation_token=None)
    path.write_text(json.dumps(state),encoding='utf-8')
    third=create_app(tmp_path,start_engine=False)
    try:
        result=third.state.compact_jobs.get(row['id'])
        assert result['status']=='interrupted' and not result['confirmation_token']
        assert all(p.exists() for p in original_paths(store,t))
        with pytest.raises(ValueError):
            third.state.compact_jobs.confirm(row['id'],row['confirmation_token'],row['sequence_ids'])
    finally:
        third.state.compact_jobs.close()

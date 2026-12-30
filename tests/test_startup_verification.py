"""Fast startup, incremental recovery, full checks and immutable raw history."""
from copy import deepcopy
import json,threading,time
import pytest
from fastapi.testclient import TestClient
from polar_sim.store import Store
from polar_sim.engine import Engine
from polar_sim.verification import Cancelled
from polar_sim.web import create_app
from test_dev_core import point,commit,auth

def history(root,count=6,Ls=(4,)):
    store=Store(root);code,seq,tasks=point(store,Ls=Ls)
    for task in tasks:
        store.update_task(task['id'],budget=dict(min_frames=8,max_frames=count*8+8,extended_max_frames=count*8+8,adaptive=False,auto_extend=False))
        for i in range(count):commit(store,task,i)
        from legacy_chunks import legacy_files
        legacy_files(store,task['id'])
    return store,code,seq,[store.get_task(t['id']) for t in tasks]

def raw(store):return {p:p.read_bytes() for p in store.root.rglob('*') if p.is_file() and ('chunks' in p.parts or p.name=='code.json')}
def unchanged(before):assert all(p.read_bytes()==b for p,b in before.items())

def test_first_upgrade_only_tail_then_reuses_prefix(tmp_path):
    store,_,_,tasks=history(tmp_path);t=tasks[0];before=raw(store)
    a=store.audit_task(t['id'],'fast');assert (a['metadata_read'],a['archives_checked'],a['reused'])==(6,2,0)
    b=Store(tmp_path).audit_task(t['id'],'fast');assert (b['metadata_read'],b['archives_checked'],b['reused'])==(2,2,4)
    c=store.audit_task(t['id'],'full');assert (c['archives_checked'],c['reused'])==(6,0)
    unchanged(before)

@pytest.mark.parametrize('change',['archive','marker','missing_archive','missing_tail','corrupt_cache'])
def test_cache_changes_missing_tail_and_corruption(tmp_path,change):
    store,code,_,tasks=history(tmp_path);t=tasks[0];store.audit_task(t['id'],'fast')
    marker=store.chunk_marker(t['id'],code['code_hash'],0,0)
    if change=='archive':marker.with_suffix('.npz').write_bytes(b'changed')
    if change=='marker':
        meta=json.loads(marker.read_text());meta['sampling_hash']='wrong';marker.write_text(json.dumps(meta))
    if change=='missing_archive':marker.with_suffix('.npz').unlink()
    if change=='missing_tail':
        tail=store.chunk_marker(t['id'],code['code_hash'],0,5);tail.unlink();tail.with_suffix('.npz').unlink()
    if change=='corrupt_cache':store.verification.cache_path(t['id']).write_text('{invalid')
    cold=Store(tmp_path)
    if change=='corrupt_cache':assert cold.audit_task(t['id'],'fast')['metadata_read']==6
    else:
        with pytest.raises(ValueError):cold.audit_task(t['id'],'fast')
        assert cold.get_task(t['id'])['total_frames']==48

def test_crash_before_counters_and_orphan_archive_recovered(tmp_path):
    store,code,_,tasks=history(tmp_path);t=tasks[0];before=raw(store)
    store.update_task(t['id'],points=[dict(code_hash=code['code_hash'],snr_index=0,frames=0,errors=0,next_chunk=0,seconds=0.)])
    orphan=store.chunk_marker(t['id'],code['code_hash'],0,6).with_suffix('.npz');orphan.write_bytes(b'uncommitted')
    cold=Store(tmp_path);cold.audit_task(t['id'],'fast');p=cold.get_task(t['id'])['points'][0]
    assert p['frames']==p['ber_frames']==p['scl_frames']==48 and p['next_chunk']==6
    assert orphan.read_bytes()==b'uncommitted';unchanged(before)

def test_commit_receipt_and_cache_flush(tmp_path):
    store,_,_,tasks=history(tmp_path);t=tasks[0];store.audit_task(t['id'],'fast')
    assert store.verification.ready(store.get_task(t['id']))
    commit(store,t,6);assert store.verification.ready(store.get_task(t['id']))
    store.verification.flush();a=Store(tmp_path).audit_task(t['id'],'fast')
    assert a['reused']==5 and a['archives_checked']==2

def test_shared_group_enumerated_once_and_cancel(tmp_path,monkeypatch):
    import polar_sim.verification as module
    store,_,_,tasks=history(tmp_path,Ls=(4,8));original=module.inventory;calls=[]
    def counted(folder):calls.append(folder);return original(folder)
    monkeypatch.setattr(module,'inventory',counted)
    results=store.verification.batch([t['id'] for t in tasks]);assert len(calls)==1
    assert all(r['archives_checked']==2 for r in results.values())
    store.verification.cancel.set();store.verification.batch([t['id'] for t in tasks]);assert store.verification.snapshot()['status']=='cancelled'

def test_legacy_unknown_metrics_remain_unknown(tmp_path):
    store,_,_,tasks=history(tmp_path,count=0);t=tasks[0]
    from polar_sim.decoder import run_chunk
    from polar_sim.scl_diagnostics import COUNTERS
    r=run_chunk(t['id'],t['codes'][0],t['config'],0,0,8)
    for k in [*COUNTERS,'scl_records','scl_diagnostics_version','scl_kernel_sha256','bit_errors','ber_frames','bit_total','packed_bit_errors']:r.pop(k)
    store.commit(t,r);store.audit_task(t['id'],'fast');p=store.get_task(t['id'])['points'][0]
    assert p.get('BER') is None and 'scl_frames' not in p

def test_completed_skip_and_web_responsive_during_recovery(tmp_path,monkeypatch):
    store,_,_,tasks=history(tmp_path,Ls=(4,8));done,queued=tasks
    store.status(done['id'],'completed');store.status(queued['id'],'running')
    app=create_app(tmp_path,start_engine=True);engine=app.state.engine
    engine.set_resources(dict(mode='thread',workers=1,core_count=1,max_active_sequences=1))
    entered=threading.Event();release=threading.Event();calls=[];original=app.state.store.verification.audit
    def slow(identity,*args,**kw):
        calls.append(identity);entered.set();assert release.wait(10);return original(identity,*args,**kw)
    monkeypatch.setattr(app.state.store.verification,'audit',slow)
    before=raw(store)
    with TestClient(app) as client:
        try:
            assert entered.wait(5);auth(client,app)
            start=time.monotonic();assert client.get('/api/system').is_success;assert time.monotonic()-start<2
            assert engine.snapshot()['activity']=='verifying' and not engine.pending
            assert engine.busy(queued['id']);assert done['id'] not in calls
            engine.pause(queued['id']);release.set()
            until=time.monotonic()+5
            while engine.audit_future and time.monotonic()<until:time.sleep(.05)
            assert app.state.store.get_task(queued['id'])['status']=='paused' and not engine.pending
        finally:release.set()
    unchanged(before)

def test_manual_full_auth_idle_guard_and_error_progress(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store;_,_,_,tasks=history(tmp_path);store.reload(True);t=tasks[0]
    with TestClient(app) as client:
        assert client.get('/api/verification').status_code==401
        auth(client,app)
        assert '/startup-v121.js' in client.get('/').text
        assert client.get('/startup-v121.js').is_success
        store.status(t['id'],'queued');r=client.post('/api/verification/start',json=dict(mode='full'));assert r.status_code==400
        store.status(t['id'],'paused');r=client.post('/api/verification/start',json=dict(mode='full'));assert r.is_success,r.text
        assert client.post('/api/verification/start',json=dict(mode='full')).status_code==400
        app.state.engine.audit_future.result(timeout=10)
        v=client.get('/api/verification').json();assert v['status']=='completed' and v['archives_checked']==6
        assert store.get_task(t['id'])['status']=='paused'

def test_directory_error_is_reported_without_stuck_progress(tmp_path,monkeypatch):
    import polar_sim.verification as module
    store,_,_,tasks=history(tmp_path,count=0)
    monkeypatch.setattr(module,'inventory',lambda _:(_ for _ in ()).throw(PermissionError('denied')))
    r=store.verification.batch([tasks[0]['id']]);assert 'denied' in r[tasks[0]['id']]['error']
    assert store.verification.snapshot()['status']=='failed'

def test_full_detects_damage_with_preserved_size_and_timestamp(tmp_path):
    import os
    store,code,_,tasks=history(tmp_path);t=tasks[0];store.audit_task(t['id'],'fast')
    archive=store.chunk_marker(t['id'],code['code_hash'],0,0).with_suffix('.npz');stat=archive.stat()
    data=bytearray(archive.read_bytes());data[20]^=1;archive.write_bytes(data);os.utime(archive,ns=(stat.st_atime_ns,stat.st_mtime_ns))
    assert Store(tmp_path).audit_task(t['id'],'fast')['reused']==4
    with pytest.raises(ValueError,match='哈希'):Store(tmp_path).audit_task(t['id'],'full')

def test_disposable_cache_write_failure_does_not_stop_recovery(tmp_path,monkeypatch):
    store,_,_,tasks=history(tmp_path);t=tasks[0]
    monkeypatch.setattr(store.verification,'persist',lambda _:(_ for _ in ()).throw(PermissionError('cache unavailable')))
    assert store.audit_task(t['id'],'fast')['archives_checked']==2
    assert store.verification.ready(store.get_task(t['id']))

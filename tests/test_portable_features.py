import hashlib
import io
import json
import math
import time
import zipfile
from copy import deepcopy
import numpy as np
import pytest
from fastapi.testclient import TestClient
from polar_sim.crc_catalog import suggestions
from polar_sim.model import normalize_config,normalize_code,point_summary
from polar_sim.backup_service import capture,pack,restore
from polar_sim.decoder import run_chunk
from polar_sim.engine import Engine,Sequence
from polar_sim.store import Store
from polar_sim.web import create_app
from test_dev_core import point,commit,auth,small_code
from test_plot_export import fixture
from polar_sim.plot_export import snapshot,export_code

def test_fresh_catalog_stays_empty_and_user_codes_survive_restart(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    assert app.state.store.codes()==[]
    create_app(tmp_path,start_engine=False)
    assert Store(tmp_path).codes()==[]
    code=app.state.store.import_codes(small_code())[0]
    restarted=create_app(tmp_path,start_engine=False)
    assert [c['code_hash'] for c in restarted.state.store.codes()]==[code['code_hash']]

def test_all_result_csvs_include_both_energy_coordinates_with_net_crc_rate(tmp_path):
    import csv
    store=Store(tmp_path);seq=store.create_sequence('different net rates')
    codes=store.import_codes([small_code(),dict(N=16,payload=6,profile=list(range(8,16)),crc=dict(width=2,polynomial=7),name='CRC payload 6')])
    jobs=store.create_batch(seq['id'],[c['code_hash'] for c in codes],[2,4],dict(snrs=[0,1],min_frames=1,max_frames=8,extended_max_frames=8,auto_extend=False),start=False)
    for t in jobs:commit(store,t)
    rows=list(csv.DictReader(io.StringIO(store.csv_bytes(store.get_sequence(seq['id'])['tasks']).decode('utf-8-sig'))))
    assert len(rows)==8
    for r in rows:
        assert float(r['EsN0_dB'])==pytest.approx(float(r['EbN0_dB'])+10*math.log10(int(r['payload'])/int(r['N'])))
        assert int(r['frames'])==8
    for group in store.sequence_dir(seq['id']).glob('code_*/fer.csv'):
        assert {'EbN0_dB','EsN0_dB'}<=set(next(csv.reader(io.StringIO(group.read_text(encoding='utf-8-sig')))))

@pytest.mark.skipif(__import__('os').name!='nt',reason='Windows console ownership')
def test_windows_spawn_workers_have_no_console_and_normal_spawn_is_untouched():
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing.popen_spawn_win32 import Popen
    from polar_sim.silent_spawn import worker_context,console_status
    original=Popen.__init__.__globals__['_winapi']
    with ProcessPoolExecutor(max_workers=2,mp_context=worker_context()) as pool:
        futures=[pool.submit(console_status,.25) for _ in range(4)]
        states=[f.result(timeout=20) for f in futures]
    assert len({s['pid'] for s in states})==2
    assert all(s['console_window']==0 for s in states)
    assert Popen.__init__.__globals__['_winapi'] is original

def test_degree_matched_crc_suggestions_and_nr_polynomials():
    expected={6:0x61,11:0xe21,16:0x11021,24:0x1b2b117,32:0x104c11db7}
    for width in range(1,33):
        r=suggestions(width)
        for o in r['options']:
            poly=int(o['polynomial'],0)
            assert poly.bit_length()==width+1 and poly&1
            assert o['expression'].startswith('x' if width==1 else f'x^{width}')
        if width in expected:assert int(r['options'][0]['polynomial'],0)==expected[width]
    assert '未作检错性能推荐' in suggestions(17)['options'][0]['name']
    for value in (0,33,'bad'):
        with pytest.raises(ValueError):suggestions(value)

def test_fixed_precision_does_not_stop_and_confidence_is_still_computed():
    c=normalize_config(dict(snrs=[0],adaptive=False,min_frames=999999,max_frames=20000,extended_max_frames=999999,relative_halfwidth=.9),[normalize_code(small_code())])
    assert c['min_frames']==1 and not c['auto_extend'] and c['extended_max_frames']==20000
    p=point_summary(5000,10000,c,20000)
    assert p['precision_met'] and p['status']=='running'
    assert p['confidence_level']==.95 and 0<p['absolute_halfwidth']<.5
    assert point_summary(10000,20000,c,20000)['status']=='fixed_complete'
    assert point_summary(5000,10000,dict(c,adaptive=True),20000)['status']=='converged'

def test_preview_is_read_only_and_row_overrides_are_atomic(tmp_path):
    store=Store(tmp_path);code=store.import_codes(small_code())[0];seq=store.create_sequence('review')
    files={str(p):p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    cfg=dict(snrs=[0,1],min_frames=1,max_frames=32,extended_max_frames=64,chunk_size=8)
    preview=store.create_batch(seq['id'],[code['code_hash']],[2],cfg,preview=True,overrides={'1':dict(adaptive=False,max_frames=24)})
    assert len(preview['tasks'])==2 and not store.tasks()
    assert files=={str(p):p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    assert preview['tasks'][1]['config']['extended_max_frames']==24
    with pytest.raises(ValueError):store.create_batch(seq['id'],[code['code_hash']],[2],cfg,overrides={'1':dict(max_frames=0)})
    assert not store.tasks()
    jobs=store.create_batch(seq['id'],[code['code_hash']],[2],cfg,overrides={'1':dict(adaptive=False,max_frames=24)})
    assert jobs[0]['config']['adaptive'] and not jobs[1]['config']['adaptive']

def test_live_mode_changes_keep_sampling_identity(tmp_path):
    store=Store(tmp_path);c,s,jobs=point(store);t=jobs[0];commit(store,t)
    original=deepcopy(t['document']);engine=Engine(store)
    changed=engine.update_budgets(t['id'],dict(budget=dict(adaptive=False,max_frames=24)))[0]
    assert changed['document']==original
    assert not changed['config']['adaptive'] and not changed['config']['auto_extend']
    assert changed['config']['extended_max_frames']==24

def test_backup_restore_preserves_bitmaps_and_resume_stream(tmp_path):
    source=Store(tmp_path/'source');c,s,jobs=point(source)
    original=jobs[0];result=commit(source,original)
    snapshots,files,_=capture(source,[s['id']]);archive=pack(source,snapshots,files)
    destination=Store(tmp_path/'destination');r=restore(destination,archive)
    new=r['restored'][0]['tasks'][0]
    assert new['id']!=original['id'] and new['status']=='paused' and new['total_frames']==8
    assert new['document']==original['document'] and new['config']==original['config']
    destination.audit_task(new['id'])
    assert source.chunk_record(original['id'],0).archive_bytes()==destination.chunk_record(new['id'],0).archive_bytes()
    next_old=run_chunk(original['id'],c,original['config'],0,1,8)
    next_new=run_chunk(new['id'],c,new['config'],0,1,8)
    np.testing.assert_array_equal(next_old['packed'],next_new['packed'])
    destination.commit(new,next_new);destination.audit_task(new['id'])
    # Repeated restore creates independent sequences but one code in the library.
    restore(destination,archive)
    assert len(destination.sequences())==2 and len(destination.codes())==1
    # Restore -> resume -> backup -> restore must handle chunks from both generations.
    again=pack(destination,*capture(destination,[new['sequence_id']])[:2])
    third=restore(destination,again)['restored'][0]['tasks'][0]
    destination.audit_task(third['id'])
    assert third['total_frames']==16 and third['document']==original['document']
    for i in (0,1):
        record=destination.chunk_record(third['id'],i)
        assert record.metadata()['sampling_hash']==original['document']['sampling_hash']
        assert record.archive_bytes()==destination.chunk_record(new['id'],i).archive_bytes()

@pytest.mark.parametrize('mutation',['hash','missing','traversal','case_collision'])
def test_restore_rejects_tampering_without_committing(tmp_path,mutation):
    store=Store(tmp_path/'source');c,s,jobs=point(store);commit(store,jobs[0])
    a=pack(store,*capture(store,[s['id']])[:2])
    with zipfile.ZipFile(a) as z:contents={n:z.read(n) for n in z.namelist()}
    target=next(n for n in contents if n.startswith('parts/'))
    if mutation=='hash':contents[target]+=b'x'
    if mutation=='missing':del contents[target]
    if mutation=='traversal':contents['../outside.json']=b'{}'
    if mutation=='case_collision':contents[target.upper()]=contents[target]
    bad=tmp_path/'bad.zip'
    with zipfile.ZipFile(bad,'w') as z:
        for n,b in contents.items():z.writestr(n,b)
    destination=Store(tmp_path/'destination')
    with pytest.raises(ValueError):restore(destination,bad)
    assert not destination.sequences() and not list((destination.root/'exports').glob('restore_*'))

def test_backup_routes_native_download_and_deduplicated_library(tmp_path):
    app=create_app(tmp_path,start_engine=False);store=app.state.store;c,s,jobs=point(store);commit(store,jobs[0])
    with TestClient(app) as client:
        auth(client,app)
        r=client.post('/api/backups/sequences/prepare',json=dict(sequence_ids=[s['id']]))
        assert r.is_success,r.text
        url=r.json()['download_url']
        download=client.get(url);assert download.is_success,download.text
        assert download.headers['content-type']=='application/zip'
        assert not client.get(url).is_success
        r=client.post('/api/backups/restore',content=download.content,headers={'content-type':'application/zip'})
        assert r.is_success,r.text
        assert r.json()['restored'][0]['total_frames']==8
        library=client.get('/api/backups/codes').json()
        r=client.post('/api/backups/import-codes',json=dict(json=library,skip_duplicates=True))
        assert r.is_success and len(r.json()['skipped'])==len(library['codes'])
        assert not client.post('/api/backups/import-codes',json=dict(json=library,skip_duplicates=False)).is_success
        assert not client.post('/api/local/stop').is_success

def test_es_export_uses_payload_rate_and_keeps_original_eb():
    raw=fixture();raw['axes']['xaxis']='es'
    for curve in raw['curves']:
        curve['N']=32;curve['payload']=8
        for p in curve['points']:
            p['ebn0']=p['snr'];p['snr']+=10*math.log10(.25)
    result=snapshot(raw)
    assert result['curves'][0]['points'][0]['esn0']==pytest.approx(-6.02059991328)
    assert result['curves'][0]['points'][0]['ebn0']==0
    for language in ('python','matlab'):
        content,media,ext=export_code(dict(language=language,data_mode='embedded',snapshot=raw))
        assert (b'E_s' if language=='python' else b'Es/N') in content

def test_shutdown_acknowledges_drain_before_exit_callback(tmp_path):
    app=create_app(tmp_path,start_engine=False);called=[]
    app.state.shutdown=lambda:called.append(app.state.engine.stop_event.is_set())
    with TestClient(app) as client:
        auth(client,app)
        r=client.post('/api/system/shutdown',json={})
        assert r.status_code==202 and r.json()['committed'] and called==[True]
        assert client.post('/api/system/shutdown',json={}).status_code==202 and called==[True]

def test_fixed_thread_pool_runs_exact_cap_and_safe_stop_drains(tmp_path):
    app=create_app(tmp_path)
    with TestClient(app) as client:
        auth(client,app)
        assert client.post('/api/resources',json=dict(mode='thread',workers=2,core_count=1,max_active_sequences=1)).is_success
        c=app.state.store.import_codes(small_code())[0];s=app.state.store.create_sequence('fixed live')
        jobs=app.state.store.create_batch(s['id'],[c['code_hash']],[2],dict(snrs=[-5],adaptive=False,max_frames=1008,chunk_size=64,batch_size=7,relative_halfwidth=.9),start=True)
        until=time.monotonic()+20
        while time.monotonic()<until:
            t=app.state.store.get_task(jobs[0]['id'])
            if t['status']=='completed':break
            time.sleep(.05)
        assert t['status']=='completed' and t['total_frames']==1008
        assert t['points'][0]['precision_met'] and t['points'][0]['status']=='fixed_complete'
        app.state.store.audit_task(t['id'])


def test_live_backup_freezes_log_budget_and_chunk_frontier(tmp_path):
    store=Store(tmp_path/'live')
    c,s,jobs=point(store,start=True)
    t=jobs[0]
    commit(store,t)
    snapshots,files,_=capture(store,[s['id']])
    commit(store,t,1)
    store.event(t['id'],'progress','AFTER_FREEZE')
    a=pack(store,snapshots,files)
    restored=restore(Store(tmp_path/'copy'),a)['restored'][0]
    assert restored['tasks'][0]['total_frames']==8
    assert restored['tasks'][0]['status']=='paused'
    assert store.get_task(t['id'])['total_frames']==16
    journal=(tmp_path/'copy'/'sequences'/restored['id']/'events.jsonl').read_text(encoding='utf-8')
    assert 'AFTER_FREEZE' not in journal


def test_streamed_backup_parts_and_legacy_zip_reader(tmp_path,monkeypatch):
    from polar_sim import backup_service
    store=Store(tmp_path/'live')
    c,s,jobs=point(store)
    t=jobs[0];commit(store,t)
    rec=store.chunk_record(t['id'],0)
    # Reconstruct precisely the old JSON/NPZ representation of this fixture.
    group=store.task_dir(t['id'])
    loose=group/'chunks'/(t['id']+'_00000000')
    loose.with_suffix('.json').write_bytes(rec.metadata_bytes())
    loose.with_suffix('.npz').write_bytes(rec.archive_bytes())
    rec.path.unlink()
    entries=[]
    old=tmp_path/'old.zip'
    with zipfile.ZipFile(old,'w') as z:
        for path in store.sequence_dir(s['id']).rglob('*'):
            if not path.is_file():continue
            name=path.relative_to(store.root).as_posix();data=path.read_bytes()
            z.writestr(name,data)
            entries.append(dict(path=name,bytes=len(data),sha256=hashlib.sha256(data).hexdigest()))
        z.writestr('backup_manifest.json',json.dumps(dict(kind='polar_sequences',schema_version=1,files=entries)))
    copy=Store(tmp_path/'copy')
    restored=restore(copy,old)['restored'][0]
    assert restored['tasks'][0]['total_frames']==8
    monkeypatch.setattr(backup_service,'PART_RECORDS',2)
    archive=pack(copy,*capture(copy,[restored['id']])[:2])
    with zipfile.ZipFile(archive) as z:
        m=json.loads(z.read('backup_manifest.json'))
        assert m['schema_version']==2 and len(m['parts'])>1
    assert restore(copy,archive)['restored'][0]['total_frames']==8

def test_backup_queue_202_cancel_lease_and_restart(tmp_path):
    app=create_app(tmp_path,start_engine=False)
    store=app.state.store
    _,s,tasks=point(store)
    commit(store,tasks[0])
    # A real prefix takes enough time at 1 MiB/s to test concurrent requests.
    journal=store.sequence_dir(s['id'])/'events.jsonl'
    with journal.open('ab') as stream:stream.write(b'{}\n'*(1024*1024))
    with TestClient(app) as client:
        auth(client,app)
        deletion=client.post('/api/delete-intents',json={'kind':'chunks','id':tasks[0]['id']}).json()
        with store.lock:
            response=client.post('/api/backups/jobs',json={'sequence_ids':[s['id']],'rate_mib_s':1})
            assert response.status_code==202,response.text
            key=response.json()['id']
            assert client.get('/api/health').is_success
        def wait_status(states):
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                row=client.get('/api/backups/jobs/'+key).json()
                if row['status'] in states:return row
                time.sleep(.025)
            pytest.fail(str(row))
        assert wait_status({'writing','failed'})['status']=='writing'
        blocked=client.post('/api/delete-confirm',json=dict(token=deletion['token'],confirm_name=deletion['confirm_name']))
        assert not blocked.is_success
        queued=client.post('/api/backups/jobs',json={'sequence_ids':[s['id']]}).json()
        assert client.post('/api/backups/jobs/'+queued['id']+'/cancel',json={}).is_success
        assert client.post('/api/backups/jobs/'+key+'/cancel',json={}).is_success
        assert wait_status({'cancelled','failed'})['status']=='cancelled'
        key=queued['id']
        assert wait_status({'cancelled','failed'})['status']=='cancelled'
        submitted=client.post('/api/backups/jobs',json={'sequence_ids':[s['id']]}).json()
        key=submitted['id']
        row=wait_status({'ready','failed'})
        assert row['status']=='ready' and row['frames']==8 and row['bytes']>=3*1024*1024
    second=create_app(tmp_path,start_engine=False)
    with TestClient(second) as client:
        login=client.post('/api/auth/login',json={'password':'first-edition-test-password'})
        assert login.is_success,login.text
        download=client.get('/api/backups/jobs/'+key+'/download')
        assert download.status_code==200
        assert zipfile.is_zipfile(io.BytesIO(download.content))


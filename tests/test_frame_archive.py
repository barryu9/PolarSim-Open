import hashlib
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from polar_sim import frame_archive as fa
from polar_sim.backup_service import capture, pack, restore
from polar_sim.engine import Engine
from polar_sim.store import Store
from polar_sim.web import create_app
from test_dev_core import auth, point, commit


def started(store):
    _, s, (task, sibling) = point(store, snrs=(0, 1))
    for t in task, sibling:
        for i in range(3):
            commit(store, t, i, 8)
        commit(store, t, 3, 3)
    return s, store.status(task['id'], 'completed'), sibling


def records(store, task):
    return [(store.chunk_record(task['id'], i).metadata_bytes(), store.chunk_record(task['id'], i).archive_bytes())
            for i in range(task['points'][0]['next_chunk'])]


@pytest.mark.parametrize('mode', fa.MODES)
def test_rebuild_and_backup_without_changing_stats(tmp_path, mode):
    store = Store(tmp_path)
    s, task, sibling = started(store)
    identity = task['id']
    before = records(store, task)
    other = records(store, store.get_task(sibling['id']))
    result = fa.archive_task(store, identity, mode)
    assert result['archive']['mode'] == mode and result['points'] == task['points']
    assert not list((store.task_dir(identity)/'chunks').glob(identity + '_*.psg'))
    assert other == records(store, store.get_task(sibling['id']))
    store = Store(tmp_path)
    assert store.audit_task(identity)['chunks'] == 4
    with pytest.raises(ValueError):
        Engine(store).update_budgets(identity, {'budget': {'max_frames': 40}})
    zipped = pack(store, capture(store, [s['id']])[0])
    copied = restore(store, zipped)['restored'][0]
    twin = next(t for t in copied['tasks'] if t['restored_from_task_id'] == identity)
    assert twin['archive'] == result['archive']
    for target in (twin['id'], identity):
        restored = fa.restore_task(store, target)
        assert restored['document'] == task['document']
        assert records(store, restored) == before
        assert store.audit_task(target)['chunks'] == 4
        # Restored immutable prefix supports a second archive AND append.
        fa.archive_task(store, target, mode)
        fa.restore_task(store, target)
        commit(store, restored, 4, 5)
        assert store.audit_task(target)['chunks'] == 5
        assert records(store, store.get_task(target))[:4] == before


def test_failed_replay_corruption_and_interruption_are_safe(tmp_path, monkeypatch):
    store = Store(tmp_path)
    _, t, _ = started(store)
    key = t['id']
    before = records(store, t)
    with monkeypatch.context() as m:
        m.setattr(fa, '_replay', lambda *a: b'wrong')
        with pytest.raises(ValueError, match='不同'):
            fa.archive_task(store, key, 'statistics')
    def stop(*args):
        if args[1] == 1:
            raise InterruptedError
    with pytest.raises(InterruptedError):
        fa.archive_task(store, key, 'compressed', stop)
    assert before == records(store, t) and not store.get_task(key).get('archive')
    with monkeypatch.context() as m:
        def fail(*args):
            raise PermissionError('file in use')
        m.setattr(fa, '_cleanup', fail)
        with pytest.raises(PermissionError):
            fa.archive_task(store, key, 'statistics')
    store = Store(tmp_path)
    assert store.get_task(key)['archive']['pending_removal']
    assert before == records(store, t)
    assert not fa.archive_task(store, key, 'cleanup')['archive']['pending_removal']
    with monkeypatch.context() as m:
        m.setattr(fa, '_replay', lambda *a: b'bad replay')
        with pytest.raises(ValueError, match='SHA-256'):
            fa.restore_task(store, key)
    assert store.get_task(key)['chunks_deleted']
    with pytest.raises(InterruptedError):
        fa.restore_task(store, key, stop)
    path = fa._path(fa._dir(store, key), key)
    with path.open('ab') as s:
        s.write(b'extra')
    with pytest.raises(ValueError, match='SHA-256'):
        fa.restore_task(store, key)
    assert store.get_task(key)['chunks_deleted']


def wait_job(client, response):
    assert response.status_code == 202, response.text
    url = '/api/archives/jobs/' + response.json()['id']
    for i in range(200):
        row = client.get(url).json()
        if row['status'] not in ('queued', 'running'):
            assert row['status'] == 'completed', row
            return row
        time.sleep(.02)
    raise AssertionError('archive job timed out')


def test_authenticated_confirm_and_export(tmp_path):
    app = create_app(tmp_path, start_engine=False)
    store = app.state.store
    _, t, _ = started(store)
    url = '/api/tasks/' + t['id'] + '/archive'
    with TestClient(app) as client:
        assert client.get(url+'/download').status_code == 401
        auth(client, app)
        for action in ('compressed', 'restore', 'statistics', 'restore'):
            body = dict(action=action)
            receipt = client.post(url+'/preview', json=body).json()
            body.update(token=receipt['token'])
            if action == 'statistics':
                assert receipt['irreversible']
                assert client.post(url, json=body).status_code == 400
                body.update(confirm_name=t['name'], confirm_delete=True)
            row = wait_job(client, client.post(url, json=body))
            assert client.post(url, json=body).status_code == 400
            download = client.get(url+'/download')
            if action == 'compressed':
                assert hashlib.sha256(download.content).hexdigest() == row['archive']['sha256']
                with zipfile.ZipFile(io.BytesIO(download.content)) as z:
                    assert json.loads(z.read('manifest.json'))['chunks'] == 4
            else:
                assert download.status_code == 400


def test_backup_restore_preview_and_one_time_use(tmp_path):
    app = create_app(tmp_path, start_engine=False)
    store = app.state.store
    s, task, _ = started(store)
    fa.archive_task(store, task['id'], 'statistics')
    data = pack(store, capture(store, [s['id']])[0]).read_bytes()
    url = '/api/backups/restore'
    with TestClient(app) as client:
        auth(client, app)
        for cancelled in (True, False):
            response = client.post(url+'?preview=true', content=data, headers={'Content-Type':'application/zip'})
            assert response.status_code == 200, response.text
            plan = response.json()
            assert plan['archived'] == 1 and plan['tasks'] == 2 and plan['sequences'] == 1
            assert plan['sha256'] == hashlib.sha256(data).hexdigest()
            assert len(store.sequences()) == 1
            body = dict(token=plan['token'], sha256=plan['sha256'], cancel=cancelled)
            assert client.post(url+'/confirm', json=body).is_success
            assert client.post(url+'/confirm', json=body).status_code == 400
            assert not list((store.root/'exports').glob('upload_*.zip'))
            assert len(store.sequences()) == (1 if cancelled else 2)
        assert client.post(url+'?preview=true',content=b'bad',headers={'Content-Type':'application/zip'}).status_code == 400


def test_hot_counter_index_updates_and_fallback(tmp_path, monkeypatch):
    store = Store(tmp_path)
    _, _, tasks = point(store, snrs=(0, 1))
    first, second = tasks
    folder = store.task_dir(first['id'])
    cold = (folder/'tasks.json').read_bytes()
    store.progress_index.start()
    try:
        commit(store, first)
        commit(store, second)
        assert store.progress_index.status()['pending'] == 2
        assert (folder/'tasks.json').read_bytes() == cold
        assert Store(tmp_path).get_task(first['id'])['total_frames'] == 8
        store.status(first['id'], 'paused')
        assert store.progress_index.status()['pending'] == 1
        assert Store(tmp_path).get_task(second['id'])['total_frames'] == 8
    finally:
        store.progress_index.close()
    # A damaged disposable index cannot change any committed sample or its identity.
    path = store.progress_index.path
    path.write_bytes(b'damaged index')
    recovered = Store(tmp_path)
    assert recovered.progress_index.status()['error']
    assert recovered.audit_task(second['id'])['chunks'] == 1
    commit(recovered, second, i=1)
    assert Store(tmp_path).get_task(second['id'])['total_frames'] == 16


def test_group_batch_catalog_written_once(tmp_path, monkeypatch):
    store = Store(tmp_path)
    original = store._write
    writes = []
    def count(path, value):
        if path.name == 'tasks.json':
            writes.append(len(value['tasks']))
        original(path, value)
    monkeypatch.setattr(store, '_write', count)
    _, _, tasks = point(store, snrs=(0, 1, 2, 3), Ls=(1, 2, 4))
    assert len(tasks) == 12 and writes == [12]

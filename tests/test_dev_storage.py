import io, json, os, zipfile
import pytest
from polar_sim.file_paths import StoragePath
from polar_sim.store import Store


def test_unpublished_batch_rollback_survives_reload(tmp_path,monkeypatch):
    store=Store(tmp_path/'batch')
    code=store.import_codes(dict(N=16,profile=list(range(8,16))))[0]
    seq=store.create_sequence('rollback')
    original=store.update_sequence
    def fail_after_reload(identity,**changes):
        store.reload(True)
        original(identity,**changes)
        raise OSError('test interrupted batch publication')
    monkeypatch.setattr(store,'update_sequence',fail_after_reload)
    with pytest.raises(OSError,match='interrupted batch'):
        store.create_batch(seq['id'],[code['code_hash']],[4],dict(snrs=[0,1]),start=False)
    assert Store(store.root).get_sequence(seq['id'])['tasks']==[]
    for path in store.sequence_dir(seq['id']).glob('code_*/tasks.json'):
        assert json.loads(path.read_text(encoding='utf-8'))['tasks']==[]
from polar_sim.web import create_app
from fastapi.testclient import TestClient
from test_dev_core import point, commit, auth


@pytest.fixture
def classic_windows_limits(monkeypatch, tmp_path):
    if os.name != 'nt':
        pytest.skip('Windows-specific limits')
    # Emulate LongPathsEnabled=0 without editing this computer's registry.
    # All tested I/O must use explicit extended paths when a normal path is too long.
    def guard(value, directory=False):
        if isinstance(value, int) or value is None:
            return
        name = os.fspath(value)
        if isinstance(name, str) and not name.startswith('\\\\?\\') and name.lower().startswith(str(tmp_path).lower()):
            if len(name) > (248 if directory else 259):
                raise OSError(206, 'Simulated classic Windows path limit', name)
    for module, name, positions, directory in [
        (os, 'mkdir', (0,), True), (os, 'stat', (0,), False),
        (os, 'scandir', (0,), False), (os, 'replace', (0,1), False),
        (os, 'unlink', (0,), False), (io, 'open', (0,), False),
    ]:
        original = getattr(module, name)
        def guarded(*args, _original=original, _positions=positions, _directory=directory, **kwargs):
            for position in _positions:
                if len(args) > position:
                    guard(args[position], _directory)
            return _original(*args, **kwargs)
        monkeypatch.setattr(module, name, guarded)
    return StoragePath(tmp_path)

def test_deep_storage_export_and_scoped_delete(classic_windows_limits):
    root=classic_windows_limits/('deep directory '+'x'*170)
    app=create_app(root,start_engine=False);store=app.state.store
    c,s,tasks=point(store,snrs=(0,1))
    for t in tasks:commit(store,t)
    marker=store.chunk_marker(tasks[0]['id'],c['code_hash'],0,0)
    assert len(str(marker))>260
    with TestClient(app) as client:
        auth(client,app)
        response=client.get('/api/sequences/'+s['id']+'/export?scope=all')
        assert response.is_success,response.text
        with zipfile.ZipFile(io.BytesIO(response.content)) as z:
            assert len([name for name in z.namelist() if name.endswith('.npz')])==2
            assert all('\\\\?\\' not in name for name in z.namelist())
        intent=client.post('/api/delete-intents',json=dict(kind='task',id=tasks[0]['id'])).json()
        assert client.post('/api/delete-confirm',json=dict(token=intent['token'],confirm_name=tasks[0]['name'])).is_success
    assert store.chunk_record(tasks[1]['id'],0).archive_bytes()
    store.audit_task(tasks[1]['id'])


def test_uncommitted_chunks_and_counter_crash_recover(classic_windows_limits):
    store=Store(classic_windows_limits);c,s,tasks=point(store);t=tasks[0]
    commit(store,t)
    row=store.get_task(t['id'])
    store.update_task(t['id'],points=[dict(p,frames=0,errors=0,next_chunk=0,seconds=0) for p in row['points']])
    orphan=store.chunk_marker(t['id'],c['code_hash'],0,1).with_suffix('.npz');orphan.write_bytes(b'uncommitted')
    store.audit_task(t['id']);assert store.get_task(t['id'])['total_frames']==8
    commit(store,t,1);store.audit_task(t['id'])
    assert store.get_task(t['id'])['total_frames']==16


def test_short_id_survives_restart_and_clock_rewind(tmp_path,monkeypatch):
    import polar_sim.file_store as module
    store=Store(tmp_path);original=store.create_sequence('before clock rewind')
    monkeypatch.setattr(module.time,'time',lambda:1600000000.)
    recovered=Store(tmp_path);new=recovered.create_sequence('after clock rewind')
    assert new['id']>original['id'] and recovered.get_sequence(original['id'])['name']=='before clock rewind'


def test_extended_namespace_cannot_escape_data_root(classic_windows_limits):
    store=Store(classic_windows_limits)
    outside=StoragePath(classic_windows_limits.parent/'other-private-root/file.json')
    with pytest.raises(ValueError,match='越界'):store._safe(os.fspath(outside))

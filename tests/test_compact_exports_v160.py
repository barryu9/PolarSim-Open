"""Logical export and physical backup must expose exactly one authoritative copy."""
import hashlib
import io
import json
import zipfile

from fastapi.testclient import TestClient

from polar_sim.backup_service import capture, pack, restore, snapshot_sources
from polar_sim.compaction import compact_task, delete_originals
from polar_sim.store import Store
from polar_sim.web import create_app
from legacy_chunks import legacy_files
from test_dev_core import auth, commit, point


def test_selected_mixed_prefix_backups_and_exports_remain_bidirectionally_usable(tmp_path):
    app = create_app(tmp_path / 'source', start_engine=False)
    store = app.state.store
    _, seq, (task, untouched) = point(store, snrs=(-2,0))
    tid, other = task['id'], untouched['id']
    for t in (task,untouched):
        commit(store,t)
        commit(store,t,1)
        legacy_files(store,t['id'])
        commit(store,t,2)
    # A legitimate interrupted sequence job can leave only one task converted.
    original = [store.chunk_record(tid,i).archive_bytes() for i in range(3)]
    original_split = [store.chunk_record(other,i).archive_bytes() for i in range(3)]
    other_folder = store.task_dir(other)/'chunks'
    other_input = {p:p.read_bytes() for p in other_folder.glob(other+'_*')}
    frozen,_,_ = capture(store,[seq['id']])
    report = compact_task(store,tid,lambda *_:None,lambda:False)

    def check_backup(snap):
        source_files = list(snapshot_sources(store,snap))
        paths = [name for name,_,_ in source_files]
        assert not any('.packed' in n or 'receipt' in n for n in paths)
        assert len(paths)==len(set(paths))
        assert not any(tid in n and n.endswith(('.npz','.json')) for n in paths)
        assert len([n for n in paths if other in n and n.endswith('.npz')])==2
        archive=pack(store,snap)
        dest=Store(tmp_path/('dest'+str(len(list(tmp_path.glob('dest*'))))))
        result=restore(dest,archive)['restored'][0]
        for t in result['tasks']:
            expected=original if t['restored_from_task_id']==tid else original_split
            assert [dest.chunk_record(t['id'],i).archive_bytes() for i in range(3)]==expected
            assert dest.audit_task(t['id'],'full')['chunks']==3
            # A restored backup is a normal resumable sequence with fresh local IDs.
            commit(dest,t,3)

    with TestClient(app) as client:
        auth(client,app)
        def export_hashes():
            resp=client.get('/api/tasks/'+tid+'/export',params={'scope':'all'})
            assert resp.is_success,resp.text[:160]
            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                names=[n for n in z.namelist() if n.endswith('.npz')]
                assert [z.read(n) for n in names]==original
                return {n:hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist() if n.startswith('chunks/')}

        before=export_hashes()
        check_backup(frozen)
        delete_originals(store,tid,report['receipt_id'],lambda *_:None,lambda:False)
        assert before==export_hashes()
        check_backup(capture(store,[seq['id']])[0])
        response=client.get('/api/sequences/'+seq['id']+'/export',params={'scope':'all'})
        assert response.is_success,response.text[:160]
        with zipfile.ZipFile(io.BytesIO(response.content)) as z:
            entries=json.loads(z.read('export_manifest.json'))['files']
            assert len([e for e in entries if e['path'].endswith('.npz')])==6
            for e in entries:assert hashlib.sha256(z.read(e['path'])).hexdigest()==e['sha256']
        assert all(p.read_bytes()==v for p,v in other_input.items())

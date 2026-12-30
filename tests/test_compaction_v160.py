import json

import pytest

from legacy_chunks import legacy_files
from test_dev_core import point,commit
from polar_sim.compaction import compact_task,delete_originals,find_receipt,preflight_delete
from polar_sim.store import Store


def fixture(tmp_path,n=2):
    store=Store(tmp_path)
    _,_,(task,)=point(store)
    for i in range(n):commit(store,task,i)
    identity=task['id']
    legacy_files(store,identity)
    f=store.task_dir(identity)/'chunks'
    first=next(f.glob('*00000000.json'))
    first.write_bytes(b'\xef\xbb\xbf'+json.dumps(json.loads(first.read_bytes()),indent=2).encode()+b'\r\n')
    return store,task,f


@pytest.mark.parametrize('mixed',[False,True])
def test_compaction_keep_delete_resume_and_raw_metadata(tmp_path,mixed):
    store,task,folder=fixture(tmp_path)
    identity=task['id']
    original={p:p.read_bytes() for p in folder.iterdir()}
    if mixed:commit(store,task,2)
    result=compact_task(store,identity)
    assert (result['chunks'],result['files'],result['frames'])==(2,4,16)
    assert all(path.read_bytes()==v for path,v in original.items())
    restarted=Store(tmp_path)
    assert restarted.audit_task(identity,'full')['chunks']==2+mixed
    for i in range(2):
        rec=restarted.chunk_record(identity,i)
        assert rec.start>=0 and rec.metadata_bytes()==original[folder/f'{identity}_{i:08d}.json']
        assert rec.archive_bytes()==original[folder/f'{identity}_{i:08d}.npz']
    commit(restarted,task,2+mixed)
    assert restarted.chunk_record(identity,2+mixed).path.parent==folder
    kept={p:p.read_bytes() for p in (folder/(identity+'.packed')).glob('*.psg')}
    already=compact_task(restarted,identity)
    assert already['receipt_id']==result['receipt_id']
    deleted=delete_originals(restarted,identity,result['receipt_id'])
    assert deleted['deleted_files']==4 and not any(p.exists() for p in original)
    final=Store(tmp_path)
    assert final.audit_task(identity,'fast')['chunks']==3+mixed
    assert all(p.read_bytes()==v for p,v in kept.items())
    assert find_receipt(final,identity)['cleaned']
    assert delete_originals(final,identity,result['receipt_id'])['deleted_files']==0


def test_partial_cleanup_retry_and_copy_corruption(tmp_path):
    store,task,folder=fixture(tmp_path)
    identity=task['id']
    key=compact_task(store,identity)['receipt_id']
    segment=store.chunk_record(identity,0).path
    data=segment.read_bytes()
    segment.write_bytes(data[:-1]+bytes([data[-1]^1]))
    with pytest.raises(ValueError):delete_originals(store,identity,key)
    assert len(list(folder.glob('*.npz')))==2
    segment.write_bytes(data)
    last=folder/f'{identity}_00000001.json'
    orig=last.read_bytes()
    last.write_bytes(orig+b' ')
    with pytest.raises(ValueError):delete_originals(store,identity,key)
    assert len(list(folder.glob('*.npz')))==2
    last.write_bytes(orig)
    def stop(done,total):
        if done==3:raise InterruptedError()
    with pytest.raises(InterruptedError):delete_originals(store,identity,key,progress=stop)
    restarted=Store(tmp_path)
    assert restarted.audit_task(identity,'full')['chunks']==2
    assert preflight_delete(restarted,identity,key)['files']==2
    assert delete_originals(restarted,identity,key)['deleted_files']==2
    commit(restarted,task,2)
    assert Store(tmp_path).audit_task(identity,'full')['chunks']==3


def test_bad_source_or_cancelled_staging_keeps_loose_authority(tmp_path):
    store,task,folder=fixture(tmp_path)
    identity=task['id']
    f=next(folder.glob('*.npz'))
    original=f.read_bytes()
    f.write_bytes(original+b'x')
    with pytest.raises(ValueError):compact_task(store,identity)
    assert find_receipt(store,identity) is None
    assert not list(folder.glob('*.packing'))
    f.write_bytes(original)
    def stop(done,total):
        if done==total:raise InterruptedError()
    with pytest.raises(InterruptedError):compact_task(store,identity,progress=stop)
    assert store.chunk_record(identity,0).start<0
    restarted=Store(tmp_path)
    assert restarted.audit_task(identity,'full')['chunks']==2
    assert compact_task(restarted,identity)['verified']


def test_retry_after_interrupted_stage_init_and_commit_at_publication(tmp_path):
    store,task,folder=fixture(tmp_path,1)
    identity=task['id']
    stage=folder/(identity+'.packing')
    stage.mkdir()
    (stage/'owner.json.tmp').write_bytes(b'{')
    def advance(done,total):
        if done==total:commit(store,task,1)
    result=compact_task(store,identity,progress=advance)
    assert result['chunks']==1 and not stage.exists()
    assert store.chunk_record(identity,0).path.parent.name==identity+'.packed'
    assert store.chunk_record(identity,1).path.parent==folder
    assert store.audit_task(identity,'full')['chunks']==2
    delete_originals(store,identity,result['receipt_id'])
    assert store.audit_task(identity,'full')['chunks']==2


def test_concurrent_verification_cannot_reinstall_stale_catalog(tmp_path):
    store,task,folder=fixture(tmp_path)
    identity=task['id']
    invoked=False
    def activate(done,total,counts):
        nonlocal invoked
        if not invoked:
            invoked=True
            compact_task(store,identity)
    assert store.verification.audit(identity,'full',progress=activate)['chunks']==2
    assert store.chunk_record(identity,0).path.parent==folder/(identity+'.packed')

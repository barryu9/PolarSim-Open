import hashlib
import io

import numpy as np
import pytest

from legacy_chunks import legacy_files
from polar_sim import segments
from polar_sim.store import Store
from test_dev_core import commit, point


def test_mixed_prefix_rotation_and_frozen_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(segments, 'MAX_RECORDS', 2)
    store = Store(tmp_path)
    _, _, (task,) = point(store)
    identity = task['id']
    commit(store, task)
    legacy_files(store, identity)
    folder = store.task_dir(identity) / 'chunks'
    original = {p:p.read_bytes() for p in folder.iterdir()}
    for index in range(1, 4):
        result = commit(store, task, index)
        record = store.chunk_record(identity, index)
        with np.load(io.BytesIO(record.archive_bytes())) as values:
            np.testing.assert_array_equal(result['packed'], values['packed_errors'])
    assert len(list(folder.glob('*.psg'))) == 2
    assert all(p.read_bytes() == b for p,b in original.items())
    prefix = store.segment_prefixes(identity, 2)
    assert len(prefix) == 1 and prefix[0][1] < prefix[0][0].stat().st_size
    segment = segments.scan_segment(*_args(prefix[0][0]), stop=2)
    assert segment.end == prefix[0][1] and [r.index for r in segment.records] == [1]
    for mode in ('fast','full'):
        assert Store(tmp_path).audit_task(identity, mode)['chunks'] == 4


def _args(path):
    name = segments._NAME.fullmatch(path.name)
    return path, int(name[2]), int(name[3])


def test_torn_uncommitted_tail_is_kept_and_retried_in_new_segment(tmp_path):
    store = Store(tmp_path)
    _, _, (task,) = point(store)
    identity = task['id']
    commit(store, task)
    path = store.chunk_record(identity, 0).path
    with path.open('ab') as stream:
        stream.write(b'PLRS')
    damaged = path.read_bytes()
    recovered = Store(tmp_path)
    assert recovered.audit_task(identity, 'full')['chunks'] == 1
    commit(recovered, task, 1)
    assert recovered.chunk_record(identity, 1).path != path
    assert path.read_bytes() == damaged
    assert Store(tmp_path).audit_task(identity, 'full')['chunks'] == 2
    assert segments.segment_prefixes(path.parent, identity, 1) == [(path, len(damaged)-4)]


def test_committed_segment_loss_or_damage_cannot_shorten_history(tmp_path):
    store = Store(tmp_path)
    _, _, (task,) = point(store)
    commit(store, task)
    record = store.chunk_record(task['id'], 0)
    data = record.path.read_bytes()
    record.path.write_bytes(data[:-2])
    with pytest.raises(ValueError, match='末尾缺失'):
        Store(tmp_path).audit_task(task['id'], 'fast')
    changed = bytearray(data)
    changed[record.end - segments._END.size - 1] ^= 1
    record.path.write_bytes(changed)
    with pytest.raises(ValueError, match='哈希'):
        Store(tmp_path).audit_task(task['id'], 'full')


def test_segment_fsync_failure_rechecks_published_boundary(tmp_path, monkeypatch):
    store = Store(tmp_path)
    _, _, (task,) = point(store)
    with monkeypatch.context() as patch:
        def interrupted(fd):
            raise OSError('interrupted')
        patch.setattr(segments.os, 'fsync', interrupted)
        with pytest.raises(OSError, match='interrupted'):
            commit(store, task)
    assert store.get_task(task['id'])['total_frames'] == 0
    store.audit_task(task['id'], 'full')
    assert store.get_task(task['id'])['total_frames'] == 8
    commit(store, task, 1)
    assert store.get_task(task['id'])['total_frames'] == 16


def test_archive_backed_by_few_files_with_independent_logical_hashes(tmp_path, monkeypatch):
    monkeypatch.setattr(segments, 'MAX_RECORDS', 16)
    folder = segments.StoragePath(tmp_path)
    owner = 'task_20260101000000000'
    catalog = segments.SegmentCatalog(folder, owner)
    for index in range(130):
        data = bytes([index]) * 64
        meta = dict(chunk=index, archive_sha256=hashlib.sha256(data).hexdigest())
        catalog.append(index, meta, data)
    assert len(list(folder.iterdir())) == 9
    recovered = segments.SegmentCatalog(folder, owner)
    for index in (129, 0, 15, 16, 128):
        assert recovered.record(index).archive_bytes() == bytes([index])*64

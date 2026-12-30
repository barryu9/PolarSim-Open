"""Immutable frame archives. Raw bytes are retired only after a checked journal commit."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import struct
import tempfile
import time
import zipfile

import numpy as np

from .compaction import (_dir, _flush_dir, _owner, _publish, _regular, _cleanup_state,
                         _validate_prefix)
from .file_paths import StoragePath
from .io_utils import atomic_json, file_sha
from .model import digest
from .segments import SegmentCatalog, packed_receipt, receipt_digest, _NAME
from .verification import TOTALS, Verification, signature

HEADER = struct.Struct('<IQ')
MAX_META = 8 * 1024**2
MAX_SAMPLE = 512 * 1024**2
FORMAT = 'polarsim.frames.v1'
MODES = ('compressed', 'statistics')


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def _step(progress, phase, done, count):
    if progress:
        progress(phase, done, count)


def _path(folder, task_id):
    return folder / (task_id + '_archive.zip')


def check_target(task, action):
    if task['status'] not in ('completed', 'paused', 'failed'):
        raise ValueError('只可归档已完成、已失败或已暂停并结束的任务')
    if not task['points'][0]['next_chunk']:
        raise ValueError('该任务尚无已提交的帧')
    if action in MODES:
        if task['chunks_deleted'] or task.get('archive'):
            raise ValueError('该任务已归档或旧版原始帧已删除')
    elif action in ('restore', 'cleanup'):
        if not task.get('archive') or not task['chunks_deleted']:
            raise ValueError('此任务没有可还原的归档')
        if action == 'cleanup' and not task['archive'].get('pending_removal'):
            raise ValueError('没有需要清理的已验证原件')
        if action == 'restore' and task['archive'].get('pending_removal'):
            raise ValueError('请先核对并完成原件清理')
    else:
        raise ValueError('归档操作无效')


def _validate_payload(data, meta, task):
    if len(data) > MAX_SAMPLE or hashlib.sha256(data).hexdigest() != meta['archive_sha256']:
        raise ValueError('归档帧 SHA-256 与原批次不一致，拒绝操作')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.filelist) > 8 or sum(i.file_size for i in z.filelist) > 8192 + meta['frames'] * 256:
            raise ValueError('归档 NPZ 超出帧数对应的长度限制')
    return Verification.validate_arrays(io.BytesIO(data), meta, task)


def _replay(task, meta, start):
    from .decoder import run_chunk
    result = run_chunk(task['id'], task['codes'][0], task['config'], 0, meta['chunk'],
                       meta['frames'], start)
    from .measurements import finalize
    finalize(result)
    for key,stats in meta.get('measurements',{}).items():
        if key!='timing' and result.get('measurements',{}).get(key)!=stats:
            raise ValueError('重建的自定义统计量不一致，请保留原始批次或改用压缩归档')
    extra = {}
    if 'bit_errors' in meta:
        extra['bit_errors'] = np.asarray(result['packed_bit_errors'], dtype=np.uint32)
    if 'scl_frames' in meta:
        extra['scl_errors'] = result['scl_records']
    stream = io.BytesIO()
    np.savez_compressed(stream, packed_errors=result['packed'], frames=result['frames'], **extra)
    return stream.getvalue()


def _check_environment(task):
    from .programs import kernel_for, check_config, check_codes
    check_config(task['config'])
    check_codes(task['config'], task['codes'])
    if task['document']['kernel_sha256'] != kernel_for(task['config'], task['codes']):
        raise ValueError('程序版本已改变，不能保证重建一致。请安装原版本或改用压缩归档')


def _assert_point(task, totals, temporal):
    point = task['points'][0]
    if any(point.get(k) != totals.get(k) for k in (*TOTALS,'measurements')) or point.get('temporal') != temporal:
        raise ValueError('逐批累计统计与任务不一致，请先做完整校验')


def _source_files(folder, task, catalog):
    identity = task['id']
    if (folder / (identity + '.packing')).exists():
        raise ValueError('存在尚未完成的旧样本整理，请先完成整理')
    receipt = packed_receipt(folder, identity)
    if receipt and _cleanup_state(folder, receipt) != 'cleaned':
        raise ValueError('尚有整理后的重复原件，请先在设置中完成核验与清理')
    count = task['points'][0]['next_chunk']
    if catalog.first is not None and catalog.next_index != count:
        raise ValueError('已提交前缀与索引不同，请先完整校验')
    sources = set()
    for part in catalog.parts:
        if part.torn or part.end != part.path.stat().st_size:
            raise ValueError('存在未提交尾部，保留原件，请先检查数据')
        sources.add(part.path)
    for index in range(count if catalog.first is None else catalog.first):
        path = catalog.record(index).path
        sources.update((path, path.with_suffix('.npz')))
    if receipt:
        directory = folder / (identity + '.packed')
        sources.update(directory / n for n in ('owner.json', 'receipt.json', 'cleanup.json'))
        if any(p not in sources for p in directory.iterdir()):
            raise ValueError('整理目录中存在未知文件，保留原件')
    for path in folder.glob(identity + '_*'):
        if path not in sources:
            raise ValueError('存在未识别的同名文件，保留原件：' + path.name)
    return sorted(sources)


def _fingerprint(folder, paths):
    for path in paths:
        _regular(path)
        if path.resolve() != path:
            raise ValueError('原件路径异常')
        yield dict(path=path.relative_to(folder).as_posix(), size=path.stat().st_size,
                   sha256=file_sha(path))


def _write_archive(path, task, mode, catalog, sources, progress):
    count = task['points'][0]['next_chunk']
    header = dict(format=FORMAT, mode=mode, task_id=task['id'], name=task['name'],
                  document=task['document'], budget=task['budget'], point=task['points'][0],
                  chunks=count, created=time.time())
    if mode == 'statistics':
        _check_environment(task)
    flags = None
    with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6,
                         allowZip64=True) as z:
        z.writestr('manifest.json', _encode(header))
        z.writestr('README.txt', 'PolarSim frame archive v1. records.bin repeats <uint32 LE metadata bytes, '
                   'uint64 LE NPZ bytes>, original JSON metadata and NPZ. A zero NPZ size indicates '
                   'statistics-only. Validate each NPZ against metadata.archive_sha256.\n')
        with z.open('sources.jsonl', 'w', force_zip64=True) as stream:
            for src in sources:
                stream.write(_encode(src) + b'\n')
        totals, temporal = {}, None
        with z.open('records.bin', 'w', force_zip64=True) as stream:
            for index in range(count):
                _step(progress, 'replay' if mode == 'statistics' else 'compress', index, count)
                record = catalog.record(index)
                marker = record.metadata_bytes()
                if not 0 < len(marker) <= MAX_META:
                    raise ValueError('批次元数据长度无效')
                meta = json.loads(marker.decode('utf-8-sig'))
                Verification.validate_meta(meta, task, index)
                data = record.archive_bytes(meta)
                flags = _validate_payload(data, meta, task)
                start = totals.get('frames', 0)
                if 'start_frame' in meta and meta['start_frame'] != start:
                    raise ValueError('绝对帧位置不连续')
                if mode == 'statistics':
                    if _replay(task, meta, start) != data:
                        raise ValueError(f'第 {index + 1} 批重建和原始帧不同，保留全部原件。可改用压缩归档')
                    data = b''
                temporal = _validate_prefix(meta, flags, task, totals, temporal)
                stream.write(HEADER.pack(len(marker), len(data)))
                stream.write(marker)
                stream.write(data)
        _assert_point(task, totals, temporal)
    with path.open('r+b') as stream:
        os.fsync(stream.fileno())
    return dict(format=FORMAT, mode=mode, chunks=count, created=header['created'],
                original_bytes=sum(p['size'] for p in sources), stored_bytes=path.stat().st_size,
                sha256=file_sha(path), pending_removal=True, replay_verified=mode == 'statistics')


def _read(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise ValueError('归档记录截断')
    return data


def _header(z, task, info):
    if len(z.filelist) != 4 or set(z.namelist()) != {
            'manifest.json', 'README.txt', 'sources.jsonl', 'records.bin'}:
        raise ValueError('归档条目缺失或重复')
    if z.getinfo('manifest.json').file_size > 64 * 1024**2:
        raise ValueError('归档清单过大')
    value = json.loads(z.read('manifest.json'))
    if (value.get('format') != FORMAT or value['mode'] != info['mode'] or
            info.get('format') != FORMAT or info['mode'] not in MODES or
            value['chunks'] != info['chunks'] or value['chunks'] != task['points'][0]['next_chunk']
            or value['document']['sampling_hash'] != task['document']['sampling_hash']
            or digest(value['document']) != digest(task['document'])):
        raise ValueError('归档与任务采样快照不一致')
    owners = (task['id'], task.get('chunk_owner_id'), *task.get('chunk_owner_ids', []))
    if value['task_id'] not in owners:
        raise ValueError('归档的任务身份不一致')
    _assert_point(task, value['point'], value['point'].get('temporal'))
    return value


def verified_file(path, info):
    _regular(path)
    if (path.resolve() != path or path.stat().st_size != info['stored_bytes']
            or file_sha(path) != info['sha256']):
        raise ValueError('归档文件长度或 SHA-256 校验未通过，保留现有数据')
    return path


def inspect_archive(path, task, info, *, progress=None, destination=None):
    """Verify a backup without executing plugins. Only explicit restore computes frames."""
    verified_file(path, info)
    replay = info['mode'] == 'statistics' and destination is not None
    if replay:
        _check_environment(task)
    with zipfile.ZipFile(path) as z:
        count = _header(z, task, info)['chunks']
        totals, temporal = {}, None
        with z.open('records.bin') as src:
            for index in range(count):
                phase = 'replay' if replay else 'extract' if destination else 'verify'
                _step(progress, phase, index, count)
                size, length = HEADER.unpack(_read(src, HEADER.size))
                if (not 0 < size <= MAX_META or length > MAX_SAMPLE
                        or bool(length) != (info['mode'] == 'compressed')):
                    raise ValueError('归档记录长度或模式无效')
                marker = _read(src, size)
                meta = json.loads(marker.decode('utf-8-sig'))
                Verification.validate_meta(meta, task, index)
                start = totals.get('frames', 0)
                if 'start_frame' in meta and meta['start_frame'] != start:
                    raise ValueError('归档帧位置不连续')
                if length or replay:
                    data = _read(src, length) if length else _replay(task, meta, start)
                    flags = _validate_payload(data, meta, task)
                    temporal = _validate_prefix(meta, flags, task, totals, temporal)
                    if destination is not None:
                        destination.append(index, meta, data, metadata_bytes=marker, durable=False)
                else:
                    temporal = meta.get('temporal_after')
                    from .measurements import merge
                    merge(totals,meta)
                    for field in TOTALS:
                        if field in meta:
                            totals[field] = totals.get(field, 0) + meta[field]
            if src.read(1):
                raise ValueError('归档含有额外记录')
        _assert_point(task, totals, temporal)
    return dict(chunks=count, archives_checked=count if info['mode'] == 'compressed' or replay else 0,
                metadata_read=count, reused=0, archived=True)


def verify_archived(store, task, progress=None):
    return inspect_archive(_path(_dir(store, task['id']), task['id']), task, task['archive'],
                           progress=progress)


def _invalidate(store, identity):
    store._segments.pop(identity, None)
    store._chunk_layout_generation[identity] = store._chunk_layout_generation.get(identity, 0) + 1
    v = store.verification
    with v.lock:
        v.warm.pop(identity, None)
        v.dirty.discard(identity)
        v.receipts.pop(identity, None)
    try:
        v.cache_path(identity).unlink(missing_ok=True)
    except OSError:
        pass


def _ensure_current(store, task):
    current = store.get_task(task['id'])
    if (signature(task) != signature(current) or current['status'] != task['status']
            or current.get('archive') != task.get('archive')):
        raise ValueError('任务在操作期间发生变化，拒绝替换')


def _cleanup(folder, task):
    identity = task['id']
    info = task['archive']
    path = verified_file(_path(folder, identity), info)
    pending = []
    packed = folder / (identity + '.packed')
    with zipfile.ZipFile(path) as z:
        if _header(z, task, info)['task_id'] != identity:
            raise ValueError('不得清理另一任务的原件')
        with z.open('sources.jsonl') as src:
            for i in range(2 * info['chunks'] + 4):
                line = src.readline(2049)
                if not line:
                    break
                if len(line) > 2048:
                    raise ValueError('原件清单长度无效')
                item = json.loads(line)
                name = item['path']
                if not re.fullmatch(identity + r'(?:_\d{8,14}\.(?:json|npz)|_\d{8,14}_\d{4,14}\.psg|'
                                    r'\.packed/(?:owner\.json|cleanup\.json|receipt\.json|'
                                    + identity + r'_\d{8,14}_\d{4,14}\.psg))', name, re.ASCII):
                    raise ValueError('原件清单路径异常')
                target = folder / name
                if not _regular(target, missing=True):
                    continue
                if (target.resolve() != target or target.stat().st_size != item['size']
                        or file_sha(target) != item['sha256']):
                    raise ValueError('原件已在归档后发生变化，保留原件：' + name)
                pending.append(target)
            if src.read(1) or len(set(pending)) != len(pending):
                raise ValueError('原件清单数量或名称无效')
    for p in sorted(pending, key=lambda f: f.name == 'owner.json'):
        p.unlink()
    if packed.exists() and packed.resolve() == packed:
        packed.rmdir()
    _flush_dir(folder)


def _finish_cleanup(store, task):
    _cleanup(_dir(store, task['id']), task)
    with store.lock:
        _ensure_current(store, task)
        saved = store.update_task(task['id'], archive=dict(task['archive'], pending_removal=False))
    store.event(task['id'], 'frames_archived', '归档校验通过，统计与重建信息已保存',
                category='storage', details=saved['archive'])
    return saved


def archive_task(store, identity, mode, progress=None):
    task = store.get_task(identity)
    check_target(task, mode)
    if mode == 'cleanup':
        verify_archived(store, task, progress)
        return _finish_cleanup(store, task)
    if mode not in MODES:
        raise ValueError('归档模式无效')
    folder = _dir(store, identity)
    path = _path(folder, identity)
    catalog = SegmentCatalog(folder, identity)
    files = _source_files(folder, task, catalog)
    sources = list(_fingerprint(folder, files))
    if mode == 'compressed' and shutil.disk_usage(folder).free < sum(f['size'] for f in sources) + 1024**2:
        raise ValueError('归档临时空间不足，请释放磁盘空间')
    with tempfile.TemporaryDirectory(dir=folder, prefix='.archiving-') as staging:
        temp = StoragePath(staging) / 'staged.zip'
        info = _write_archive(temp, task, mode, catalog, sources, progress)
        inspect_archive(temp, task, info, progress=progress)
        _step(progress, 'commit', info['chunks'], info['chunks'])
        with store.lock:
            _ensure_current(store, task)
            if path.exists():
                raise ValueError('已存在另一归档，保留所有文件')
            _publish(temp, path)
            try:
                saved = store.update_task(identity, chunks_deleted=1, archive=info)
            except Exception:
                if not store._rows[identity].get('archive'):
                    path.unlink(missing_ok=True)
                raise
            _invalidate(store, identity)
    # From this point the new archive is authoritative, even after a power loss.
    return _finish_cleanup(store, saved)


def _seal_segments(stage, task, catalog, progress):
    for part in catalog.parts:
        with part.path.open('r+b') as stream:
            os.fsync(stream.fileno())
    identity = task['id']
    point = task['points'][0]
    saved = SegmentCatalog(stage, identity)
    if saved.next_index != point['next_chunk']:
        raise ValueError('重建批次数量不一致')
    for i in range(saved.next_index):
        _step(progress, 'verify', i, saved.next_index)
        record = saved.record(i)
        if record.metadata_bytes() != catalog.record(i).metadata_bytes():
            raise ValueError('重建后的元数据发生变化')
        record.archive_bytes()
    parts = [dict(name=p.path.name, count=len(p.records), size=p.end, sha256=file_sha(p.path))
             for p in saved.parts]
    receipt = dict(format=1, task_id=identity, chunks=saved.next_index, frames=point['frames'],
                   errors=point['errors'], sampling_hash=task['document']['sampling_hash'],
                   segments=len(parts), original_bytes=0, original_files=0, parts=parts,
                   restored_archive=task['archive']['sha256'])
    receipt['receipt_id'] = receipt_digest(receipt)
    atomic_json(stage / 'owner.json', _owner(identity))
    atomic_json(stage / 'receipt.json', receipt)
    atomic_json(stage / 'cleanup.json', dict(receipt_id=receipt['receipt_id'], state='cleaned'))
    return receipt


def restore_task(store, identity, progress=None):
    task = store.get_task(identity)
    check_target(task, 'restore')
    folder = _dir(store, identity)
    info = task['archive']
    path = _path(folder, identity)
    if shutil.disk_usage(folder).free < info['original_bytes'] + 1024**2:
        raise ValueError('恢复原始帧所需临时空间不足')
    destination = folder / (identity + '.packed')
    if any(p != path for p in folder.glob(identity + '_*')):
        raise ValueError('已有同名样本，拒绝覆盖')
    with tempfile.TemporaryDirectory(dir=folder, prefix='.rebuilding-') as staging:
        stage = StoragePath(staging) / 'prefix'
        stage.mkdir()
        catalog = SegmentCatalog(stage, identity)
        inspect_archive(path, task, info, progress=progress, destination=catalog)
        receipt = _seal_segments(stage, task, catalog, progress)
        _step(progress, 'commit', info['chunks'], info['chunks'])
        if destination.exists():
            if (packed_receipt(folder, identity) != receipt or
                    any(file_sha(destination / p['name']) != p['sha256'] for p in receipt['parts'])):
                raise ValueError('已存在不同的分段文件，拒绝覆盖')
        with store.lock:
            _ensure_current(store, task)
            if not destination.exists():
                _publish(stage, destination)
            result = store.update_task(identity, chunks_deleted=0, archive=None)
            _invalidate(store, identity)
    verified_file(path, info).unlink()
    store.event(identity, 'frames_rebuilt', '已还原逐帧数据并逐批匹配原始 SHA-256',
                category='storage', details=dict(mode=info['mode'], chunks=info['chunks']))
    return result

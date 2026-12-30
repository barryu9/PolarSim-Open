"""Publish a verified copy of the legacy prefix. Source deletion is a separate operation."""
import io
import json
import os
import stat

from .io_utils import atomic_json, file_sha
from .segments import (ChunkRecord, SegmentCatalog, _NAME, flat_segment_files, packed_files,
                       packed_receipt, receipt_digest)
from .temporal_stats import consume, episode_size
from .verification import TOTALS, Verification


def _step(count, total, progress, cancel):
    if cancel and cancel():
        raise InterruptedError('整理已中止，已提交的样本保留')
    if progress:
        progress(count,total)


def _dir(store, identity):
    folder=store.task_dir(identity)/'chunks'
    if folder.resolve()!=folder or not folder.is_relative_to(store.root/'sequences'):
        raise ValueError('任务 chunks 目录路径发生变化')
    return folder


def _regular(path, missing=False):
    try:
        info=path.lstat()
    except FileNotFoundError:
        if missing:return False
        raise
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info,'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('整理只接受普通文件：'+path.name)
    return True


def _owner(identity):
    return {'task_id':identity,'type':'polarsim_compaction_v1'}


def _discard(folder, identity, suffix):
    directory=folder/(identity+suffix)
    if directory.is_symlink() or directory.resolve()!=directory:raise ValueError('整理目录路径异常')
    if not directory.exists():return
    contents=list(directory.iterdir())
    incomplete_init=(suffix=='.packing' and [p.name for p in contents]==['owner.json.tmp'])
    if contents and not incomplete_init:
        marker=directory/'owner.json'
        if not _regular(marker,True) or json.loads(marker.read_bytes())!=_owner(identity):
            raise ValueError('无法确认暂存目录归属：'+directory.name)
    for path in contents:
        _regular(path)
        match=_NAME.fullmatch(path.name)
        if not ((match and match[1]==identity) or path.name in
                {'receipt.json','owner.json','owner.json.tmp','cleanup.json','receipt.json.tmp','cleanup.json.tmp'}):
            raise ValueError('整理目录中存在未知文件：'+path.name)
    for path in sorted(contents,key=lambda p:p.name=='owner.json'):
        path.unlink()
    directory.rmdir()


def remove_owned_directories(folder, identity):
    for suffix in ('.packing','.packed'):
        _discard(folder,identity,suffix)


def _summary(receipt, cleaned=False):
    return {k:receipt[k] for k in ('task_id','receipt_id','chunks','frames','errors','segments',
                                     'original_files','original_bytes')} | dict(
        verified=True,cleaned=cleaned,files=0 if cleaned else receipt['original_files'],
        bytes=0 if cleaned else receipt['original_bytes'])


def _cleanup_state(folder,receipt):
    path=folder/(receipt['task_id']+'.packed')/'cleanup.json'
    if not _regular(path,True):return None
    data=json.loads(path.read_bytes())
    if data.get('receipt_id')!=receipt['receipt_id'] or data.get('state') not in ('deleting','cleaned'):
        raise ValueError('删除状态与整理凭据不一致')
    return data['state']


def find_receipt(store,task_id):
    folder=_dir(store,task_id)
    receipt=packed_receipt(folder,task_id)
    if receipt is None:return None
    return _summary(receipt,_cleanup_state(folder,receipt)=='cleaned')


def _validate_prefix(meta, flags, task, totals, temporal):
    size=episode_size(task['config'])
    if (task['config'].get('channel') or {}).get('sampler')=='flat_coherent_iq_v2':
        if meta.get('start_frame')!=totals.get('frames',0):
            raise ValueError('整理遇到不连续的绝对帧编号')
    if size>1:
        temporal=consume(temporal,flags,totals.get('frames',0),size)
        if meta.get('temporal_after')!=temporal:raise ValueError('整理校验发现片段统计不一致')
    from .measurements import merge
    merge(totals,meta)
    for field in TOTALS:
        if field in meta:totals[field]=totals.get(field,0)+meta[field]
    return temporal


def _legacy(folder,identity,index):
    return ChunkRecord(folder/f'{identity}_{index:08d}.json',index)


def _read_source(record,task):
    _regular(record.path)
    source=record.path.with_suffix('.npz')
    _regular(source)
    marker=record.metadata_bytes()
    meta=json.loads(marker.decode('utf-8-sig'))
    Verification.validate_meta(meta,task,record.index)
    archive=record.archive_bytes(meta)
    flags=Verification.validate_arrays(io.BytesIO(archive),meta,task)
    return marker,meta,archive,flags


def _flush_dir(path):
    if os.name!='nt':
        fd=os.open(path,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)


def _publish(stage, directory):
    _flush_dir(stage)
    if os.name=='nt':
        # One same-volume namespace switch. Request write-through on Windows.
        import ctypes
        from ctypes import wintypes
        move=ctypes.WinDLL('kernel32',use_last_error=True).MoveFileExW
        move.argtypes=(wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.DWORD)
        move.restype=wintypes.BOOL
        if not move(os.fspath(stage),os.fspath(directory),8):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        stage.rename(directory)
        _flush_dir(directory.parent)


def compact_task(store,task_id,progress=None,cancel=None):
    task=store.get_task(task_id)
    folder=_dir(store,task_id)
    receipt=packed_receipt(folder,task_id)
    if receipt:
        return preflight_delete(store,task_id,receipt['receipt_id'],progress,cancel)
    # No worker writes legacy pairs in this release. New suffix commits can continue.
    stop=task['points'][0]['next_chunk']
    suffix=flat_segment_files(folder,task_id)
    count=min(stop,suffix[0][0]) if suffix else stop
    if task['chunks_deleted'] or not count:
        return dict(task_id=task_id,receipt_id=None,verified=True,cleaned=False,
                    chunks=0,frames=0,errors=0,segments=0,files=0,bytes=0,original_files=0,original_bytes=0)
    if _legacy(folder,task_id,count).path.exists():
        raise ValueError('旧批次超出已提交前缀，请先完整核验该任务')
    _discard(folder,task_id,'.packing')
    stage=folder/(task_id+'.packing')
    dest=folder/(task_id+'.packed')
    stage.mkdir()
    # Use exclusive ownership marker. Partial markers from process termination
    # are removed on retry only if there are no sample files in this new stage.
    atomic_json(stage/'owner.json',_owner(task_id))
    total_bytes=0
    totals={}
    temporal=None
    try:
        target=SegmentCatalog(stage,task_id)
        for i in range(count):
            _step(i,2*count,progress,cancel)
            marker,meta,archive,flags=_read_source(_legacy(folder,task_id,i),task)
            temporal=_validate_prefix(meta,flags,task,totals,temporal)
            # Staging is invisible to all normal readers until one directory
            # rename. Flush each finished file once instead of once per record.
            target.append(i,meta,archive,metadata_bytes=marker,durable=False)
            total_bytes+=len(marker)+len(archive)
        prefix_frames,prefix_errors=totals['frames'],totals['errors']
        # Newer suffix records remain untouched. Include their committed totals when
        # comparing the fixed point snapshot that initiated this conversion.
        for i in range(count,stop):
            if cancel and cancel():raise InterruptedError('整理已取消')
            meta=store.chunk_record(task_id,i).metadata()
            Verification.validate_meta(meta,task,i)
            from .measurements import merge
            merge(totals,meta)
            for k in TOTALS:
                if k in meta:totals[k]=totals.get(k,0)+meta[k]
            temporal=meta.get('temporal_after')
        point=task['points'][0]
        if any(point.get(k)!=totals.get(k) for k in (*TOTALS,'measurements')) or temporal!=point.get('temporal'):
            raise ValueError('提交批次累计结果与任务快照不一致，请先完整校验该任务')
        for part in target.parts:
            with part.path.open('r+b') as stream:os.fsync(stream.fileno())
        check=SegmentCatalog(stage,task_id)
        if check.next_index!=count:raise ValueError('整理后批次总数不一致')
        for i in range(count):
            _step(count+i,2*count,progress,cancel)
            a,b=_legacy(folder,task_id,i),check.record(i)
            _regular(a.path);_regular(a.path.with_suffix('.npz'))
            if a.metadata_bytes()!=b.metadata_bytes() or a.archive_bytes()!=b.archive_bytes():
                raise ValueError('整理前后逐批数据不一致')
        parts=[dict(name=p.path.name,count=len(p.records),size=p.end,sha256=file_sha(p.path)) for p in check.parts]
        receipt=dict(format=1,task_id=task_id,chunks=count,frames=prefix_frames,errors=prefix_errors,
                     sampling_hash=task['document']['sampling_hash'],segments=len(parts),
                     original_bytes=total_bytes,original_files=count*2,parts=parts)
        receipt['receipt_id']=receipt_digest(receipt)
        atomic_json(stage/'receipt.json',receipt)
        _step(2*count,2*count,progress,cancel)
        with store.lock:
            current=store.get_task(task_id)
            if (current['chunks_deleted'] or current['document']['sampling_hash']!=receipt['sampling_hash']
                    or current['points'][0]['next_chunk']<stop):
                raise ValueError('整理期间任务或已提交前缀发生变化')
            _publish(stage,dest)
            store._segments.pop(task_id,None)
            store._chunk_layout_generation[task_id]=store._chunk_layout_generation.get(task_id,0)+1
            store.verification.invalidate(task_id)
        return _summary(receipt)
    finally:
        if stage.exists():_discard(folder,task_id,'.packing')


def _checked_receipt(store,identity,key):
    folder=_dir(store,identity)
    receipt=packed_receipt(folder,identity)
    if not receipt or not key or receipt['receipt_id']!=key:
        raise ValueError('整理凭据已失效，请重新核验')
    task=store.get_task(identity)
    if (task['chunks_deleted'] or receipt['sampling_hash']!=task['document']['sampling_hash']
            or task['points'][0]['next_chunk']<receipt['chunks']):
        raise ValueError('整理凭据对应的采样快照或前缀发生变化')
    return folder,receipt


def _checked_records(folder,receipt):
    from .segments import scan_segment
    for spec,entry in zip(receipt['parts'],packed_files(folder,receipt['task_id'],receipt)):
        first,generation,path=entry
        _regular(path)
        if file_sha(path)!=spec['sha256']:raise ValueError('整理分段哈希变化，原件保留')
        seg=scan_segment(path,first,generation)
        if seg.torn or len(seg.records)!=spec['count'] or seg.end!=spec['size']:
            raise ValueError('整理分段不完整，原件保留')
        yield from seg.records


def _originals(folder,identity,record,allow_missing):
    source=_legacy(folder,identity,record.index)
    meta=record.metadata()
    for path,key in ((source.path,record.metadata_hash.hex()),(source.path.with_suffix('.npz'),meta['archive_sha256'])):
        if not _regular(path,allow_missing):continue
        info=path.stat()
        if file_sha(path)!=key:
            raise ValueError('旧文件内容已变化，原件保留：'+path.name)
        yield path,info


def preflight_delete(store,task_id,receipt_id,progress=None,cancel=None):
    folder,receipt=_checked_receipt(store,task_id,receipt_id)
    state=_cleanup_state(folder,receipt)
    result=_summary(receipt,state=='cleaned')
    files=size=0
    for record in _checked_records(folder,receipt):
        _step(record.index,receipt['chunks'],progress,cancel)
        for _,info in _originals(folder,task_id,record,state is not None):
            files+=1
            size+=info.st_size
    _step(receipt['chunks'],receipt['chunks'],progress,cancel)
    return dict(result,files=files,bytes=size,cleaned=state=='cleaned' and not files)


def delete_originals(store,task_id,receipt_id,progress=None,cancel=None):
    """Called only after user confirmation. Each resumed deletion rechecks its source."""
    folder,receipt=_checked_receipt(store,task_id,receipt_id)
    count=receipt['chunks']
    def before(done,total):_step(done,2*count,progress,cancel)
    preflight_delete(store,task_id,receipt_id,before,cancel)
    journal=folder/(task_id+'.packed')/'cleanup.json'
    atomic_json(journal,dict(receipt_id=receipt_id,state='deleting'))
    files=size=0
    for record in _checked_records(folder,receipt):
        _step(count+record.index,2*count,progress,cancel)
        for path,info in _originals(folder,task_id,record,True):
            fresh=path.lstat()
            if (fresh.st_ino,fresh.st_size,fresh.st_mtime_ns)!=(info.st_ino,info.st_size,info.st_mtime_ns):
                raise ValueError('删除前检测到文件变化：'+path.name)
            path.unlink()
            files+=1
            size+=info.st_size
    _flush_dir(folder)
    atomic_json(journal,dict(receipt_id=receipt_id,state='cleaned'))
    return dict(task_id=task_id,receipt_id=receipt_id,cleaned=True,deleted_files=files,deleted_bytes=size)

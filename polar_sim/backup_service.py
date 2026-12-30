"""Back up a committed prefix while simulations continue. SQLite progress counters are materialized into the portable snapshot."""
import contextlib
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import io
import json
import os
import re
import shutil
import stat
import struct
import uuid
import zipfile

from . import __version__
from .access import current_id, principal, visible
from .file_paths import StoragePath as Path
from .file_store import Store
from .io_utils import atomic_json, replace

BUFFER = 1024 * 1024
MAX_PAYLOAD = 200 * 1024**3
PART_BYTES = 32 * 1024**2
PART_RECORDS = 2048
MAX_PARTS = 100_000
MAX_FILES = 20_000_000
HEADER = struct.Struct('>HQ')
SAFE_NAME = re.compile(
    r'sequences/squence_\d{17}/(?:sequence\.json|summary\.json|events\.jsonl|'
    r'fer(?:-v\d+\.\d+\.\d+)?\.csv|batch_\d{17}\.json|code_\d{17}/'
    r'(?:code\.json|tasks\.json|fer(?:-v\d+\.\d+\.\d+)?\.csv|chunks/'
    r'task_\d{17}_(?:archive\.zip|\d{8,14}\.(?:json|npz)|\d{8,14}_\d{4,14}\.psg)))', re.ASCII)


def safe_remove(path,root):
    path=Path(path).resolve();root=Path(root).resolve()
    assert path!=root and path.is_relative_to(root)
    if path.exists():shutil.rmtree(path)


def validate_selection(identities):
    if (not isinstance(identities, list) or not 1 <= len(identities) <= 100 or
        any(not isinstance(s,str) or not re.fullmatch(r'squence_[0-9]{17}', s) for s in identities)
        or len(set(identities)) != len(identities)):
        raise ValueError('请选择 1～100 个不同序列')


@dataclass
class Snapshot:
    sequence: dict
    rows: list
    log_bytes: int


def capture(store, identities):
    """Pin copy-on-write catalog references and journal lengths, never enumerate chunks here."""
    validate_selection(identities)
    result = []
    with store.lock:
        wanted = set(identities)
        by_sequence = defaultdict(list)
        for row in store._rows.values():
            if row['sequence_id'] in wanted:
                by_sequence[row['sequence_id']].append(row)
        for sid in identities:
            if sid not in store._seqs or not visible(store._seqs[sid]):
                raise ValueError('所选序列不存在')
            folder = store.sequence_dir(sid)
            log = folder / 'events.jsonl'
            result.append(Snapshot(store._seqs[sid], by_sequence[sid], log.stat().st_size if log.exists() else 0))
    return result, (), [row['id'] for snap in result for row in snap.rows]


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def snapshot_sources(store, snapshots):
    """Produce (archive name, bytes or file path, frozen byte count)."""
    def blob(folder, value):
        data = encode(value)
        return folder.as_posix(), data, len(data)

    from pathlib import PurePosixPath
    for snap in snapshots:
        sid = snap.sequence['id']
        base = PurePosixPath('sequences') / sid
        folder = store.sequence_dir(sid)
        yield blob(base / 'sequence.json', snap.sequence)
        if snap.log_bytes:
            yield (base / 'events.jsonl').as_posix(), folder/'events.jsonl', snap.log_bytes
        batches = sorted({r['batch_id'] for r in snap.rows if r.get('batch_id')})
        for batch in batches:
            path = folder / (batch + '.json')
            yield (base / path.name).as_posix(), path, path.stat().st_size
        by_code = defaultdict(list)
        for row in snap.rows:
            by_code[row['document']['code_hash']].append(row)
        # Immutable CSVs from previous versions are scientific artifacts too.
        for name in [None, *snap.sequence['groups'].values()]:
            directory = folder / name if name else folder
            relative = base / name if name else base
            for path in directory.glob('fer*.csv'):
                if path.name != 'fer-v' + __version__ + '.csv' and SAFE_NAME.fullmatch((relative/path.name).as_posix()):
                    yield (relative/path.name).as_posix(), path, path.stat().st_size
        for code_hash, name in snap.sequence['groups'].items():
            group = base/name
            directory = folder/name
            rows = by_code[code_hash]
            code_file = directory/'code.json'
            if not rows and not code_file.exists():
                continue
            yield (group/'code.json').as_posix(), code_file, code_file.stat().st_size
            saved = [dict(r, document={k:v for k,v in r['document'].items() if k!='codes'}) for r in rows]
            yield blob(group/'tasks.json', dict(schema_version=1,code_hash=code_hash,tasks=saved))
            for row in rows:
                if row.get('archive'):
                    from .frame_archive import verified_file
                    if row['archive'].get('pending_removal'):
                        raise ValueError('归档原件清理尚未完成，请先完成清理')
                    path = verified_file(directory/'chunks'/(row['id']+'_archive.zip'), row['archive'])
                    yield (group/'chunks'/path.name).as_posix(), path, path.stat().st_size
                if row['chunks_deleted']:
                    continue
                identity = row['id']
                count = row['points'][0]['next_chunk']
                from .segments import segment_prefixes
                segments = list(segment_prefixes(directory/"chunks", identity, count))
                loose_count = min((int(p.stem.split('_')[-2]) for p, _ in segments), default=count)
                for index in range(min(count, loose_count)):
                    for suffix in ('.json','.npz'):
                        path = directory/'chunks'/f'{identity}_{index:08d}{suffix}'
                        yield (group/'chunks'/path.name).as_posix(), path, path.stat().st_size
                for path, limit in segments:
                    yield (group/'chunks'/path.name).as_posix(), path, limit


def pack(store, snapshots, files=(), *, progress=None, output=None):
    """Pack bounded groups. ZIP central directory and the manifest scale with parts."""
    path = output or store.root/'exports'/('backup_'+uuid.uuid4().hex+'.zip')
    temp = path.with_suffix('.part')
    part = None
    try:
        with zipfile.ZipFile(temp,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
            parts = []
            total = records = part_bytes = part_records = 0
            def finish_part():
                nonlocal part
                if part:
                    part.close()
                    parts.append(dict(path=part_name,sha256=checksum.hexdigest(),records=part_records))
                    part = None
            try:
                for name, source, size in snapshot_sources(store, snapshots):
                    if not SAFE_NAME.fullmatch(name) or size < 0 or total+size > MAX_PAYLOAD or records >= MAX_FILES:
                        raise ValueError('备份文件路径、大小或数量超出恢复上限')
                    if part and (part_records >= PART_RECORDS or part_bytes + size > PART_BYTES):
                        finish_part()
                    if part is None:
                        if len(parts) >= MAX_PARTS:
                            raise ValueError('备份分卷过多，请分别备份所选序列')
                        part_name = f'parts/{len(parts):06d}.bin'
                        part = z.open(part_name, 'w', force_zip64=True)
                        checksum = hashlib.sha256()
                        part_bytes = part_records = 0
                    key = name.encode('ascii')
                    prefix = HEADER.pack(len(key),size)+key
                    checksum.update(prefix)
                    part.write(prefix)
                    with (io.BytesIO(source) if isinstance(source,bytes) else source.open('rb')) as src:
                        remaining = size
                        while remaining:
                            data = src.read(min(BUFFER, remaining))
                            if not data:
                                raise ValueError('备份期间已固定的数据前缀缩短：'+name)
                            checksum.update(data)
                            part.write(data)
                            remaining -= len(data)
                            total += len(data)
                            if progress:progress(records,total)
                    records += 1
                    part_records += 1
                    part_bytes += size+len(prefix)
                    if progress:progress(records,total)
                finish_part()
            finally:
                if part:part.close()
            z.writestr('backup_manifest.json',encode(dict(schema_version=2,kind='polar_sequences',
                files_count=records,payload_bytes=total,parts=parts,sequence_count=len(snapshots),
                task_count=sum(len(s.rows) for s in snapshots),
                archived_task_count=sum(bool(t.get('archive')) for s in snapshots for t in s.rows))))
        if progress:progress(records,total)
        with temp.open('r+b') as stream:os.fsync(stream.fileno())
        replace(temp,path)
        return path
    finally:
        temp.unlink(missing_ok=True)


def safe_target(staging, name):
    if not isinstance(name,str) or not SAFE_NAME.fullmatch(name):
        raise ValueError('备份包含非序列数据文件：'+str(name)[:180])
    target = staging.joinpath(*name.split('/'))
    target.parent.mkdir(parents=True,exist_ok=True)
    return target


def unpack(z, staging, available):
    if len(z.filelist)>1_000_000 or len({i.filename.casefold() for i in z.filelist})!=len(z.filelist):
        raise ValueError('备份文件数量过多或路径重复')
    if 'backup_manifest.json' not in z.NameToInfo:raise ValueError('请选择完整序列 ZIP')
    info=z.getinfo('backup_manifest.json')
    if info.file_size > 128*1024**2:raise ValueError('备份清单过大')
    manifest=json.loads(z.read(info))
    if manifest.get('kind')!='polar_sequences':raise ValueError('备份格式不匹配')
    limit=min(MAX_PAYLOAD,available)
    if manifest.get('schema_version')==1:
        entries=manifest.get('files')
        if not isinstance(entries,list) or {e['path'] for e in entries}|{'backup_manifest.json'}!=set(z.NameToInfo) or len(entries)!=len(z.filelist)-1:
            raise ValueError('备份内容与清单不一致')
        if sum(z.getinfo(e['path']).file_size for e in entries)>limit:raise ValueError('恢复磁盘空间不足')
        for entry in entries:
            name=entry['path'];info=z.getinfo(name)
            if stat.S_ISLNK(info.external_attr>>16):raise ValueError('备份不能包含符号链接')
            with z.open(info) as src,safe_target(staging,name).open('xb') as dst:
                h=hashlib.sha256();size=0
                while data:=src.read(BUFFER):
                    dst.write(data);h.update(data);size+=len(data)
                if size!=entry['bytes'] or h.hexdigest()!=entry['sha256']:raise ValueError('文件校验失败：'+name)
        return
    if manifest.get('schema_version')!=2:raise ValueError('备份格式不匹配')
    parts=manifest.get('parts')
    if not isinstance(parts,list) or len(parts)>MAX_PARTS or len(parts)+1!=len(z.filelist):
        raise ValueError('备份分卷清单不一致')
    count=total=0
    if type(manifest.get('files_count')) is not int or not 0<=manifest['files_count']<=MAX_FILES:
        raise ValueError('备份文件数量超限')
    if type(manifest.get('payload_bytes')) is not int or not 0<=manifest['payload_bytes']<=limit:
        raise ValueError('恢复磁盘空间不足')
    for index, item in enumerate(parts):
        name=f'parts/{index:06d}.bin'
        if item.get('path')!=name or name not in z.NameToInfo or type(item.get('records')) is not int or not 1<=item['records']<=PART_RECORDS:
            raise ValueError('备份分卷路径或条目数无效')
        with z.open(name) as src:
            h=hashlib.sha256()
            def read(size):
                data=src.read(size)
                if len(data)!=size:raise ValueError('备份分卷截断')
                h.update(data)
                return data
            for _ in range(item['records']):
                n,size=HEADER.unpack(read(HEADER.size))
                if not 1<=n<=300 or total+size>limit or count>=MAX_FILES:raise ValueError('备份条目长度超限')
                name_in_part=read(n).decode('ascii')
                try:
                    with safe_target(staging,name_in_part).open('xb') as dst:
                        left=size
                        while left:
                            data=read(min(BUFFER,left));dst.write(data);left-=len(data)
                except FileExistsError:raise ValueError('备份条目重复') from None
                total+=size;count+=1
            if src.read(1) or h.hexdigest()!=item.get('sha256'):raise ValueError('备份分卷校验失败：'+name)
    if total!=manifest['payload_bytes'] or count!=manifest.get('files_count'):
        raise ValueError('备份累计长度或文件数量不一致')


def restore(store,archive):
    staging=store.root/'exports'/('restore_'+uuid.uuid4().hex)
    staging.mkdir();committed=[]
    restore_owner=current_id()
    scope=principal.set(None)
    try:
        with zipfile.ZipFile(archive) as z:
            unpack(z,staging,int(shutil.disk_usage(store.root).free*.8))
        source=Store(staging)
        if source.file_errors or not source.sequences():raise ValueError('备份文件校验失败：'+str(source.file_errors))
        old_tasks=source.tasks()
        for task in old_tasks:
            if not task['chunks_deleted'] or task.get('archive'):source.audit_task(task['id'])
        mapping={};missing_codes={};new_sequences=[]
        old_ids={*source._rows,*source._seqs,*(t['batch_id'] for t in old_tasks if t.get('batch_id'))}
        def fresh_id(prefix):
            while True:
                identity=store.new_id(prefix)
                if identity not in old_ids:return identity
        for seq in source.sequences(True):
            sid=fresh_id('squence');mapping[seq['id']]=sid
            directory=source.sequence_dir(seq['id'])
            sequence=deepcopy(source._seqs[seq['id']]);sequence.update(owner_id=restore_owner,id=sid,name=(seq['name']+' · 恢复')[:160],restored_from=seq['id'])
            task_ids={t['id']:fresh_id('task') for t in seq['tasks']}
            batches={t['batch_id']:fresh_id('batch') for t in seq['tasks'] if t.get('batch_id')}
            for code_hash,group in sequence['groups'].items():
                folder=directory/group
                if not (folder/'tasks.json').exists():continue
                value=json.loads((folder/'tasks.json').read_text(encoding='utf-8-sig'))
                code=json.loads((folder/'code.json').read_text(encoding='utf-8-sig'));missing_codes[code_hash]=code
                for row in value['tasks']:
                    old=row['id'];new=task_ids[old]
                    if row.get('archive') and (not row['chunks_deleted'] or row['archive'].get('pending_removal')):raise ValueError('备份包含未完成的归档操作')
                    row['chunk_owner_ids']=sorted(set([*row.get('chunk_owner_ids',[]),row.get('chunk_owner_id',old),old]))
                    row.update(id=new,sequence_id=sid,chunk_owner_id=new,restored_from_task_id=old,status='completed' if row['status']=='completed' else 'paused',error=None,scheduled=0)
                    if row.get('batch_id'):row['batch_id']=batches[row['batch_id']]
                chunks=folder/'chunks'
                renamed=folder/'restored_chunks'
                if chunks.exists():renamed.mkdir()
                with contextlib.ExitStack() as stack:
                    paths=stack.enter_context(os.scandir(chunks)) if chunks.exists() else ()
                    for entry in paths:
                        path=chunks/entry.name
                        old=path.name[:len('task_')+17]
                        if old not in task_ids:raise ValueError('备份包含未知任务的批次')
                        new=task_ids[old]
                        if old!=new:
                            if path.suffix=='.json':
                                metadata=json.loads(path.read_text(encoding='utf-8-sig'))
                                metadata['restored_task_id']=metadata.get('restored_task_id',metadata['task_id'])
                                metadata['task_id']=new
                                atomic_json(path,metadata)
                            target=renamed/(new+path.name[len(old):])
                            path.rename(target)
                if renamed.exists():
                    chunks.rmdir()
                    renamed.rename(chunks)
                atomic_json(folder/'tasks.json',value)
            for old,new in batches.items():
                path=directory/(old+'.json');value=json.loads(path.read_text(encoding='utf-8-sig'));value['task_ids']=[task_ids[t] for t in value['task_ids'] if t in task_ids];atomic_json(directory/(new+'.json'),value);path.unlink()
            atomic_json(directory/'sequence.json',sequence)
            new=directory.with_name(sid);directory.rename(new);new_sequences.append((new,sid))
        source.reload(True)
        if source.file_errors:raise ValueError('恢复后的快照校验失败：'+str(source.file_errors))
        for task in source.tasks():
            if not task['chunks_deleted'] or task.get('archive'):source.audit_task(task['id'])
        principal.reset(scope);scope=None
        with store.lock:
            for directory,sid in new_sequences:
                target=store.sequence_dir(sid)
                if target.exists():raise ValueError('恢复目录发生冲突')
                assert directory.resolve().is_relative_to(staging.resolve()) and target.resolve().parent==(store.root/'sequences').resolve()
                directory.rename(target);committed.append(target)
            known={c['code_hash'] for c in store.codes()}
            # Raw frame descriptors belong to the sampling snapshot. Never add
            # synthetic codes to the library on restore. Keep older user-defined
            # families even if they happen to share this reserved family name.
            from .signal_chain_v1 import uncoded
            def synthetic(code):
                return (code.get('family')=='x_uncoded' and code.get('definition')=={'source':'independent_uniform_v1'}
                        and isinstance(code.get('N'),int) and 2<=code['N']<=16384
                        and code.get('code_hash')==uncoded(code['N'])['code_hash'])
            fresh=[c for h,c in missing_codes.items() if h not in known and not synthetic(c)]
            if fresh:store.import_codes(fresh)
            store.reload(True)
            for _,sid in new_sequences:
                store.publish_sequence(sid);store.remember_seeds(store.get_sequence(sid)['tasks']);store.event(sid,'sequence_restored','已校验恢复；采样身份与错误位图保持，未完成任务为暂停状态')
        return dict(restored=[store.get_sequence(sid) for _,sid in new_sequences],id_mapping=mapping)
    except Exception:
        for path in committed:safe_remove(path,store.root/'sequences')
        store.reload(True);raise
    finally:
        if scope is not None:principal.reset(scope)
        safe_remove(staging,store.root/'exports')


def restore_plan(path, available):
    """Cheap, non-mutating manifest check. Full part and sample checks run on restore."""
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo('backup_manifest.json')
            if info.file_size > 128 * 1024**2:
                raise ValueError('备份清单过大')
            manifest = json.loads(z.read(info))
            if manifest['kind'] != 'polar_sequences' or manifest['schema_version'] not in (1, 2):
                raise ValueError('备份格式不匹配')
            if manifest['schema_version'] == 2:
                needed = manifest['payload_bytes']
                count = manifest['files_count']
            else:
                count = len(manifest['files'])
                needed = sum(z.getinfo(f['path']).file_size for f in manifest['files'])
            if (type(count) is not int or not 0 < count <= MAX_FILES or type(needed) is not int
                    or not 0 < needed <= min(MAX_PAYLOAD, int(available * .8))):
                raise ValueError('备份文件数量或大小异常，或恢复磁盘空间不足')
            return dict(version=manifest['schema_version'], files=count, bytes=needed,
                        archive_bytes=path.stat().st_size, available=available,
                        sequences=manifest.get('sequence_count'), tasks=manifest.get('task_count'),
                        archived=manifest.get('archived_task_count'))
    except (KeyError, AttributeError, TypeError, zipfile.BadZipFile, RuntimeError) as exc:
        raise ValueError('备份损坏或缺少清单') from exc

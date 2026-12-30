"""Append-only chunk storage. Logical NPZ archives retain their exact bytes.

A record is a checksummed header, JSON metadata, NPZ payload and commit trailer.
The writer fsyncs the complete record before publishing counters. An interrupted
tail stays in place. A subsequent append starts a new file at the missing index.
"""
from bisect import bisect_right
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
import re
import struct
import threading
import zlib

from .file_paths import StoragePath

MAX_RECORDS = 256
TARGET_BYTES = 64 * 1024**2
_MAGIC = b'PLRSEG01'
_DONE = b'PLRDONE1'
_BODY = struct.Struct('<8sQIQ32s')
_CRC = struct.Struct('<I')
_END = struct.Struct('<8sQ')
_HEAD_BYTES = _BODY.size + _CRC.size
_NAME = re.compile(r'(task_[0-9]{17})_([0-9]{8,})_([0-9]{4,})\.psg\Z')


@dataclass(frozen=True, slots=True)
class ChunkRecord:
    path: StoragePath
    index: int
    start: int = -1
    metadata_size: int = 0
    archive_size: int = 0
    metadata_hash: bytes = b''

    @property
    def end(self):
        return self.start + _HEAD_BYTES + self.metadata_size + self.archive_size + _END.size

    def metadata_bytes(self):
        if self.start < 0:
            return self.path.read_bytes()
        with self.path.open('rb') as stream:
            stream.seek(self.start + _HEAD_BYTES)
            data = stream.read(self.metadata_size)
        if sha256(data).digest() != self.metadata_hash:
            raise ValueError('分段记录元数据哈希不一致')
        return data

    def metadata(self):
        return json.loads(self.metadata_bytes().decode('utf-8-sig'))

    def archive_bytes(self, metadata=None):
        if self.start < 0:
            data = self.path.with_suffix('.npz').read_bytes()
        else:
            with self.path.open('rb') as stream:
                stream.seek(self.start + _HEAD_BYTES + self.metadata_size)
                data = stream.read(self.archive_size)
        expected = (metadata if metadata is not None else self.metadata())['archive_sha256']
        if sha256(data).hexdigest() != expected:
            raise ValueError('断点 npz 哈希不一致')
        return data


@dataclass
class Segment:
    path: StoragePath
    first: int
    generation: int
    records: list = field(default_factory=list)
    end: int = 0
    torn: bool = False


def packed_receipt(folder, owner):
    """A single published directory selects the immutable replacement prefix."""
    directory = folder / (owner + '.packed')
    if not directory.exists():
        return None
    if directory.is_symlink() or directory.resolve() != directory:
        raise ValueError('整理目录路径不安全')
    path = directory/'receipt.json'
    if path.resolve() != path:
        raise ValueError('整理凭据路径不安全')
    value = json.loads(path.read_text(encoding='utf-8'))
    body = dict(value)
    identity = body.pop('receipt_id', None)
    if (body.get('task_id') != owner or body.get('format') != 1 or not body.get('parts')
            or identity != receipt_digest(body)):
        raise ValueError('整理凭据不完整或已变化')
    return value


def receipt_digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                             allow_nan=False).encode('utf-8')).hexdigest()


def packed_files(folder, owner, receipt):
    directory = folder / (owner + '.packed')
    expected = 0
    entries = []
    for part in receipt['parts']:
        match = _NAME.fullmatch(part['name'])
        if not match or match[1] != owner or int(match[2]) != expected or not 0 < part['count'] <= MAX_RECORDS:
            raise ValueError('整理凭据中的分段顺序无效')
        path = directory/part['name']
        if path.resolve() != path or path.stat().st_size != part['size']:
            raise ValueError('整理后的分段长度或路径已变化')
        entries.append((expected,int(match[3]),path))
        expected += part['count']
    if expected != receipt['chunks']:
        raise ValueError('整理凭据的批次数不一致')
    return entries


def flat_segment_files(folder, owner):
    if not folder.exists():
        return []
    parts = []
    for path in folder.glob(owner + '_*.psg'):
        match = _NAME.fullmatch(path.name)
        if not match or match[1] != owner:
            raise ValueError('无效的分段文件名：' + path.name)
        parts.append((int(match[2]), int(match[3]), path))
    return sorted(parts)


def segment_files(folder, owner):
    receipt = packed_receipt(folder,owner)
    prefix = packed_files(folder,owner,receipt) if receipt else []
    return prefix + flat_segment_files(folder,owner)


def scan_segment(path, first, generation, stop=None):
    """Read headers/trailers only. An optional frozen prefix bounds active reads."""
    segment = Segment(path, first, generation)
    with path.open('rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        while segment.end < size and (stop is None or first + len(segment.records) < stop):
            start = segment.end
            stream.seek(start)
            header = stream.read(_HEAD_BYTES)
            if len(header) != _HEAD_BYTES:
                if header[:min(len(header), 8)] != _MAGIC[:min(len(header), 8)]:
                    raise ValueError('分段文件头损坏：' + path.name)
                segment.torn = True
                break
            body = header[:_BODY.size]
            magic, index, msize, asize, digest = _BODY.unpack(body)
            if (magic != _MAGIC or _CRC.unpack(header[_BODY.size:])[0] != zlib.crc32(body)
                    or index != first + len(segment.records) or not 0 < msize <= 2**20
                    or not 0 < asize <= 2**30):
                raise ValueError('分段记录头、长度或顺序错误：' + path.name)
            record = ChunkRecord(path, index, start, msize, asize, digest)
            if record.end > size:
                segment.torn = True
                break
            stream.seek(record.end - _END.size)
            if stream.read(_END.size) != _END.pack(_DONE, index):
                raise ValueError('分段提交标记损坏：' + path.name)
            segment.records.append(record)
            segment.end = record.end
    return segment


def segment_prefixes(folder, owner, count):
    """Physical file slices containing complete records through count/exclusive."""
    spans = []
    expected = None
    for first, generation, path in segment_files(folder, owner):
        if first >= count:
            break
        if expected is not None and first != expected:
            raise ValueError('分段备份遇到缺口或重复记录')
        segment = scan_segment(path, first, generation, stop=count)
        expected = first + len(segment.records)
        if segment.end:
            spans.append((path, segment.end))
    if expected is not None and expected != count:
        raise ValueError('分段备份缺少已提交的末尾')
    return spans


class SegmentCatalog:
    """In-memory record offsets rebuilt from segment headers, scoped per task."""
    def __init__(self, folder, owner, files=None, trusted=None):
        self.folder, self.owner = folder, owner
        self.lock = threading.RLock()
        self.parts, self.starts = [], []
        entries = segment_files(folder, owner) if files is None else files
        expected = None
        self.generations = {}
        for first, generation, path in entries:
            if expected is not None and first != expected:
                raise ValueError('分段批次存在缺口或重复')
            cached = (trusted or {}).get(path.name)
            if cached:
                part = Segment(path, first, generation, torn=cached['torn'])
                for offset, (msize, asize, mhash) in enumerate(cached['records']):
                    record = ChunkRecord(path, first + offset, part.end, msize, asize, bytes.fromhex(mhash))
                    part.records.append(record)
                    part.end = record.end
            else:
                part = scan_segment(path, first, generation)
            expected = first + len(part.records)
            self.generations[first] = max(generation, self.generations.get(first, -1))
            if part.records:
                self.parts.append(part)
                self.starts.append(first)
        self.first = entries[0][0] if entries else None
        self.next_index = expected
        if self.parts and self.parts[-1].path != entries[-1][2]:
            self.parts[-1].torn = True  # An interrupted new segment already followed it.

    def record(self, index):
        with self.lock:
            pos = bisect_right(self.starts, index) - 1
            if pos < 0:
                return ChunkRecord(self.folder / f'{self.owner}_{index:08d}.json', index)
            part = self.parts[pos]
            offset = index - part.first
            if offset >= len(part.records):
                raise ValueError('缺少已提交的分段批次')
            return part.records[offset]

    def append(self, index, meta, archive, *, metadata_bytes=None, durable=True):
        encoded = metadata_bytes if metadata_bytes is not None else json.dumps(
            meta, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
        mhash = sha256(encoded).digest()
        body = _BODY.pack(_MAGIC, index, len(encoded), len(archive), mhash)
        size = _HEAD_BYTES + len(encoded) + len(archive) + _END.size
        with self.lock:
            if self.next_index is not None and index != self.next_index:
                raise ValueError('拒绝覆盖已提交分段或跳过批次')
            part = self.parts[-1] if self.parts else None
            if (part is None or part.path.parent != self.folder or part.torn or len(part.records) >= MAX_RECORDS
                    or part.end + size > TARGET_BYTES):
                generation = self.generations.get(index, -1) + 1
                path = self.folder / f'{self.owner}_{index:08d}_{generation:04d}.psg'
                self.folder.mkdir(parents=True, exist_ok=True)
                stream = path.open('xb')
                part = Segment(path, index, generation)
                self.generations[index] = generation
                self.parts.append(part)
                self.starts.append(index)
            else:
                stream = part.path.open('ab')
            record = ChunkRecord(part.path, index, part.end, len(encoded), len(archive), mhash)
            try:
                with stream:
                    if stream.tell() != part.end:
                        raise ValueError('分段文件已被其他进程更改，需要重新核验')
                    stream.write(body + _CRC.pack(zlib.crc32(body)))
                    stream.write(encoded)
                    stream.write(archive)
                    stream.write(_END.pack(_DONE, index))
                    stream.flush()
                    if durable:os.fsync(stream.fileno())
            except BaseException:
                part.torn = True
                raise
            part.records.append(record)
            part.end = record.end
            if self.first is None:
                self.first = index
            self.next_index = index + 1
            return record

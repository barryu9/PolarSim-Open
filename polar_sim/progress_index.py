"""Small WAL index for hot counters only. The append-only segment is committed first."""
from contextlib import contextmanager
import hashlib
import json
import sqlite3
import threading


class ProgressIndex:
    """One scheduler connection, no persistent OS handle for offline tools."""
    def __init__(self, root):
        self.path = root / '.cache' / 'progress.sqlite3'
        self.lock = threading.RLock()
        self.connection = None
        self.error = None
        self.pending = set()

    def _open(self):
        self.path.parent.mkdir(exist_ok=True)
        if self.path.resolve() != self.path:
            raise ValueError('统计索引路径异常')
        db = sqlite3.connect(self.path, timeout=.3, check_same_thread=False, isolation_level=None)
        try:
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=NORMAL')
            db.execute('PRAGMA wal_autocheckpoint=256')
            db.execute('PRAGMA journal_size_limit=2097152')
            db.execute('CREATE TABLE IF NOT EXISTS progress('
                       'id TEXT PRIMARY KEY, sampling TEXT NOT NULL, updated REAL NOT NULL, '
                       'points BLOB NOT NULL, checksum BLOB NOT NULL) WITHOUT ROWID')
            return db
        except BaseException:
            db.close()
            raise

    def start(self):
        with self.lock:
            if self.connection is None and not self.error:
                try:
                    self.connection = self._open()
                except (OSError, sqlite3.Error, ValueError) as exc:
                    self.error = str(exc)

    def close(self):
        with self.lock:
            if self.connection is not None:
                self.connection.close()
                self.connection = None

    @contextmanager
    def _connect(self):
        with self.lock:
            db = self.connection or self._open()
            try:
                yield db
            finally:
                if db is not self.connection:
                    db.close()

    def update(self, row):
        if self.error:
            return False
        data = json.dumps(row['points'], ensure_ascii=False, allow_nan=False,
                          separators=(',', ':')).encode('utf-8')
        identity = row['id']
        args = (identity, row['document']['sampling_hash'], row['updated'], data,
                hashlib.sha256(data).digest())
        try:
            with self._connect() as db:
                db.execute('INSERT OR REPLACE INTO progress VALUES (?,?,?,?,?)', args)
                self.pending.add(identity)
            return True
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.error = str(exc)
            return False

    def discard(self, ids):
        ids = self.pending.intersection(ids)
        if not ids or self.error:
            return
        try:
            with self._connect() as db:
                db.execute('BEGIN')
                try:
                    db.executemany('DELETE FROM progress WHERE id=?', ((i,) for i in ids))
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
                self.pending.difference_update(ids)
        except (OSError, sqlite3.Error, ValueError) as exc:
            self.error = str(exc)

    def load(self):
        result = {}
        if not self.path.exists():
            return result
        try:
            with self._connect() as db:
                for identity, sampling, updated, data, checksum in db.execute('SELECT * FROM progress'):
                    self.pending.add(identity)
                    if isinstance(data, bytes) and hashlib.sha256(data).digest() == checksum:
                        result[identity] = (sampling, updated, json.loads(data))
                    else:
                        self.error = '统计索引局部损坏，请运行完整校验'
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            self.error = str(exc)
        return result

    def status(self):
        with self.lock:
            size = sum(p.stat().st_size for p in (self.path, self.path.with_suffix('.sqlite3-wal'))
                       if p.exists())
            return dict(engine='SQLite WAL', bytes=size, pending=len(self.pending), error=self.error,
                        fallback=bool(self.error))

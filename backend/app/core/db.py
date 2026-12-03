"""SQLite WAL connection helper and shared Contract v1 utilities."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parent / 'schema.sql'
UTC_RE = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{3})?Z$')


def parse_utc(value: str) -> datetime:
    if not isinstance(value, str) or not UTC_RE.match(value):
        raise ValueError(f'Mốc thời gian UTC không hợp lệ (cần dạng YYYY-MM-DDTHH:MM:SSZ): {value!r}')
    return datetime.fromisoformat(value[:-1] + '+00:00')


def format_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError('Datetime must be timezone-aware')
    utc = dt.astimezone(timezone.utc)
    ms = utc.microsecond // 1000
    return utc.strftime('%Y-%m-%dT%H:%M:%S') + f'.{ms:03d}Z'


def normalize_utc(value: str) -> str:
    return format_utc(parse_utc(value))


def now_utc_iso() -> str:
    return format_utc(datetime.now(timezone.utc))


def canonical_hash(payload: object) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False
    ).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def make_id(prefix: str) -> str:
    return f'{prefix}_{uuid.uuid4().hex[:16]}'


class Database:
    """Thread-safe SQLite WAL database with explicit transactions."""

    def __init__(self, db_path: str | Path = ':memory:') -> None:
        self.db_path = str(db_path)
        if self.db_path != ':memory:':
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._tx_depth = 0
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA foreign_keys = ON')
        self.conn.execute('PRAGMA busy_timeout = 5000')
        if self.db_path != ':memory:':
            self.conn.execute('PRAGMA journal_mode = WAL')
            self.conn.execute('PRAGMA synchronous = FULL')

    def init_schema(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding='utf-8')
        with self._lock:
            if self._tx_depth != 0:
                raise RuntimeError('Cannot run init_schema inside an active transaction')
            self.conn.executescript(sql)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            is_outer = self._tx_depth == 0
            if is_outer:
                self.conn.execute('BEGIN IMMEDIATE')
            self._tx_depth += 1
            try:
                yield self.conn
            except BaseException:
                self._tx_depth -= 1
                if is_outer:
                    self.conn.execute('ROLLBACK')
                raise
            else:
                self._tx_depth -= 1
                if is_outer:
                    self.conn.execute('COMMIT')

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self.conn

    def close(self) -> None:
        with self._lock:
            self.conn.close()

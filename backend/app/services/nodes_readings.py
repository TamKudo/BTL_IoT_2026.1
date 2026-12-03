"""Query services for /api/v1/nodes, /status, /latest, and /readings."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from backend.app.core.auth import require_home_access, resolve_allowed_homes
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database, parse_utc
from backend.app.core.errors import AppError
from backend.app.core.pagination import (
    decode_cursor,
    encode_cursor,
    validate_limit,
    validate_time_range,
)
from backend.app.schemas import NodeOut, NodeStatusOut, ReadingOut, SensorFlags
from backend.app.services.ingest import TELEMETRY_SCALAR_COLS


def _stored_sensor_flags(flags_json: str) -> dict[str, str]:
    flags = json.loads(flags_json)
    # Expose the stored VOC quality under the current output key.
    if 'sgp41' in flags and 'sgp40' not in flags:
        flags['sgp40'] = flags.pop('sgp41')
    return flags


def reading_from_row(row: sqlite3.Row) -> ReadingOut:
    data: dict[str, Any] = {col: row[col] for col in TELEMETRY_SCALAR_COLS}
    data.update({
        'timestamp': row['timestamp'],
        'scd40_sample_at': row['scd40_sample_at'],
        'time_synced': True,
        'sensor_flags': _stored_sensor_flags(row['sensor_flags_json']),
        'received_at': row['received_at'],
    })
    return ReadingOut.model_validate(data)


def list_nodes(
    db: Database,
    token: TokenInfo,
    *,
    home_id: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> tuple[list[NodeOut], str | None]:
    allowed_homes = resolve_allowed_homes(token, home_id)
    lim = validate_limit(limit)
    filters = {'home_id': home_id}
    clauses: list[str] = []
    params: list[Any] = []

    if allowed_homes is not None:
        placeholders = ','.join('?' for _ in allowed_homes)
        clauses.append(f'home_id IN ({placeholders})')
        params.extend(allowed_homes)
    if cursor is not None:
        (last_node_id,) = decode_cursor(cursor, 1, filters)
        clauses.append('node_id > ?')
        params.append(last_node_id)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ''
    sql = f'SELECT home_id, room_id, node_id FROM nodes {where} ORDER BY node_id ASC LIMIT ?'
    with db.read() as conn:
        rows = conn.execute(sql, [*params, lim + 1]).fetchall()

    has_more = len(rows) > lim
    page_rows = rows[:lim]
    items = [NodeOut(home_id=r['home_id'], room_id=r['room_id'], node_id=r['node_id']) for r in page_rows]
    next_cursor = encode_cursor([items[-1].node_id], filters) if has_more else None
    return items, next_cursor


def _compute_online(row: sqlite3.Row, now_dt: datetime, timeout_s: int) -> bool:
    state = row['status_state']
    if state == 'online_confirmed' and row['last_seen_at'] is not None:
        return (now_dt - parse_utc(row['last_seen_at'])).total_seconds() <= timeout_s
    if state == 'online_pending' and row['last_status_at'] is not None:
        return (now_dt - parse_utc(row['last_status_at'])).total_seconds() <= timeout_s
    return False


def get_node_status(
    db: Database,
    settings: Settings,
    token: TokenInfo,
    node_id: str,
    *,
    now: datetime | None = None,
) -> NodeStatusOut:
    with db.read() as conn:
        node = conn.execute('SELECT home_id, room_id, node_id FROM nodes WHERE node_id = ?', (node_id,)).fetchone()
        if node is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy nút cảm biến {node_id}')
        require_home_access(token, node['home_id'])
        status_row = conn.execute('SELECT * FROM node_status WHERE node_id = ?', (node_id,)).fetchone()

    if status_row is None:
        return NodeStatusOut(
            home_id=node['home_id'], room_id=node['room_id'], node_id=node['node_id'],
            boot_id=None, online=False, last_seen_at=None, missing_packets=0, sensor_flags=None,
        )

    now_dt = now if now is not None else datetime.now(timezone.utc)
    flags_json = status_row['sensor_flags_json']
    flags = SensorFlags.model_validate(_stored_sensor_flags(flags_json)) if flags_json else None
    return NodeStatusOut(
        home_id=node['home_id'],
        room_id=node['room_id'],
        node_id=node['node_id'],
        boot_id=status_row['boot_id'],
        online=_compute_online(status_row, now_dt, settings.online_timeout_s),
        last_seen_at=status_row['last_seen_at'],
        missing_packets=int(status_row['missing_packets']),
        sensor_flags=flags,
    )


def get_latest_reading(db: Database, token: TokenInfo, node_id: str) -> ReadingOut:
    with db.read() as conn:
        node = conn.execute('SELECT home_id FROM nodes WHERE node_id = ?', (node_id,)).fetchone()
        if node is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy nút cảm biến {node_id}')
        require_home_access(token, node['home_id'])
        row = conn.execute(
            'SELECT * FROM sensor_readings WHERE node_id = ? AND time_synced = 1 '
            'ORDER BY timestamp DESC, boot_id DESC, seq DESC LIMIT 1',
            (node_id,),
        ).fetchone()
    if row is None:
        raise AppError('NO_READING', f'Nút cảm biến {node_id} chưa có bản ghi hợp lệ nào')
    return reading_from_row(row)


def list_readings(
    db: Database,
    token: TokenInfo,
    *,
    home_id: str | None = None,
    room_id: str | None = None,
    node_id: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> tuple[list[ReadingOut], str | None]:
    allowed_homes = resolve_allowed_homes(token, home_id)
    norm_from, norm_to = validate_time_range(from_ts, to_ts)
    lim = validate_limit(limit)
    filters = {'home_id': home_id, 'room_id': room_id, 'node_id': node_id, 'from': norm_from, 'to': norm_to}

    clauses = ['time_synced = 1']
    params: list[Any] = []
    if allowed_homes is not None:
        placeholders = ','.join('?' for _ in allowed_homes)
        clauses.append(f'home_id IN ({placeholders})')
        params.extend(allowed_homes)
    if room_id is not None:
        clauses.append('room_id = ?')
        params.append(room_id)
    if node_id is not None:
        clauses.append('node_id = ?')
        params.append(node_id)
    if norm_from is not None:
        clauses.append('timestamp >= ?')
        params.append(norm_from)
    if norm_to is not None:
        clauses.append('timestamp < ?')
        params.append(norm_to)
    if cursor is not None:
        c_ts, c_node, c_boot, c_seq = decode_cursor(cursor, 4, filters)
        clauses.append('(timestamp, node_id, boot_id, seq) < (?, ?, ?, ?)')
        params.extend([c_ts, c_node, c_boot, c_seq])

    sql = (
        f"SELECT * FROM sensor_readings WHERE {' AND '.join(clauses)} "
        'ORDER BY timestamp DESC, node_id DESC, boot_id DESC, seq DESC LIMIT ?'
    )
    with db.read() as conn:
        rows = conn.execute(sql, [*params, lim + 1]).fetchall()

    has_more = len(rows) > lim
    items = [reading_from_row(r) for r in rows[:lim]]
    next_cursor = None
    if has_more:
        last = items[-1]
        next_cursor = encode_cursor([last.timestamp, last.node_id, last.boot_id, last.seq], filters)
    return items, next_cursor

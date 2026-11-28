"""Label session service (F3): CRUD, revision optimistic lock, history, and event linking."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.app.core.auth import require_home_access, resolve_allowed_homes
from backend.app.core.config import TokenInfo
from backend.app.core.db import Database, make_id, normalize_utc, now_utc_iso, parse_utc
from backend.app.core.errors import AppError
from backend.app.core.pagination import (
    decode_cursor,
    encode_cursor,
    validate_limit,
    validate_time_range,
)
from backend.app.schemas import ContextModel, LabelCreateIn, LabelOut, LabelPatchIn
from backend.app.services.idempotency import run_idempotent

_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    'active': frozenset({'active', 'completed', 'cancelled'}),
    'completed': frozenset({'completed', 'cancelled'}),
    'cancelled': frozenset(),
}


def _row_to_label(row: sqlite3.Row) -> LabelOut:
    return LabelOut.model_validate({
        'label_id': row['label_id'],
        'home_id': row['home_id'],
        'room_id': row['room_id'],
        'source_label': row['source_label'],
        'start_at': row['start_at'],
        'end_at': row['end_at'],
        'state': row['state'],
        'context': json.loads(row['context_json']),
        'details': row['details'],
        'label_quality': row['label_quality'],
        'revision': row['revision'],
    })


def sync_event_labels_for_room(conn: sqlite3.Connection, home_id: str, room_id: str) -> None:
    """Recompute label_ids_json on all events in (home_id, room_id) from completed+confirmed labels."""
    events = conn.execute(
        'SELECT event_id, start_at, end_at, label_ids_json FROM detected_events '
        'WHERE home_id = ? AND room_id = ?',
        (home_id, room_id),
    ).fetchall()
    if not events:
        return

    labels = conn.execute(
        'SELECT label_id, start_at, end_at FROM label_sessions '
        "WHERE home_id = ? AND room_id = ? AND state = 'completed' AND label_quality = 'confirmed' "
        'ORDER BY start_at ASC, label_id ASC',
        (home_id, room_id),
    ).fetchall()

    now = now_utc_iso()
    for ev in events:
        ev_start: str = ev['start_at']
        ev_end: str | None = ev['end_at']
        matched_ids = [
            lbl['label_id']
            for lbl in labels
            if lbl['end_at'] > ev_start and (ev_end is None or lbl['start_at'] < ev_end)
        ]
        new_json = json.dumps(matched_ids, separators=(',', ':'))
        if new_json != ev['label_ids_json']:
            conn.execute(
                'UPDATE detected_events SET label_ids_json = ?, updated_at = ? WHERE event_id = ?',
                (new_json, now, ev['event_id']),
            )


def create_label(
    db: Database,
    token: TokenInfo,
    payload: LabelCreateIn,
    *,
    idempotency_key: str | None = None,
) -> tuple[LabelOut, bool]:
    require_home_access(token, payload.home_id)
    norm_start = normalize_utc(payload.start_at)
    ctx_dict = payload.context.model_dump(mode='json')
    req_canonical = {
        'home_id': payload.home_id,
        'room_id': payload.room_id,
        'source_label': payload.source_label,
        'start_at': norm_start,
        'context': ctx_dict,
        'details': payload.details,
        'label_quality': payload.label_quality,
    }

    with db.transaction() as conn:
        home = conn.execute('SELECT 1 FROM homes WHERE home_id = ?', (payload.home_id,)).fetchone()
        if home is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy hộ gia đình {payload.home_id}')

        def _insert() -> dict[str, Any]:
            label_id = make_id('L')
            now = now_utc_iso()
            ctx_json = json.dumps(ctx_dict, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
            conn.execute(
                'INSERT INTO label_sessions('
                'label_id, home_id, room_id, source_label, start_at, end_at, state, '
                'context_json, details, label_quality, revision, history_json, created_at, updated_at) '
                "VALUES(?, ?, ?, ?, ?, NULL, 'active', ?, ?, ?, 1, '[]', ?, ?)",
                (
                    label_id, payload.home_id, payload.room_id, payload.source_label,
                    norm_start, ctx_json, payload.details, payload.label_quality, now, now,
                ),
            )
            created_label = LabelOut(
                label_id=label_id,
                home_id=payload.home_id,
                room_id=payload.room_id,
                source_label=payload.source_label,
                start_at=norm_start,
                end_at=None,
                state='active',
                context=ContextModel.model_validate(ctx_dict),
                details=payload.details,
                label_quality=payload.label_quality,
                revision=1,
            )
            return created_label.model_dump(mode='json')

        resp_dict, replayed = run_idempotent(
            conn,
            caller_id=token.token_id,
            route_key='POST /api/v1/labels',
            idempotency_key=idempotency_key,
            request_payload=req_canonical,
            create_fn=_insert,
        )

    return LabelOut.model_validate(resp_dict), replayed


def patch_label(
    db: Database,
    token: TokenInfo,
    label_id: str,
    patch: LabelPatchIn,
) -> LabelOut:
    fields = patch.model_fields_set

    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM label_sessions WHERE label_id = ?', (label_id,)).fetchone()
        if row is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy phiên nhãn {label_id}')
        require_home_access(token, row['home_id'])

        current_rev: int = int(row['revision'])
        if patch.revision != current_rev:
            raise AppError('CONFLICT', 'Revision của phiên nhãn đã thay đổi, vui lòng tải lại bản mới nhất')

        current_state: str = row['state']
        next_state = patch.state if 'state' in fields and patch.state is not None else current_state
        if next_state not in _ALLOWED_TRANSITIONS[current_state]:
            raise AppError('CONFLICT', f'Không thể chuyển trạng thái phiên nhãn từ {current_state} sang {next_state}')

        next_source = patch.source_label if 'source_label' in fields else row['source_label']
        next_start = normalize_utc(patch.start_at) if 'start_at' in fields and patch.start_at is not None else row['start_at']
        if 'end_at' in fields:
            next_end = normalize_utc(patch.end_at) if patch.end_at is not None else None
        else:
            next_end = row['end_at']

        if 'context' in fields and patch.context is not None:
            next_ctx_dict = patch.context.model_dump(mode='json')
        else:
            next_ctx_dict = json.loads(row['context_json'])

        next_details = patch.details if 'details' in fields else row['details']
        next_quality = patch.label_quality if 'label_quality' in fields else row['label_quality']

        if next_state == 'active' and next_end is not None:
            raise AppError('VALIDATION_ERROR', 'Phiên nhãn ở trạng thái active phải có end_at là null')
        if next_state == 'completed' and (next_end is None or parse_utc(next_end) <= parse_utc(next_start)):
            raise AppError('VALIDATION_ERROR', 'Phiên nhãn đã hoàn thành (completed) phải có end_at lớn hơn start_at')
        if next_state == 'cancelled' and next_end is not None and parse_utc(next_end) <= parse_utc(next_start):
            raise AppError('VALIDATION_ERROR', 'Phiên nhãn đã hủy (cancelled) có end_at phải lớn hơn start_at')

        now = now_utc_iso()
        history: list[dict[str, Any]] = json.loads(row['history_json'])
        history.append({
            'revision': current_rev,
            'source_label': row['source_label'],
            'start_at': row['start_at'],
            'end_at': row['end_at'],
            'state': current_state,
            'context': json.loads(row['context_json']),
            'details': row['details'],
            'label_quality': row['label_quality'],
            'replaced_at': now,
            'changed_by': token.token_id,
        })

        next_rev = current_rev + 1
        ctx_json = json.dumps(next_ctx_dict, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
        history_json = json.dumps(history, ensure_ascii=False, separators=(',', ':'))

        cur = conn.execute(
            'UPDATE label_sessions SET source_label = ?, start_at = ?, end_at = ?, state = ?, '
            'context_json = ?, details = ?, label_quality = ?, revision = ?, history_json = ?, '
            'updated_at = ? WHERE label_id = ? AND revision = ?',
            (
                next_source, next_start, next_end, next_state, ctx_json, next_details,
                next_quality, next_rev, history_json, now, label_id, current_rev,
            ),
        )
        if cur.rowcount != 1:
            raise AppError('CONFLICT', 'Revision của phiên nhãn đã thay đổi, vui lòng tải lại bản mới nhất')

        sync_event_labels_for_room(conn, row['home_id'], row['room_id'])
        updated = conn.execute('SELECT * FROM label_sessions WHERE label_id = ?', (label_id,)).fetchone()

    return _row_to_label(updated)


def list_labels(
    db: Database,
    token: TokenInfo,
    *,
    home_id: str | None = None,
    room_id: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
    include_cancelled: bool = False,
) -> tuple[list[LabelOut], str | None]:
    allowed_homes = resolve_allowed_homes(token, home_id)
    norm_from, norm_to = validate_time_range(from_ts, to_ts)
    lim = validate_limit(limit)
    filters = {'home_id': home_id, 'room_id': room_id, 'from': norm_from, 'to': norm_to}

    clauses: list[str] = []
    params: list[Any] = []
    if not include_cancelled:
        clauses.append("state != 'cancelled'")
    if allowed_homes is not None:
        placeholders = ','.join('?' for _ in allowed_homes)
        clauses.append(f'home_id IN ({placeholders})')
        params.extend(allowed_homes)
    if room_id is not None:
        clauses.append('room_id = ?')
        params.append(room_id)
    if norm_from is not None:
        clauses.append('(end_at IS NULL OR end_at > ?)')
        params.append(norm_from)
    if norm_to is not None:
        clauses.append('start_at < ?')
        params.append(norm_to)
    if cursor is not None:
        c_start, c_id = decode_cursor(cursor, 2, filters)
        clauses.append('(start_at, label_id) < (?, ?)')
        params.extend([c_start, c_id])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ''
    sql = f'SELECT * FROM label_sessions {where} ORDER BY start_at DESC, label_id DESC LIMIT ?'
    with db.read() as conn:
        rows = conn.execute(sql, [*params, lim + 1]).fetchall()

    has_more = len(rows) > lim
    items = [_row_to_label(r) for r in rows[:lim]]
    next_cursor = encode_cursor([items[-1].start_at, items[-1].label_id], filters) if has_more else None
    return items, next_cursor

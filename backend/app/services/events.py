"""Event lifecycle and prediction services (F4, F5, F6) aligned with Contract v1."""
from __future__ import annotations

import json
import sqlite3
from typing import Any, get_args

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
from backend.app.schemas import (
    EventCreateIn,
    EventIdOut,
    EventOut,
    EventPatchedOut,
    EventPatchIn,
    EventSummaryOut,
    PredictionConfirmationIn,
    PredictionConfirmationOut,
    PredictionConfirmationRecord,
    PredictionCreateIn,
    PredictionIdOut,
    PredictionOut,
    SourceLabel,
)
from backend.app.services.idempotency import run_idempotent
from backend.app.services.labels import sync_event_labels_for_room

VALID_SOURCE_LABELS = frozenset(get_args(SourceLabel))


_EVENT_SCALAR_COLS = (
    'event_id', 'home_id', 'room_id', 'node_id', 'start_at', 'detected_at',
    'feature_version', 'status', 'end_at',
)
_PRED_SCALAR_COLS = (
    'prediction_id', 'event_id', 'window_s', 'as_of', 'feature_version',
    'source_label', 'confidence', 'model_version', 'method',
    'decision_status', 'review_of_prediction_id',
)


def _event_base_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {**{c: row[c] for c in _EVENT_SCALAR_COLS}, 'label_ids': json.loads(row['label_ids_json'])}


def _stored_features(features_json: str | None) -> dict[str, Any] | None:
    if features_json is None:
        return None
    features = json.loads(features_json)
    features['values'].pop('nox_raw_delta', None)
    return features


def _row_to_prediction(row: sqlite3.Row) -> PredictionOut:
    data: dict[str, Any] = {c: row[c] for c in _PRED_SCALAR_COLS}
    data['features'] = _stored_features(row['features_json'])
    if row['method'] == 'llm':
        data['explanation'] = row['explanation']
        data['follow_up_question'] = row['follow_up_question']
    elif row['explanation'] is not None:
        data['explanation'] = row['explanation']
    return PredictionOut.model_validate(data)


def _normalize_features_json(features_dict: dict[str, Any] | None) -> tuple[str | None, str | None]:
    if features_dict is None:
        return None, None
    norm_as_of = normalize_utc(features_dict['as_of'])
    normalized = {'as_of': norm_as_of, 'values': features_dict['values']}
    return json.dumps(normalized, sort_keys=True, separators=(',', ':'), ensure_ascii=False), norm_as_of


def create_event(
    db: Database,
    token: TokenInfo,
    payload: EventCreateIn,
    *,
    idempotency_key: str | None = None,
) -> tuple[EventIdOut, bool]:
    require_home_access(token, payload.home_id)
    norm_start = normalize_utc(payload.start_at)
    norm_detected = normalize_utc(payload.detected_at)
    req_canonical = {**payload.model_dump(mode='json'), 'start_at': norm_start, 'detected_at': norm_detected}

    with db.transaction() as conn:
        node = conn.execute(
            'SELECT home_id, room_id FROM nodes WHERE node_id = ?', (payload.node_id,)
        ).fetchone()
        if node is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy nút cảm biến {payload.node_id}')
        if node['home_id'] != payload.home_id or node['room_id'] != payload.room_id:
            raise AppError('VALIDATION_ERROR', f'Nút {payload.node_id} không thuộc {payload.home_id}/{payload.room_id}')

        def _insert() -> dict[str, Any]:
            event_id = make_id('E')
            now = now_utc_iso()
            conn.execute(
                'INSERT INTO detected_events('
                'event_id, home_id, room_id, node_id, start_at, detected_at, end_at, status, '
                'feature_version, features_json, features_as_of, label_ids_json, '
                'latest_prediction_id, latest_source_label, created_at, updated_at) '
                "VALUES(?, ?, ?, ?, ?, ?, NULL, 'ongoing', ?, NULL, NULL, '[]', NULL, NULL, ?, ?)",
                (
                    event_id, payload.home_id, payload.room_id, payload.node_id,
                    norm_start, norm_detected, payload.feature_version, now, now,
                ),
            )
            return {'event_id': event_id}

        resp_dict, replayed = run_idempotent(
            conn,
            caller_id=token.token_id,
            route_key='POST /internal/v1/events',
            idempotency_key=idempotency_key,
            request_payload=req_canonical,
            create_fn=_insert,
        )

    return EventIdOut.model_validate(resp_dict), replayed


def patch_event(
    db: Database,
    token: TokenInfo,
    event_id: str,
    payload: EventPatchIn,
) -> EventPatchedOut:
    norm_end = normalize_utc(payload.end_at) if payload.end_at is not None else None
    feat_raw = payload.features.model_dump(mode='json') if payload.features is not None else None
    next_feat_json, next_feat_as_of = _normalize_features_json(feat_raw)

    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM detected_events WHERE event_id = ?', (event_id,)).fetchone()
        if row is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy sự kiện {event_id}')
        require_home_access(token, row['home_id'])

        if payload.status == 'closed' and (norm_end is None or parse_utc(norm_end) < parse_utc(row['detected_at'])):
            raise AppError('VALIDATION_ERROR', 'Sự kiện đã đóng phải có end_at lớn hơn hoặc bằng detected_at')

        if row['status'] == 'closed':
            if payload.status == 'ongoing':
                raise AppError('CONFLICT', 'Không thể mở lại sự kiện đã đóng')
            stored_feat_json, _ = _normalize_features_json(_stored_features(row['features_json']))
            if norm_end == row['end_at'] and next_feat_json == stored_feat_json:
                return EventPatchedOut(event_id=event_id, status='closed')
            raise AppError('CONFLICT', 'Sự kiện đã đóng, không thể cập nhật với dữ liệu khác bản đã lưu')

        prev_as_of: str | None = row['features_as_of']
        if prev_as_of is not None and (next_feat_as_of is None or parse_utc(next_feat_as_of) < parse_utc(prev_as_of)):
            raise AppError('CONFLICT', 'Snapshot đặc trưng cũ hơn snapshot đã lưu của sự kiện')

        now = now_utc_iso()
        conn.execute(
            'UPDATE detected_events SET status = ?, end_at = ?, features_json = ?, '
            'features_as_of = ?, updated_at = ? WHERE event_id = ?',
            (payload.status, norm_end, next_feat_json, next_feat_as_of, now, event_id),
        )
        if payload.status == 'closed':
            sync_event_labels_for_room(conn, row['home_id'], row['room_id'])

    return EventPatchedOut(event_id=event_id, status=payload.status)


def create_prediction(
    db: Database,
    token: TokenInfo,
    event_id: str,
    payload: PredictionCreateIn,
    *,
    idempotency_key: str | None = None,
) -> tuple[PredictionIdOut, bool]:
    norm_as_of = normalize_utc(payload.as_of)
    feat_json, _ = _normalize_features_json(payload.features.model_dump(mode='json'))
    assert feat_json is not None

    req_canonical = payload.model_dump(mode='json')
    req_canonical['as_of'] = norm_as_of
    req_canonical['features'] = json.loads(feat_json)

    with db.transaction() as conn:
        event = conn.execute('SELECT home_id FROM detected_events WHERE event_id = ?', (event_id,)).fetchone()
        if event is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy sự kiện {event_id}')
        require_home_access(token, event['home_id'])

        if payload.method == 'llm':
            orig = conn.execute(
                'SELECT event_id, method, window_s, as_of FROM predictions WHERE prediction_id = ?',
                (payload.review_of_prediction_id,),
            ).fetchone()
            if orig is None:
                raise AppError('NOT_FOUND', f'Không tìm thấy dự đoán gốc {payload.review_of_prediction_id}')
            if orig['event_id'] != event_id or orig['method'] == 'llm':
                raise AppError('VALIDATION_ERROR', 'review_of_prediction_id phải là dự đoán ML/rule thuộc cùng sự kiện')
            if orig['as_of'] != norm_as_of or orig['window_s'] != payload.window_s:
                raise AppError('VALIDATION_ERROR', 'Dự đoán LLM phải dùng cùng as_of và window_s với dự đoán gốc')

        def _insert() -> dict[str, Any]:
            pred_id = make_id('P')
            now = now_utc_iso()
            conn.execute(
                'INSERT INTO predictions('
                'prediction_id, event_id, window_s, as_of, feature_version, features_json, '
                'source_label, confidence, model_version, method, decision_status, '
                'review_of_prediction_id, explanation, follow_up_question, created_at) '
                'VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    pred_id, event_id, payload.window_s, norm_as_of, payload.feature_version, feat_json,
                    payload.source_label, payload.confidence, payload.model_version, payload.method,
                    payload.decision_status, payload.review_of_prediction_id,
                    payload.explanation, payload.follow_up_question, now,
                ),
            )
            latest = conn.execute(
                'SELECT prediction_id, source_label FROM predictions '
                'WHERE event_id = ? ORDER BY as_of DESC, seq_order DESC LIMIT 1',
                (event_id,),
            ).fetchone()
            conn.execute(
                'UPDATE detected_events SET latest_prediction_id = ?, latest_source_label = ?, '
                'updated_at = ? WHERE event_id = ?',
                (latest['prediction_id'], latest['source_label'], now, event_id),
            )
            return {'prediction_id': pred_id}

        resp_dict, replayed = run_idempotent(
            conn,
            caller_id=token.token_id,
            route_key=f'POST /internal/v1/events/{event_id}/predictions',
            idempotency_key=idempotency_key,
            request_payload=req_canonical,
            create_fn=_insert,
        )

    return PredictionIdOut.model_validate(resp_dict), replayed


def save_prediction_confirmation(
    db: Database,
    token: TokenInfo,
    prediction_id: str,
    payload: PredictionConfirmationIn,
    *,
    idempotency_key: str | None = None,
) -> tuple[PredictionConfirmationOut, bool]:
    norm_answered_at = normalize_utc(payload.answered_at) if payload.answered_at is not None else None
    ctx_patch = payload.context_patch.model_dump(mode='json') if payload.context_patch is not None else None
    req_canonical: dict[str, Any] = {
        'answer': payload.answer,
        'confirmed_source_label': payload.confirmed_source_label,
        'context_patch': ctx_patch,
        'answered_at': norm_answered_at,
    }

    with db.transaction() as conn:
        row = conn.execute(
            'SELECT p.prediction_id, p.event_id, p.method, p.follow_up_question, '
            'p.user_confirmation_json, e.home_id '
            'FROM predictions p JOIN detected_events e ON e.event_id = p.event_id '
            'WHERE p.prediction_id = ?',
            (prediction_id,),
        ).fetchone()
        if row is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy dự đoán {prediction_id}')
        require_home_access(token, row['home_id'])

        question = row['follow_up_question']
        if row['method'] != 'llm' or question is None or not str(question).strip():
            raise AppError(
                'VALIDATION_ERROR',
                'Chỉ có thể lưu xác nhận cho dự đoán LLM có câu hỏi kèm theo (follow_up_question)',
            )

        def _save() -> dict[str, Any]:
            if row['user_confirmation_json'] is not None:
                raise AppError('CONFLICT', f'Dự đoán {prediction_id} đã được người dùng xác nhận trước đó')
            now = now_utc_iso()
            record = PredictionConfirmationRecord.model_validate({
                'answer': payload.answer,
                'confirmed_source_label': payload.confirmed_source_label,
                'context_patch': ctx_patch,
                'answered_at': norm_answered_at if norm_answered_at is not None else now,
                'recorded_at': now,
            })
            record_dict = record.model_dump(mode='json')
            record_json = json.dumps(record_dict, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
            conn.execute(
                'UPDATE predictions SET user_confirmation_json = ? WHERE prediction_id = ?',
                (record_json, prediction_id),
            )
            return {
                'prediction_id': prediction_id,
                'event_id': row['event_id'],
                'confirmation': record_dict,
            }

        resp_dict, replayed = run_idempotent(
            conn,
            caller_id=token.token_id,
            route_key=f'POST /api/v1/predictions/{prediction_id}/confirmation',
            idempotency_key=idempotency_key,
            request_payload=req_canonical,
            create_fn=_save,
        )

    return PredictionConfirmationOut.model_validate(resp_dict), replayed


def get_prediction_confirmation(
    db: Database,
    token: TokenInfo,
    prediction_id: str,
) -> PredictionConfirmationOut:
    with db.read() as conn:
        row = conn.execute(
            'SELECT p.prediction_id, p.event_id, p.user_confirmation_json, e.home_id '
            'FROM predictions p JOIN detected_events e ON e.event_id = p.event_id '
            'WHERE p.prediction_id = ?',
            (prediction_id,),
        ).fetchone()
        if row is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy dự đoán {prediction_id}')
        require_home_access(token, row['home_id'])

    confirmation = (
        PredictionConfirmationRecord.model_validate(json.loads(row['user_confirmation_json']))
        if row['user_confirmation_json'] is not None
        else None
    )
    return PredictionConfirmationOut(
        prediction_id=row['prediction_id'],
        event_id=row['event_id'],
        confirmation=confirmation,
    )


def get_event_detail(db: Database, token: TokenInfo, event_id: str) -> EventOut:
    with db.read() as conn:
        row = conn.execute('SELECT * FROM detected_events WHERE event_id = ?', (event_id,)).fetchone()
        if row is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy sự kiện {event_id}')
        require_home_access(token, row['home_id'])
        pred_rows = conn.execute(
            'SELECT * FROM predictions WHERE event_id = ? ORDER BY as_of ASC, seq_order ASC',
            (event_id,),
        ).fetchall()

    return EventOut.model_validate({
        **_event_base_dict(row),
        'features': _stored_features(row['features_json']),
        'predictions': [_row_to_prediction(p).model_dump(mode='json') for p in pred_rows],
    })


def list_events(
    db: Database,
    token: TokenInfo,
    *,
    home_id: str | None = None,
    room_id: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
    source_label: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> tuple[list[EventSummaryOut], str | None]:
    allowed_homes = resolve_allowed_homes(token, home_id)
    norm_from, norm_to = validate_time_range(from_ts, to_ts)
    if source_label is not None and source_label not in VALID_SOURCE_LABELS:
        raise AppError('VALIDATION_ERROR', f'Mã nguồn source_label không hợp lệ: {source_label}')
    lim = validate_limit(limit)
    filters = {'home_id': home_id, 'room_id': room_id, 'from': norm_from, 'to': norm_to, 'source_label': source_label}

    clauses: list[str] = []
    params: list[Any] = []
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
    if source_label is not None:
        clauses.append('latest_source_label = ?')
        params.append(source_label)
    if cursor is not None:
        c_start, c_id = decode_cursor(cursor, 2, filters)
        clauses.append('(start_at, event_id) < (?, ?)')
        params.extend([c_start, c_id])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ''
    sql = f'SELECT * FROM detected_events {where} ORDER BY start_at DESC, event_id DESC LIMIT ?'

    with db.read() as conn:
        rows = conn.execute(sql, [*params, lim + 1]).fetchall()
        page_rows = rows[:lim]
        pred_ids = [r['latest_prediction_id'] for r in page_rows if r['latest_prediction_id'] is not None]
        pred_map: dict[str, PredictionOut] = {}
        if pred_ids:
            ph = ','.join('?' for _ in pred_ids)
            for p_row in conn.execute(f'SELECT * FROM predictions WHERE prediction_id IN ({ph})', pred_ids):
                pred_map[p_row['prediction_id']] = _row_to_prediction(p_row)

    has_more = len(rows) > lim
    items = [
        EventSummaryOut.model_validate({
            **_event_base_dict(r),
            'latest_prediction': (
                pred_map[r['latest_prediction_id']].model_dump(mode='json')
                if r['latest_prediction_id'] in pred_map
                else None
            ),
        })
        for r in page_rows
    ]
    next_cursor = encode_cursor([items[-1].start_at, items[-1].event_id], filters) if has_more else None
    return items, next_cursor

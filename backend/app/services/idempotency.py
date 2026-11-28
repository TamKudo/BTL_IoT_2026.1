"""Transactional Idempotency-Key helper for retry-safe POST operations (Contract 2.3)."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from backend.app.core.db import canonical_hash, now_utc_iso
from backend.app.core.errors import AppError

MAX_IDEMPOTENCY_KEY_LEN = 128


def validate_idempotency_key(key: str | None) -> str | None:
    if key is None:
        return None
    stripped = key.strip()
    if not stripped or len(stripped) > MAX_IDEMPOTENCY_KEY_LEN:
        raise AppError(
            'VALIDATION_ERROR',
            f'Header Idempotency-Key phải dài 1..{MAX_IDEMPOTENCY_KEY_LEN} ký tự không rỗng',
        )
    return stripped


def run_idempotent(
    conn: sqlite3.Connection,
    *,
    caller_id: str,
    route_key: str,
    idempotency_key: str | None,
    request_payload: object,
    create_fn: Callable[[], dict[str, Any]],
) -> tuple[dict[str, Any], bool]:
    """Execute create_fn once per (caller_id, route_key, idempotency_key).

    Must be called inside an active Database.transaction().
    Returns (response_dict, replayed).
    """
    clean_key = validate_idempotency_key(idempotency_key)
    if clean_key is None:
        return create_fn(), False

    req_hash = canonical_hash(request_payload)
    existing = conn.execute(
        'SELECT request_hash, response_body_json FROM idempotency_keys '
        'WHERE caller_id = ? AND route_key = ? AND idempotency_key = ?',
        (caller_id, route_key, clean_key),
    ).fetchone()

    if existing is not None:
        if existing['request_hash'] != req_hash:
            raise AppError('CONFLICT', 'Khóa Idempotency-Key đã được dùng trước đó với nội dung payload khác')
        return json.loads(existing['response_body_json']), True

    response_dict = create_fn()
    conn.execute(
        'INSERT INTO idempotency_keys('
        'caller_id, route_key, idempotency_key, request_hash, response_body_json, created_at) '
        'VALUES(?, ?, ?, ?, ?, ?)',
        (
            caller_id,
            route_key,
            clean_key,
            req_hash,
            json.dumps(response_dict, ensure_ascii=False, separators=(',', ':')),
            now_utc_iso(),
        ),
    )
    return response_dict, False

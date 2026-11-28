"""Opaque keyset cursor pagination and time-range validation."""
from __future__ import annotations

import base64
import json
from collections.abc import Mapping

from backend.app.core.db import canonical_hash, normalize_utc, parse_utc
from backend.app.core.errors import AppError

DEFAULT_LIMIT = 100
MAX_LIMIT = 500


def validate_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_LIMIT
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise AppError('VALIDATION_ERROR', f'Tham số limit phải là số nguyên trong khoảng 1..{MAX_LIMIT}')
    return limit


def validate_time_range(from_ts: str | None, to_ts: str | None) -> tuple[str | None, str | None]:
    norm_from = _norm_opt_utc(from_ts, 'from')
    norm_to = _norm_opt_utc(to_ts, 'to')
    if norm_from is not None and norm_to is not None and parse_utc(norm_from) >= parse_utc(norm_to):
        raise AppError('VALIDATION_ERROR', 'Mốc thời gian from phải nhỏ hơn to')
    return norm_from, norm_to


def _norm_opt_utc(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    try:
        return normalize_utc(value)
    except ValueError as exc:
        raise AppError(
            'VALIDATION_ERROR',
            f'Mốc thời gian {field_name} không hợp lệ (cần định dạng UTC YYYY-MM-DDTHH:MM:SSZ)',
        ) from exc


def _filter_digest(filters: Mapping[str, object]) -> str:
    return canonical_hash({k: v for k, v in filters.items() if v is not None})[:16]


def encode_cursor(keys: list[str | int], filters: Mapping[str, object]) -> str:
    raw = json.dumps({'k': keys, 'f': _filter_digest(filters)}, separators=(',', ':')).encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def decode_cursor(cursor: str, expected_arity: int, filters: Mapping[str, object]) -> list[str | int]:
    if not cursor or len(cursor) > 1024:
        raise AppError('VALIDATION_ERROR', 'Con trỏ phân trang cursor không hợp lệ')
    try:
        padded = cursor + '=' * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode('ascii')).decode('utf-8'))
    except Exception as exc:
        raise AppError('VALIDATION_ERROR', 'Con trỏ phân trang cursor không hợp lệ') from exc
    if not isinstance(payload, dict) or payload.get('f') != _filter_digest(filters):
        raise AppError('VALIDATION_ERROR', 'Con trỏ cursor không khớp với bộ lọc truy vấn hiện tại')
    keys = payload.get('k')
    if not isinstance(keys, list) or len(keys) != expected_arity or not all(type(x) in (str, int) for x in keys):
        raise AppError('VALIDATION_ERROR', 'Khóa bên trong con trỏ phân trang cursor không hợp lệ')
    return keys

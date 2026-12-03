"""System rotating file logging (UTC) and quarantine JSONL logging."""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from backend.app.core.db import format_utc, now_utc_iso

VALID_LOG_LEVELS = frozenset({'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'})
SENSITIVE_KEYS = frozenset({'authorization', 'token', 'password', 'secret', 'chat_id'})
MAX_QUARANTINE_PAYLOAD_CHARS = 4096

_QUARANTINE_LOCK = threading.Lock()


class _UtcFormatter(logging.Formatter):
    """Formats log timestamps as 24-char ISO 8601 UTC to match SQLite timestamps."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        dt = datetime.fromtimestamp(record.created, tz=timezone.utc)
        return format_utc(dt)


def close_logging(logger: logging.Logger | None = None) -> None:
    target = logger if logger is not None else logging.getLogger('backend')
    for handler in list(target.handlers):
        target.removeHandler(handler)
        handler.close()


def setup_logging(
    log_path: str | Path = 'logs/backend.log',
    level: str = 'INFO',
    *,
    enable_console: bool = True,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 3,
    logger_name: str = 'backend',
) -> logging.Logger:
    normalized_level = level.upper()
    if normalized_level not in VALID_LOG_LEVELS:
        raise ValueError(f'Invalid log level: {level!r}')

    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(logger_name)
    close_logging(logger)
    logger.setLevel(getattr(logging, normalized_level))
    logger.propagate = False

    formatter = _UtcFormatter('%(asctime)s | %(levelname)-8s | %(name)s | %(message)s')

    file_handler = RotatingFileHandler(
        path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding='utf-8',
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    if enable_console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    clean = name.removeprefix('backend.')
    return logging.getLogger(f'backend.{clean}')


def redact_sensitive(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a shallow copy with sensitive credentials masked before logging."""
    redacted: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in SENSITIVE_KEYS:
            redacted[key] = '***'
        else:
            redacted[key] = value
    return redacted


def _safe_payload(payload: Any) -> Any:
    if isinstance(payload, bytes):
        payload = payload.decode('utf-8', errors='replace')
    if isinstance(payload, str):
        if len(payload) > MAX_QUARANTINE_PAYLOAD_CHARS:
            return payload[:MAX_QUARANTINE_PAYLOAD_CHARS] + '...[truncated]'
        return payload
    try:
        serialized = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return _safe_payload(repr(payload))
    if len(serialized) > MAX_QUARANTINE_PAYLOAD_CHARS:
        return serialized[:MAX_QUARANTINE_PAYLOAD_CHARS] + '...[truncated]'
    return payload


def log_quarantine(
    quarantine_path: str | Path,
    *,
    reason: str,
    detail: str,
    payload: Any,
    source: str = 'mqtt',
    topic: str | None = None,
) -> dict[str, Any]:
    """Append a rejected/conflicting packet record as one JSON line."""
    entry: dict[str, Any] = {
        'recorded_at': now_utc_iso(),
        'source': source,
        'reason': reason,
        'detail': detail,
        'topic': topic,
        'payload': _safe_payload(payload),
    }
    path = Path(quarantine_path)
    line = json.dumps(entry, ensure_ascii=False, allow_nan=False)
    with _QUARANTINE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(line + '\n')
    return entry

"""Telemetry and MQTT status ingestion with dedup, conflict, unsynced & LWT handling."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import ValidationError

from backend.app.core.config import Settings
from backend.app.core.db import (
    Database,
    canonical_hash,
    normalize_utc,
    now_utc_iso,
    parse_utc,
)
from backend.app.core.logging_utils import get_logger, log_quarantine
from backend.app.schemas import MqttStatusPayload, ReadingOut, TelemetryPayload

logger = get_logger('ingest')
MAX_FUTURE_SKEW_S = 60

TELEMETRY_SCALAR_COLS: tuple[str, ...] = (
    'node_id', 'boot_id', 'seq', 'home_id', 'room_id', 'schema_version', 'uptime_ms',
    'pm1', 'pm25', 'pm10',
    'particles_gt_03', 'particles_gt_05', 'particles_gt_10',
    'particles_gt_25', 'particles_gt_50', 'particles_gt_100',
    'voc_raw', 'nox_raw', 'co2', 'temperature', 'humidity',
)
_INSERT_COLS = (
    *TELEMETRY_SCALAR_COLS,
    'timestamp', 'scd40_sample_at', 'time_synced', 'sensor_flags_json', 'received_at', 'payload_hash',
)
_INSERT_READING_SQL = (
    f"INSERT INTO sensor_readings({', '.join(_INSERT_COLS)}) "
    f"VALUES({', '.join('?' for _ in _INSERT_COLS)})"
)


@dataclass(frozen=True)
class IngestResult:
    status: str  # 'inserted' | 'unsynced' | 'duplicate' | 'conflict' | 'rejected' | 'ignored_stale_boot'
    reason: str | None = None
    reading: ReadingOut | None = None


@dataclass(frozen=True)
class _IngestMeta:
    source: str = 'mqtt'
    topic: str | None = None
    topic_home_id: str | None = None
    topic_node_id: str | None = None


def register_home(db: Database, home_id: str, name: str | None = None, timezone: str = 'Asia/Ho_Chi_Minh') -> None:
    now = now_utc_iso()
    with db.transaction() as conn:
        conn.execute(
            'INSERT OR IGNORE INTO homes(home_id, name, timezone, created_at) VALUES(?, ?, ?, ?)',
            (home_id, name, timezone, now),
        )


def register_node(db: Database, node_id: str, home_id: str, room_id: str, *, is_reference: bool = True) -> None:
    now = now_utc_iso()
    with db.transaction() as conn:
        conn.execute(
            'INSERT OR IGNORE INTO nodes(node_id, home_id, room_id, is_reference, created_at) VALUES(?, ?, ?, ?, ?)',
            (node_id, home_id, room_id, 1 if is_reference else 0, now),
        )
        conn.execute(
            'INSERT OR IGNORE INTO node_status(node_id, home_id, room_id, status_state, updated_at) '
            "VALUES(?, ?, ?, 'offline', ?)",
            (node_id, home_id, room_id, now),
        )


def _reject(
    settings: Settings, reason: str, detail: str, payload: Any, meta: _IngestMeta, *, status: str = 'rejected'
) -> IngestResult:
    log_quarantine(
        settings.quarantine_log_path,
        reason=reason,
        detail=detail,
        payload=payload,
        source=meta.source,
        topic=meta.topic,
    )
    logger.warning('Ingest %s %s packet reason=%s detail=%s', status, meta.source, reason, detail)
    return IngestResult(status=status, reason=reason)


def _update_status_on_telemetry(
    conn: Any, payload: TelemetryPayload, flags_json: str, received_at: str
) -> None:
    row = conn.execute('SELECT * FROM node_status WHERE node_id = ?', (payload.node_id,)).fetchone()
    if row is None:
        conn.execute(
            'INSERT INTO node_status(node_id, home_id, room_id, boot_id, status_state, last_seen_at, '
            'max_seq, received_count, missing_packets, sensor_flags_json, known_boot_ids_json, updated_at) '
            "VALUES(?, ?, ?, ?, 'online_confirmed', ?, ?, 1, ?, ?, '[]', ?)",
            (
                payload.node_id, payload.home_id, payload.room_id, payload.boot_id,
                received_at, payload.seq, payload.seq, flags_json, received_at,
            ),
        )
        return

    known_boots: list[str] = json.loads(row['known_boot_ids_json'])
    current_boot: str | None = row['boot_id']
    if payload.boot_id in known_boots:
        return  # Telemetry from an old known boot never overwrites current boot status.

    if payload.boot_id == current_boot:
        prev_max = int(row['max_seq'])
        new_max = max(prev_max, payload.seq)
        new_count = int(row['received_count']) + 1
        missing = max(0, (new_max + 1) - new_count)
        prev_seen = row['last_seen_at']
        last_seen = received_at if prev_seen is None or received_at >= prev_seen else prev_seen
        next_flags = flags_json if payload.seq >= prev_max or row['sensor_flags_json'] is None else row['sensor_flags_json']
        conn.execute(
            "UPDATE node_status SET status_state = 'online_confirmed', last_seen_at = ?, "
            'max_seq = ?, received_count = ?, missing_packets = ?, sensor_flags_json = ?, updated_at = ? '
            'WHERE node_id = ?',
            (last_seen, new_max, new_count, missing, next_flags, received_at, payload.node_id),
        )
        return

    if current_boot is not None:
        known_boots.append(current_boot)
    conn.execute(
        "UPDATE node_status SET boot_id = ?, status_state = 'online_confirmed', last_seen_at = ?, "
        'max_seq = ?, received_count = 1, missing_packets = ?, sensor_flags_json = ?, '
        'known_boot_ids_json = ?, updated_at = ? WHERE node_id = ?',
        (
            payload.boot_id, received_at, payload.seq, payload.seq, flags_json,
            json.dumps(known_boots), received_at, payload.node_id,
        ),
    )


def _validate_and_check_topic(
    model_cls: type[TelemetryPayload | MqttStatusPayload],
    settings: Settings,
    raw_payload: Any,
    meta: _IngestMeta,
) -> tuple[Any | None, IngestResult | None]:
    try:
        payload = model_cls.model_validate(raw_payload)
    except ValidationError as exc:
        return None, _reject(settings, 'SCHEMA_ERROR', str(exc.errors()[0]['msg']), raw_payload, meta)
    if (meta.topic_home_id and meta.topic_home_id != payload.home_id) or (
        meta.topic_node_id and meta.topic_node_id != payload.node_id
    ):
        return None, _reject(settings, 'TOPIC_MISMATCH', 'Topic home_id/node_id does not match payload', raw_payload, meta)
    return payload, None


def ingest_telemetry(
    db: Database,
    settings: Settings,
    raw_payload: Any,
    *,
    topic_home_id: str | None = None,
    topic_node_id: str | None = None,
    received_at: str | None = None,
    source: str = 'mqtt',
    topic: str | None = None,
    on_reading: Callable[[ReadingOut], None] | None = None,
) -> IngestResult:
    meta = _IngestMeta(source=source, topic=topic, topic_home_id=topic_home_id, topic_node_id=topic_node_id)
    payload, err = _validate_and_check_topic(TelemetryPayload, settings, raw_payload, meta)
    if err is not None:
        return err

    recv_iso = normalize_utc(received_at) if received_at is not None else now_utc_iso()
    norm_ts = normalize_utc(payload.timestamp) if payload.timestamp is not None else None
    norm_scd = normalize_utc(payload.scd40_sample_at) if payload.scd40_sample_at is not None else None

    if (
        payload.time_synced
        and norm_ts is not None
        and parse_utc(norm_ts) > parse_utc(recv_iso) + timedelta(seconds=MAX_FUTURE_SKEW_S)
    ):
        return _reject(settings, 'CLOCK_SKEW_FUTURE', 'Telemetry timestamp is too far in the future', raw_payload, meta)

    normalized_dict = payload.model_dump()
    normalized_dict['timestamp'] = norm_ts
    normalized_dict['scd40_sample_at'] = norm_scd
    payload_hash = canonical_hash(normalized_dict)
    flags_json = json.dumps(normalized_dict['sensor_flags'], sort_keys=True, separators=(',', ':'))

    outcome = 'inserted'
    with db.transaction() as conn:
        node = conn.execute(
            'SELECT home_id, room_id FROM nodes WHERE node_id = ?', (payload.node_id,)
        ).fetchone()
        if node is None or node['home_id'] != payload.home_id or node['room_id'] != payload.room_id:
            outcome = 'unregistered'
        else:
            existing = conn.execute(
                'SELECT payload_hash FROM sensor_readings WHERE node_id = ? AND boot_id = ? AND seq = ?',
                (payload.node_id, payload.boot_id, payload.seq),
            ).fetchone()
            if existing is not None:
                outcome = 'duplicate' if existing['payload_hash'] == payload_hash else 'conflict'
            else:
                values = [normalized_dict[c] for c in TELEMETRY_SCALAR_COLS]
                values.extend([norm_ts, norm_scd, 1 if payload.time_synced else 0, flags_json, recv_iso, payload_hash])
                conn.execute(_INSERT_READING_SQL, values)
                _update_status_on_telemetry(conn, payload, flags_json, recv_iso)

    if outcome == 'unregistered':
        detail = f'Node {payload.node_id} not registered for {payload.home_id}/{payload.room_id}'
        return _reject(settings, 'UNREGISTERED_NODE', detail, raw_payload, meta)
    if outcome == 'duplicate':
        return IngestResult(status='duplicate')
    if outcome == 'conflict':
        detail = f'Conflicting payload for ({payload.node_id}, {payload.boot_id}, {payload.seq})'
        return _reject(settings, 'PAYLOAD_CONFLICT', detail, raw_payload, meta, status='conflict')

    if not payload.time_synced:
        return IngestResult(status='unsynced')

    reading = ReadingOut.model_validate({**normalized_dict, 'received_at': recv_iso})
    if on_reading is not None:
        on_reading(reading)
    return IngestResult(status='inserted', reading=reading)


def ingest_status(
    db: Database,
    settings: Settings,
    raw_payload: Any,
    *,
    topic_home_id: str | None = None,
    topic_node_id: str | None = None,
    retained: bool = False,
    received_at: str | None = None,
    source: str = 'mqtt',
    topic: str | None = None,
) -> IngestResult:
    meta = _IngestMeta(source=source, topic=topic, topic_home_id=topic_home_id, topic_node_id=topic_node_id)
    payload, err = _validate_and_check_topic(MqttStatusPayload, settings, raw_payload, meta)
    if err is not None:
        return err

    recv_iso = normalize_utc(received_at) if received_at is not None else now_utc_iso()
    unregistered = False
    stale_boot = False

    with db.transaction() as conn:
        node = conn.execute('SELECT home_id, room_id FROM nodes WHERE node_id = ?', (payload.node_id,)).fetchone()
        if node is None or node['home_id'] != payload.home_id:
            unregistered = True
        else:
            row = conn.execute('SELECT * FROM node_status WHERE node_id = ?', (payload.node_id,)).fetchone()
            known_boots: list[str] = json.loads(row['known_boot_ids_json']) if row is not None else []
            current_boot: str | None = row['boot_id'] if row is not None else None
            if payload.boot_id in known_boots:
                stale_boot = True
            else:
                is_new_boot = payload.boot_id != current_boot
                if is_new_boot and current_boot is not None:
                    known_boots.append(current_boot)

                if not payload.online:
                    next_state = 'offline'
                elif retained:
                    next_state = 'awaiting_confirm'
                elif not is_new_boot and row is not None and row['status_state'] == 'online_confirmed':
                    next_state = 'online_confirmed'
                else:
                    next_state = 'online_pending'

                last_status_at = recv_iso if payload.online and not retained else (row['last_status_at'] if row else None)
                if row is None:
                    conn.execute(
                        'INSERT INTO node_status(node_id, home_id, room_id, boot_id, status_state, '
                        'last_status_at, known_boot_ids_json, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?)',
                        (payload.node_id, node['home_id'], node['room_id'], payload.boot_id, next_state, last_status_at, '[]', recv_iso),
                    )
                elif is_new_boot:
                    conn.execute(
                        'UPDATE node_status SET boot_id = ?, status_state = ?, last_seen_at = NULL, '
                        'last_status_at = ?, max_seq = -1, received_count = 0, missing_packets = 0, '
                        'sensor_flags_json = NULL, known_boot_ids_json = ?, updated_at = ? WHERE node_id = ?',
                        (payload.boot_id, next_state, last_status_at, json.dumps(known_boots), recv_iso, payload.node_id),
                    )
                else:
                    conn.execute(
                        'UPDATE node_status SET status_state = ?, last_status_at = ?, updated_at = ? WHERE node_id = ?',
                        (next_state, last_status_at, recv_iso, payload.node_id),
                    )

    if unregistered:
        return _reject(settings, 'UNREGISTERED_NODE', f'Node {payload.node_id} not registered for home {payload.home_id}', raw_payload, meta)
    if stale_boot:
        return IngestResult(status='ignored_stale_boot')
    return IngestResult(status='inserted')

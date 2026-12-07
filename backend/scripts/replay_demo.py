"""Contract v1 MQTT replay & demo fallback tool (M3B / M5 / M6 — Chặng 11A).

Usage:
    python -m backend.scripts.replay_demo --scenario frying --speed 5
    python -m backend.scripts.replay_demo --input exports/m4/readings.jsonl --speed 2
    python -m backend.scripts.replay_demo --from-db indoor_v1.db --node N01 --export-jsonl demo_backup.jsonl --dry-run
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

from backend.app.core.config import load_settings
from backend.app.core.db import Database, format_utc, parse_utc
from backend.app.core.pagination import validate_time_range
from backend.app.schemas import MqttStatusPayload, TelemetryPayload
from backend.app.services.nodes_readings import reading_from_row

BUILTIN_SCENARIOS = ('frying', 'occupied_room', 'spike')
_DEFAULT_BASE_UTC = datetime(2026, 11, 26, 1, 0, 0, tzinfo=timezone.utc)
_MAX_ID_LEN = 64


@dataclass(frozen=True)
class ReplayEvent:
    """Single scheduled MQTT publish message in a replay sequence."""

    topic: str
    payload: dict[str, Any]
    retain: bool
    delay_before_s: float = 0.0


@dataclass(frozen=True)
class _ScenarioSpec:
    total_s: int
    spike_start: int
    spike_end: int
    base_pm: tuple[float, float]
    event_pm: tuple[float, float]
    base_voc: int | None
    event_voc: int | None
    base_scd: tuple[float, float, float] | None
    event_scd: tuple[float, float, float] | None


_SCENARIO_SPECS: dict[str, _ScenarioSpec] = {
    # 15s baseline -> 125s frying spike (30/60/120s + final) -> 15s recovery.
    'frying': _ScenarioSpec(
        155, 15, 140, (10.0, 15.0), (78.0, 95.0), 25000, 25380, (580.0, 25.4, 55.0), (650.0, 27.2, 56.0),
    ),
    # 15s baseline -> 55s moderate PM2.5 + CO2 rise (30s + final + occupancy question) -> 15s recovery.
    'occupied_room': _ScenarioSpec(
        85, 15, 70, (10.0, 14.0), (32.0, 38.0), 25000, 25040, (600.0, 25.5, 57.0), (820.0, 26.0, 58.0),
    ),
    # Fast 40s smoke scenario: SDS011 spike while SGP40 & SCD40 report unavailable (null).
    'spike': _ScenarioSpec(
        40, 12, 27, (8.0, 13.0), (75.0, 92.0), None, None, None, None,
    ),
}


def build_builtin_scenario(
    name: str,
    *,
    home_id: str = 'H01',
    room_id: str = 'R01',
    node_id: str = 'N01',
    boot_id: str = 'B001',
    base_utc: datetime = _DEFAULT_BASE_UTC,
) -> list[dict[str, Any]]:
    """Generate a deterministic 1 Hz Contract v1 telemetry scenario for demo & fallback."""
    spec = _SCENARIO_SPECS.get(name)
    if spec is None:
        raise ValueError(f'Kịch bản không hợp lệ: {name!r} (chọn trong {BUILTIN_SCENARIOS})')

    has_voc = spec.base_voc is not None and spec.event_voc is not None
    has_scd = spec.base_scd is not None and spec.event_scd is not None
    readings: list[dict[str, Any]] = []
    for seq in range(spec.total_s):
        ts = base_utc + timedelta(seconds=seq)
        scd_sec = (seq // 5) * 5
        in_event = spec.spike_start <= seq < spec.spike_end
        scd_in_event = spec.spike_start <= scd_sec < spec.spike_end
        pm25, pm10 = spec.event_pm if in_event else spec.base_pm
        voc_raw = (spec.event_voc if in_event else spec.base_voc) if has_voc else None
        scd = (spec.event_scd if scd_in_event else spec.base_scd) if has_scd else None
        pkt = {
            'schema_version': '1.0',
            'home_id': home_id,
            'room_id': room_id,
            'node_id': node_id,
            'boot_id': boot_id,
            'seq': seq,
            'uptime_ms': seq * 1000,
            'timestamp': format_utc(ts),
            'pm25': pm25,
            'pm10': pm10,
            'voc_raw': voc_raw,
            'co2': scd[0] if scd is not None else None,
            'temperature': scd[1] if scd is not None else None,
            'humidity': scd[2] if scd is not None else None,
            'scd40_sample_at': format_utc(base_utc + timedelta(seconds=scd_sec)) if has_scd else None,
            'time_synced': True,
            'sensor_flags': {
                'sds011': 'ok',
                'sgp40': 'ok' if has_voc else 'error',
                'scd40': 'ok' if has_scd else 'error',
            },
        }
        readings.append(TelemetryPayload.model_validate(pkt).model_dump(mode='json'))
    return readings


def _sanitize_telemetry_record(raw: Mapping[str, Any]) -> dict[str, Any] | None:
    """Drop non-telemetry status messages and API-only received_at; validate Contract v1."""
    if 'online' in raw and 'seq' not in raw:
        return None
    cleaned = copy.deepcopy(dict(raw))
    cleaned.pop('received_at', None)
    return TelemetryPayload.model_validate(cleaned).model_dump(mode='json')


def load_readings_from_file(path: Path | str) -> list[dict[str, Any]]:
    """Load Contract v1 telemetry from JSONL (export_dataset/ml.replay) or JSON array/fixture dict."""
    file_path = Path(path)
    text = file_path.read_text(encoding='utf-8').strip()
    if not text:
        return []

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        raw_items: list[Any] = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        if isinstance(parsed, list):
            raw_items = parsed
        elif isinstance(parsed, dict):
            raw_items = [parsed] if 'schema_version' in parsed else list(parsed.values())
        else:
            raise TypeError('Unsupported JSON structure for replay input')

    readings: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items, start=1):
        if not isinstance(item, Mapping):
            raise TypeError(f'Bản ghi #{idx} trong {file_path} không phải JSON object')
        sanitized = _sanitize_telemetry_record(item)
        if sanitized is not None:
            readings.append(sanitized)
    return readings


def load_readings_from_db(
    db_path: Path | str,
    *,
    home_id: str | None = None,
    node_id: str | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
) -> list[dict[str, Any]]:
    """Load chronological synced telemetry from a recorded SQLite database (anonymized)."""
    norm_from, norm_to = validate_time_range(from_ts, to_ts)
    clauses = ['time_synced = 1', 'timestamp IS NOT NULL']
    params: list[Any] = []
    for clause, value in (
        ('home_id = ?', home_id),
        ('node_id = ?', node_id),
        ('timestamp >= ?', norm_from),
        ('timestamp < ?', norm_to),
    ):
        if value is not None:
            clauses.append(clause)
            params.append(value)

    sql = (
        f"SELECT * FROM sensor_readings WHERE {' AND '.join(clauses)} "
        'ORDER BY timestamp ASC, node_id ASC, boot_id ASC, seq ASC'
    )
    db = Database(str(db_path))
    try:
        with db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
    finally:
        db.close()

    return [
        TelemetryPayload.model_validate(
            reading_from_row(row).model_dump(mode='json', exclude={'received_at'})
        ).model_dump(mode='json')
        for row in rows
    ]


def _make_status_event(home_id: str, node_id: str, boot_id: str, *, online: bool, delay_s: float) -> ReplayEvent:
    payload = MqttStatusPayload.model_validate({
        'schema_version': '1.0',
        'home_id': home_id,
        'node_id': node_id,
        'boot_id': boot_id,
        'online': online,
    }).model_dump(mode='json')
    return ReplayEvent(topic=f'iot/v1/{home_id}/{node_id}/status', payload=payload, retain=True, delay_before_s=delay_s)


def _prefix_boot_id(raw_boot: str, prefix: str | None) -> str:
    if not prefix:
        return raw_boot
    combined = f'{prefix}_{raw_boot}'
    return combined[:_MAX_ID_LEN]


def prepare_replay_stream(
    readings: Iterable[Mapping[str, Any]],
    *,
    speed: float = 1.0,
    max_gap_s: float = 5.0,
    shift_timestamps: bool = True,
    now_utc: datetime | None = None,
    boot_prefix: str | None = None,
    filter_node: str | None = None,
    remap_home: str | None = None,
    remap_room: str | None = None,
    remap_node: str | None = None,
    include_status: bool = True,
    send_lwt: bool = False,
) -> list[ReplayEvent]:
    """Build deterministic, Contract-validated MQTT ReplayEvents with safe live timestamps."""
    if not math.isfinite(speed) or speed < 0:
        raise ValueError(f'speed phải là số hữu hạn >= 0, nhận: {speed!r}')
    if not math.isfinite(max_gap_s) or max_gap_s < 0:
        raise ValueError(f'max_gap_s phải là số hữu hạn >= 0, nhận: {max_gap_s!r}')

    normalized: list[dict[str, Any]] = []
    for raw in readings:
        sanitized = _sanitize_telemetry_record(raw)
        if sanitized is None:
            continue
        if filter_node is not None and sanitized['node_id'] != filter_node:
            continue
        if remap_home is not None:
            sanitized['home_id'] = remap_home
        if remap_room is not None:
            sanitized['room_id'] = remap_room
        if remap_node is not None:
            sanitized['node_id'] = remap_node
        normalized.append(sanitized)

    if not normalized:
        return []

    current = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    resolved_prefix = boot_prefix
    if resolved_prefix is None and shift_timestamps:
        resolved_prefix = f"RPL_{current.strftime('%H%M%S')}"

    parsed_ts: list[datetime | None] = [
        parse_utc(item['timestamp']) if isinstance(item.get('timestamp'), str) else None
        for item in normalized
    ]
    first_ts = next((t for t in parsed_ts if t is not None), None)

    delays: list[float] = []
    sim_offsets: list[float] = []
    wall_offsets: list[float] = []
    prev_ts: datetime | None = None
    cum_wall = 0.0
    for ts in parsed_ts:
        if ts is None or first_ts is None:
            delay = 0.0
            sim_off = sim_offsets[-1] if sim_offsets else 0.0
        else:
            sim_off = (ts - first_ts).total_seconds()
            if prev_ts is None or speed == 0:
                delay = 0.0
            else:
                raw_gap = max(0.0, (ts - prev_ts).total_seconds())
                delay = min(raw_gap / speed, max_gap_s) if max_gap_s > 0 else raw_gap / speed
            prev_ts = ts
        cum_wall += delay
        delays.append(delay)
        sim_offsets.append(sim_off)
        wall_offsets.append(cum_wall)

    shift_delta = timedelta(0)
    if shift_timestamps and first_ts is not None:
        max_lead_s = max((sim - wall for sim, wall in zip(sim_offsets, wall_offsets, strict=True)), default=0.0)
        anchor_utc = current - timedelta(seconds=1) - timedelta(seconds=max(0.0, max_lead_s))
        shift_delta = anchor_utc - first_ts

    events: list[ReplayEvent] = []
    announced_boots: set[tuple[str, str, str]] = set()
    latest_boot_by_node: dict[tuple[str, str], str] = {}

    for item, delay in zip(normalized, delays, strict=True):
        pkt = copy.deepcopy(item)
        pkt['boot_id'] = _prefix_boot_id(pkt['boot_id'], resolved_prefix)
        if shift_timestamps and shift_delta != timedelta(0):
            for key in ('timestamp', 'scd40_sample_at'):
                val = pkt.get(key)
                if isinstance(val, str):
                    pkt[key] = format_utc(parse_utc(val) + shift_delta)
        pkt = TelemetryPayload.model_validate(pkt).model_dump(mode='json')

        home_id, node_id, boot_id = pkt['home_id'], pkt['node_id'], pkt['boot_id']
        latest_boot_by_node[(home_id, node_id)] = boot_id

        boot_key = (home_id, node_id, boot_id)
        if include_status and boot_key not in announced_boots:
            announced_boots.add(boot_key)
            events.append(_make_status_event(home_id, node_id, boot_id, online=True, delay_s=delay))
            delay = 0.0

        events.append(ReplayEvent(
            topic=f'iot/v1/{home_id}/{node_id}/telemetry',
            payload=pkt,
            retain=False,
            delay_before_s=delay,
        ))

    if send_lwt:
        for (home_id, node_id), boot_id in latest_boot_by_node.items():
            events.append(_make_status_event(home_id, node_id, boot_id, online=False, delay_s=0.0))

    return events


def export_anonymized_jsonl(events: Iterable[ReplayEvent], out_path: Path | str) -> int:
    """Write validated telemetry-only payloads (no received_at / no PII) to a backup JSONL file."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with target.open('w', encoding='utf-8', newline='\n') as fh:
        for ev in events:
            if not ev.topic.endswith('/telemetry'):
                continue
            validated = TelemetryPayload.model_validate(ev.payload).model_dump(mode='json')
            fh.write(json.dumps(validated, ensure_ascii=False, separators=(',', ':')) + '\n')
            count += 1
    return count


def _default_mqtt_client(client_id: str) -> mqtt.Client:
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)


def publish_replay(
    events: list[ReplayEvent],
    *,
    host: str,
    port: int,
    username: str = '',
    password: str = '',
    client_id: str = 'btl-iot-replay-demo',
    client_factory: Callable[[str], Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_progress: Callable[[int, int, ReplayEvent], None] | None = None,
) -> int:
    """Publish scheduled ReplayEvents to Mosquitto MQTT QoS 1; supports clean Ctrl+C stop."""
    if not events:
        return 0
    factory = client_factory or _default_mqtt_client
    client = factory(client_id)
    if username:
        client.username_pw_set(username, password or None)
    client.connect(host, port, keepalive=30)
    client.loop_start()
    published = 0
    try:
        for idx, ev in enumerate(events, start=1):
            if ev.delay_before_s > 0:
                sleep_fn(ev.delay_before_s)
            raw = json.dumps(ev.payload, separators=(',', ':'), ensure_ascii=False)
            info = client.publish(ev.topic, raw, qos=1, retain=ev.retain)
            info.wait_for_publish(timeout=5.0)
            published += 1
            if on_progress is not None:
                on_progress(idx, len(events), ev)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()
    return published


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Phát lại dữ liệu telemetry Contract v1 qua Mosquitto MQTT cho demo & dự phòng bảo vệ.',
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument('--scenario', choices=BUILTIN_SCENARIOS, help='Kịch bản mẫu tích hợp sẵn (mặc định: frying)')
    src.add_argument('--input', type=Path, help='File JSONL/JSON đầu vào (readings.jsonl hoặc output ml.replay)')
    src.add_argument('--from-db', type=Path, help='Đọc trực tiếp chuỗi synced readings từ SQLite DB đã thu')

    parser.add_argument('--speed', type=float, default=1.0, help='Tốc độ phát lại (1.0=thực tế, 5.0=tua nhanh 5x, 0=bắn ngay)')
    parser.add_argument('--max-gap-s', type=float, default=5.0, help='Giới hạn thời gian ngủ tối đa giữa 2 gói (giây)')
    parser.add_argument('--keep-timestamps', action='store_true', help='Giữ nguyên timestamp & boot_id gốc của dữ liệu')
    parser.add_argument('--boot-prefix', default=None, help='Tiền tố boot_id tùy chọn để tránh trùng (node_id, boot_id, seq)')

    parser.add_argument('--home', default=None, help='home_id cho --scenario (mặc định H01) hoặc lọc cho --from-db')
    parser.add_argument('--room', default=None, help='room_id cho --scenario (mặc định R01)')
    parser.add_argument('--node', default=None, help='node_id cho --scenario (mặc định N01) hoặc lọc cho --from-db')
    parser.add_argument('--filter-node', default=None, help='Chỉ phát lại gói thuộc node_id này khi đọc --input')
    parser.add_argument('--remap-home', default=None, help='Đổi home_id sang mã demo khi phát lại')
    parser.add_argument('--remap-room', default=None, help='Đổi room_id sang mã demo khi phát lại')
    parser.add_argument('--remap-node', default=None, help='Đổi node_id sang mã demo khi phát lại')
    parser.add_argument('--from', dest='from_ts', default=None, help='Mốc UTC bắt đầu (bao gồm) khi dùng --from-db')
    parser.add_argument('--to', dest='to_ts', default=None, help='Mốc UTC kết thúc (loại trừ) khi dùng --from-db')

    parser.add_argument('--no-status', action='store_true', help='Không tự gửi gói status online=true đầu phiên')
    parser.add_argument('--send-lwt', action='store_true', help='Gửi thêm status online=false (LWT) khi kết thúc')
    parser.add_argument('--export-jsonl', type=Path, default=None, help='Xuất bản ghi telemetry ẩn danh đã chuẩn hóa ra JSONL')
    parser.add_argument('--dry-run', action='store_true', help='Chỉ kiểm tra & in tóm tắt, không kết nối Mosquitto')
    parser.add_argument('--host', default=None, help='Địa chỉ Mosquitto broker (mặc định lấy từ MQTT_HOST)')
    parser.add_argument('--port', type=int, default=None, help='Cổng Mosquitto broker (mặc định lấy từ MQTT_PORT)')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    if args.input is not None:
        raw_readings = load_readings_from_file(args.input)
    elif args.from_db is not None:
        raw_readings = load_readings_from_db(
            args.from_db,
            home_id=args.home,
            node_id=args.node,
            from_ts=args.from_ts,
            to_ts=args.to_ts,
        )
    else:
        scenario = args.scenario or 'frying'
        raw_readings = build_builtin_scenario(
            scenario,
            home_id=args.home or 'H01',
            room_id=args.room or 'R01',
            node_id=args.node or 'N01',
        )

    events = prepare_replay_stream(
        raw_readings,
        speed=args.speed,
        max_gap_s=args.max_gap_s,
        shift_timestamps=not args.keep_timestamps,
        boot_prefix=args.boot_prefix,
        filter_node=args.filter_node,
        remap_home=args.remap_home,
        remap_room=args.remap_room,
        remap_node=args.remap_node,
        include_status=not args.no_status,
        send_lwt=args.send_lwt,
    )

    if args.export_jsonl is not None:
        written = export_anonymized_jsonl(events, args.export_jsonl)
        print(f'Đã xuất {written} bản ghi telemetry ẩn danh tới {args.export_jsonl}')

    tel_count = sum(1 for ev in events if ev.topic.endswith('/telemetry'))
    est_wall_s = sum(ev.delay_before_s for ev in events)
    print(f'Chuẩn bị phát lại: {tel_count} telemetry ({len(events)} gói MQTT), ước tính {est_wall_s:.1f}s (speed={args.speed}x)')

    if args.dry_run or not events:
        return 0

    settings = load_settings()

    def _log(idx: int, total: int, ev: ReplayEvent) -> None:
        if idx in (1, total) or not ev.topic.endswith('/telemetry') or idx % 15 == 0:
            ts = ev.payload.get('timestamp', '-')
            pm25 = ev.payload.get('pm25', '-')
            print(f'[{idx}/{total}] {ev.topic} ts={ts} pm25={pm25}')

    sent = publish_replay(
        events,
        host=args.host or settings.mqtt_host,
        port=args.port or settings.mqtt_port,
        username=settings.mqtt_username,
        password=settings.mqtt_password,
        on_progress=_log,
    )
    print(f'Hoàn tất phát lại: đã gửi {sent}/{len(events)} gói MQTT.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

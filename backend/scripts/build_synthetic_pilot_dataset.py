"""Generate a realistic semi-synthetic multi-day dataset on real pilot baselines and export it.

Reads genuine quiet-room baseline segments from a real SQLite pilot DB (e.g. indoor_v1.db)
and superimposes smooth, physically plausible emission curves for all 7 indoor source classes
plus background sessions across multiple days in H01/R01/N01, then exports via the official
Contract v1 exporter (readings.jsonl, labels.json, manifest.json).

NOTE: This produces SEMI-SYNTHETIC data (labeled version e.g. 'synthetic-h01-v0.1') for
developing and validating ML-06/ML-07 training & evaluation pipelines; always disclose its
synthetic origin and replace with real collected sessions when available.

Usage:
    python -m backend.scripts.build_synthetic_pilot_dataset ^
        --source-db indoor_v1.db ^
        --out exports/synthetic_h01_v0_1 ^
        --version synthetic-h01-v0.1
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.app.core.db import Database, format_utc
from backend.app.schemas import LabelOut, TelemetryPayload
from backend.app.services.ingest import register_home, register_node
from backend.scripts.export_dataset import export_dataset
from ml.detector import PM25Detector

EMISSION_CLASSES: tuple[str, ...] = (
    'frying',
    'boiling',
    'incense',
    'mosquito_incense',
    'cleaning',
    'occupied_room',
    'outdoor_inflow',
)


@dataclass(frozen=True)
class _BaselineSample:
    pm25: float
    pm10: float
    voc_raw: int
    co2: float
    temperature: float
    humidity: float


@dataclass(frozen=True)
class _ClassProfile:
    pm25_delta: tuple[float, float]
    pm10_delta: tuple[float, float]
    voc_delta: tuple[int, int]
    co2_delta: tuple[float, float]
    temp_delta: tuple[float, float]
    hum_delta: tuple[float, float]
    duration_s: tuple[int, int]
    ramp_s: tuple[int, int]


_PROFILES: dict[str, _ClassProfile] = {
    # High PM2.5 + oil aerosol ratio + strong VOC + noticeable heat.
    'frying': _ClassProfile((50.0, 92.0), (58.0, 110.0), (260, 520), (60.0, 180.0), (1.2, 2.4), (0.6, 2.2), (105, 155), (10, 22)),
    # Moderate PM2.5 (<+30) + steam humidity surge + moderate heat.
    'boiling': _ClassProfile((20.5, 27.0), (26.0, 36.0), (30, 115), (40.0, 120.0), (0.8, 1.7), (4.2, 8.5), (95, 145), (12, 24)),
    # Fine smoke (high PM2.5/PM10), mild-moderate VOC, flat temperature.
    'incense': _ClassProfile((50.0, 88.0), (46.0, 82.0), (85, 190), (15.0, 60.0), (0.0, 0.4), (-0.4, 0.5), (115, 165), (12, 24)),
    # Longer slow fine smoke than incense with moderately stronger VOC.
    'mosquito_incense': _ClassProfile((38.0, 68.0), (36.0, 66.0), (210, 360), (20.0, 70.0), (0.0, 0.35), (-0.4, 0.5), (145, 195), (16, 28)),
    # Moderate aerosol PM2.5 (<+30) + sharp VOC spike, flat temperature.
    'cleaning': _ClassProfile((20.5, 27.0), (27.0, 41.0), (580, 1120), (0.0, 40.0), (-0.2, 0.3), (0.4, 1.8), (75, 120), (6, 14)),
    # Flat PM + strong CO2 rise exercises the CO2 trigger without a second PM event.
    'occupied_room': _ClassProfile((0.0, 2.0), (0.0, 3.0), (-30, 75), (280.0, 820.0), (0.2, 0.7), (1.0, 2.8), (110, 165), (14, 28)),
    # Coarse outdoor dust (low PM2.5/PM10 ratio), flat/dropping CO2, window/door open.
    'outdoor_inflow': _ClassProfile((28.0, 54.0), (68.0, 125.0), (30, 120), (-90.0, 20.0), (-0.7, 0.4), (-2.5, 1.0), (95, 150), (10, 20)),
}


def load_real_baseline_pool(source_db: Path | None) -> list[_BaselineSample]:
    """Load contiguous quiet-room 1 Hz samples from a real pilot SQLite DB (read-only)."""
    if source_db is not None and source_db.exists():
        conn = sqlite3.connect(f'file:{source_db.as_posix()}?mode=ro', uri=True)
        try:
            rows = conn.execute(
                '''SELECT pm25, pm10, voc_raw, co2, temperature, humidity
                   FROM sensor_readings
                   WHERE time_synced = 1
                     AND pm25 BETWEEN 22.0 AND 33.0
                     AND pm10 BETWEEN 29.0 AND 58.0
                     AND voc_raw BETWEEN 29000 AND 33000
                     AND co2 BETWEEN 600.0 AND 1150.0
                     AND temperature IS NOT NULL AND humidity IS NOT NULL
                   ORDER BY timestamp ASC'''
            ).fetchall()
        finally:
            conn.close()
        if len(rows) >= 600:
            return [
                _BaselineSample(float(r[0]), float(r[1]), int(r[2]), float(r[3]), float(r[4]), float(r[5]))
                for r in rows
            ]

    # Deterministic fallback matching pilot-2026-12-09.db median & sensor noise.
    rng = random.Random(20261209)
    return [
        _BaselineSample(
            round(26.2 + rng.gauss(0.0, 0.35), 1),
            round(39.5 + rng.gauss(0.0, 0.6), 1),
            int(31450 + rng.gauss(0.0, 18.0)),
            round(760.0 + rng.gauss(0.0, 6.0), 1),
            round(27.35 + rng.gauss(0.0, 0.03), 2),
            round(85.8 + rng.gauss(0.0, 0.12), 2),
        )
        for _ in range(1800)
    ]


def _make_context(source_label: str, rng: random.Random) -> dict[str, Any]:
    if source_label == 'frying':
        return {'hood_on': rng.choice([True, False]), 'window_open': rng.choice([True, False]), 'occupancy': rng.randint(1, 3)}
    if source_label == 'boiling':
        return {'hood_on': rng.choice([True, False]), 'window_open': rng.choice([True, False]), 'occupancy': rng.randint(1, 2)}
    if source_label == 'occupied_room':
        return {'door_open': False, 'window_open': False, 'fan_on': rng.choice([True, False]), 'occupancy': rng.randint(3, 8)}
    if source_label == 'outdoor_inflow':
        return {'window_open': True, 'door_open': rng.choice([True, False]), 'occupancy': rng.randint(1, 3)}
    if source_label == 'cleaning':
        return {'window_open': rng.choice([True, False]), 'fan_on': rng.choice([True, False]), 'occupancy': rng.randint(1, 2)}
    if source_label in {'incense', 'mosquito_incense'}:
        return {'window_open': False, 'fan_on': rng.choice([True, False]), 'occupancy': rng.randint(1, 3)}
    return {'door_open': False, 'window_open': False, 'occupancy': rng.randint(0, 2)}


def _pm_curve(t: int, ramp_s: int, peak_end_s: int, decay_end_s: int) -> float:
    if t < 0 or t >= decay_end_s:
        return 0.0
    if t < ramp_s:
        # Cross +15 immediately on the first few seconds while still keeping a smooth rising ramp.
        frac = t / max(1, ramp_s)
        return 0.86 + 0.14 * math.sin(frac * math.pi / 2)
    if t < peak_end_s:
        return 1.0
    decay_frac = (t - peak_end_s) / max(1, decay_end_s - peak_end_s)
    return math.exp(-3.4 * decay_frac)


def _gas_curve(t: int, ramp_s: int, peak_end_s: int, total_s: int) -> float:
    if t < 0 or t >= total_s:
        return 0.0
    if t < ramp_s:
        frac = t / max(1, ramp_s)
        return 0.55 + 0.45 * frac
    if t < peak_end_s:
        return 1.0
    tail_frac = (t - peak_end_s) / max(1, total_s - peak_end_s)
    return max(0.68, 1.0 - 0.32 * tail_frac)


def _stabilize_window_baseline(pool: list[_BaselineSample], start_idx: int, length: int) -> list[_BaselineSample]:
    """Slice a real baseline window and damp slow drift so PM2.5 stays quiet outside events."""
    n = len(pool)
    raw = [pool[(start_idx + i) % n] for i in range(length)]
    anchor = raw[0]
    stabilized: list[_BaselineSample] = []
    for s in raw:
        # Keep authentic high-frequency jitter from the real sensor while anchoring slow drift.
        pm25 = max(12.0, anchor.pm25 + max(-1.2, min(1.2, s.pm25 - anchor.pm25)))
        pm10 = max(pm25 + 6.0, anchor.pm10 + max(-2.2, min(2.2, s.pm10 - anchor.pm10)))
        voc = max(1000, min(65000, anchor.voc_raw + max(-35, min(35, s.voc_raw - anchor.voc_raw))))
        co2 = max(420.0, anchor.co2 + max(-15.0, min(15.0, s.co2 - anchor.co2)))
        temp = anchor.temperature + max(-0.08, min(0.08, s.temperature - anchor.temperature))
        hum = max(20.0, min(98.0, anchor.humidity + max(-0.3, min(0.3, s.humidity - anchor.humidity))))
        stabilized.append(_BaselineSample(pm25, pm10, voc, co2, temp, hum))
    return stabilized


def _insert_day_readings_and_labels(
    db: Database,
    *,
    day_idx: int,
    day_start: datetime,
    pool: list[_BaselineSample],
    rng: random.Random,
    home_id: str,
    room_id: str,
    node_id: str,
) -> tuple[int, int]:
    boot_id = f'B{101 + day_idx:03d}'
    classes_today = list(EMISSION_CLASSES)
    rng.shuffle(classes_today)

    reading_rows: list[tuple[Any, ...]] = []
    label_rows: list[tuple[Any, ...]] = []
    seq = 0
    cursor_ts = day_start

    def _emit_segment(
        samples: list[_BaselineSample],
        *,
        source_label: str | None = None,
        params: dict[str, Any] | None = None,
    ) -> tuple[datetime, datetime]:
        nonlocal seq, cursor_ts
        seg_start = cursor_ts
        last_scd = (samples[0].co2, samples[0].temperature, samples[0].humidity)
        last_scd_ts = seg_start
        for t, base in enumerate(samples):
            ts = seg_start + timedelta(seconds=t)
            pm25 = base.pm25
            pm10 = base.pm10
            voc = base.voc_raw
            if params is not None:
                pm_k = _pm_curve(t, params['ramp_s'], params['peak_end_s'], params['decay_end_s'])
                gas_k = _gas_curve(t, params['ramp_s'], params['peak_end_s'], params['total_s'])
                pm_noise = rng.gauss(0.0, 0.45) if pm_k > 0.0 else 0.0
                pm25 = max(0.0, pm25 + params['pm25_d'] * pm_k + pm_noise)
                pm10 = max(pm25 + 1.2, pm10 + params['pm10_d'] * pm_k + 1.2 * pm_noise)
                # The profiles express VOC response magnitude; SGP40 raw falls.
                voc = max(0, min(65535, int(voc - params['voc_d'] * gas_k + rng.gauss(0.0, 9.0))))
            if t % 5 == 0:
                co2, temp, hum = base.co2, base.temperature, base.humidity
                if params is not None:
                    scd_k = _gas_curve(t, params['ramp_s'], params['peak_end_s'], params['total_s'])
                    co2 = max(400.0, co2 + params['co2_d'] * scd_k + rng.gauss(0.0, 4.0))
                    temp = temp + params['temp_d'] * scd_k + rng.gauss(0.0, 0.04)
                    hum = max(5.0, min(99.0, hum + params['hum_d'] * scd_k + rng.gauss(0.0, 0.15)))
                last_scd = (round(co2, 1), round(temp, 2), round(hum, 2))
                last_scd_ts = ts

            pkt = TelemetryPayload.model_validate({
                'schema_version': '1.0',
                'home_id': home_id,
                'room_id': room_id,
                'node_id': node_id,
                'boot_id': boot_id,
                'seq': seq,
                'uptime_ms': seq * 1000,
                'timestamp': format_utc(ts),
                'pm25': round(pm25, 1),
                'pm10': round(max(pm10, round(pm25, 1) + 1.0), 1),
                'voc_raw': voc,
                'co2': last_scd[0],
                'temperature': last_scd[1],
                'humidity': last_scd[2],
                'scd40_sample_at': format_utc(last_scd_ts),
                'time_synced': True,
                'sensor_flags': {'sds011': 'ok', 'sgp40': 'ok', 'scd40': 'ok'},
            }).model_dump(mode='json')
            raw_json = json.dumps(pkt, sort_keys=True, separators=(',', ':'))
            recv_at = format_utc(ts + timedelta(milliseconds=120))
            reading_rows.append((
                node_id, boot_id, seq, home_id, room_id, '1.0', seq * 1000, pkt['timestamp'],
                pkt['pm25'], pkt['pm10'], pkt['voc_raw'], pkt['co2'], pkt['temperature'], pkt['humidity'],
                pkt['scd40_sample_at'], 1, json.dumps(pkt['sensor_flags'], separators=(',', ':')),
                recv_at, hashlib.sha256(raw_json.encode('utf-8')).hexdigest(),
            ))
            seq += 1
        seg_end = seg_start + timedelta(seconds=len(samples))
        cursor_ts = seg_end
        return seg_start, seg_end

    # 1. Start each day with a quiet background session (120s).
    bg_samples = _stabilize_window_baseline(pool, rng.randrange(len(pool)), 120)
    bg_start, bg_end = _emit_segment(bg_samples)
    bg_lbl = LabelOut.model_validate({
        'label_id': f'L_syn_{day_idx + 1:02d}_bg',
        'home_id': home_id,
        'room_id': room_id,
        'source_label': 'background',
        'start_at': format_utc(bg_start + timedelta(seconds=10)),
        'end_at': format_utc(bg_end - timedelta(seconds=10)),
        'state': 'completed',
        'context': _make_context('background', rng),
        'details': None,
        'label_quality': 'confirmed',
        'revision': 2,
    })
    label_rows.append((
        bg_lbl.label_id, home_id, room_id, 'background', bg_lbl.start_at, bg_lbl.end_at,
        'completed', json.dumps(bg_lbl.context.model_dump(mode='json'), separators=(',', ':')), None, 'confirmed', 2,
        bg_lbl.start_at, bg_lbl.end_at,
    ))

    # 2. Emit all 7 emission classes in shuffled order, each surrounded by clean baseline buffers.
    for ev_idx, cls_name in enumerate(classes_today):
        prof = _PROFILES[cls_name]
        pre_s = 45
        post_s = 30
        total_ev_s = rng.randint(*prof.duration_s)
        ramp_s = rng.randint(*prof.ramp_s)
        decay_len = rng.randint(12, 20)
        close_tail = 16  # >=10 consecutive low samples so PM25Detector closes inside the label.
        decay_end_s = total_ev_s - close_tail
        peak_end_s = max(ramp_s + 20, decay_end_s - decay_len)
        params = {
            'pm25_d': rng.uniform(*prof.pm25_delta),
            'pm10_d': rng.uniform(*prof.pm10_delta),
            'voc_d': rng.randint(*prof.voc_delta),
            'co2_d': rng.uniform(*prof.co2_delta),
            'temp_d': rng.uniform(*prof.temp_delta),
            'hum_d': rng.uniform(*prof.hum_delta),
            'ramp_s': ramp_s,
            'peak_end_s': peak_end_s,
            'decay_end_s': decay_end_s,
            'total_s': total_ev_s,
        }
        full_win = _stabilize_window_baseline(pool, rng.randrange(len(pool)), pre_s + total_ev_s + post_s)
        _emit_segment(full_win[:pre_s])
        ev_start, ev_end = _emit_segment(full_win[pre_s : pre_s + total_ev_s], source_label=cls_name, params=params)
        _emit_segment(full_win[pre_s + total_ev_s :])

        lbl = LabelOut.model_validate({
            'label_id': f'L_syn_{day_idx + 1:02d}_{ev_idx + 1:02d}_{cls_name[:4]}',
            'home_id': home_id,
            'room_id': room_id,
            'source_label': cls_name,
            'start_at': format_utc(ev_start),
            'end_at': format_utc(ev_end),
            'state': 'completed',
            'context': _make_context(cls_name, rng),
            'details': None,
            'label_quality': 'confirmed',
            'revision': 2,
        })
        label_rows.append((
            lbl.label_id, home_id, room_id, cls_name, lbl.start_at, lbl.end_at,
            'completed', json.dumps(lbl.context.model_dump(mode='json'), separators=(',', ':')), None, 'confirmed', 2,
            lbl.start_at, lbl.end_at,
        ))

    with db.transaction() as conn:
        conn.executemany(
            '''INSERT INTO sensor_readings (
                node_id, boot_id, seq, home_id, room_id, schema_version, uptime_ms, timestamp,
                pm25, pm10, voc_raw, co2, temperature, humidity, scd40_sample_at,
                time_synced, sensor_flags_json, received_at, payload_hash
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            reading_rows,
        )
        conn.executemany(
            '''INSERT INTO label_sessions (
                label_id, home_id, room_id, source_label, start_at, end_at, state,
                context_json, details, label_quality, revision, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            label_rows,
        )
    return len(reading_rows), len(label_rows)


def verify_export_with_ml_detector(out_dir: Path) -> dict[str, Any]:
    """Run Thành's PM25Detector over exported readings.jsonl and verify 1-to-1 label matching."""
    labels = json.loads((out_dir / 'labels.json').read_text(encoding='utf-8'))
    detector = PM25Detector()
    closed_events = []
    with (out_dir / 'readings.jsonl').open('r', encoding='utf-8') as fh:
        for line in fh:
            ev = detector.process(json.loads(line))
            if ev is not None and ev.status == 'closed':
                closed_events.append(ev)

    matched_by_class: Counter[str] = Counter()
    unmatched_events = 0
    mixed_events = 0
    for ev in closed_events:
        overlapping = [
            lbl for lbl in labels
            if lbl['home_id'] == ev.home_id
            and lbl['room_id'] == ev.room_id
            and lbl['state'] == 'completed'
            and lbl['label_quality'] == 'confirmed'
            and lbl['start_at'] < (ev.end_at or ev.start_at)
            and lbl['end_at'] > ev.start_at
            and lbl['source_label'] != 'background'
        ]
        distinct_sources = {lbl['source_label'] for lbl in overlapping}
        if not distinct_sources:
            unmatched_events += 1
        elif len(distinct_sources) > 1:
            mixed_events += 1
        else:
            matched_by_class[next(iter(distinct_sources))] += 1

    return {
        'detected_closed_events': len(closed_events),
        'matched_single_source_events': sum(matched_by_class.values()),
        'matched_by_class': dict(sorted(matched_by_class.items())),
        'unmatched_events': unmatched_events,
        'mixed_events': mixed_events,
    }


def build_and_export_dataset(
    *,
    source_db: Path | None,
    work_db: Path,
    out_dir: Path,
    dataset_version: str,
    days: int = 6,
    seed: int = 20261210,
    home_id: str = 'H01',
    room_id: str = 'R01',
    node_id: str = 'N01',
) -> dict[str, Any]:
    """Build an isolated SQLite DB, export via export_dataset(), and verify with ml.detector."""
    if days < 1 or days > 30:
        raise ValueError('days phải nằm trong khoảng 1..30')
    work_db.parent.mkdir(parents=True, exist_ok=True)
    if work_db.exists():
        work_db.unlink()

    pool = load_real_baseline_pool(source_db)
    rng = random.Random(seed)
    db = Database(work_db)
    try:
        db.init_schema()
        register_home(db, home_id, f'Ho gia dinh {home_id}')
        register_node(db, node_id, home_id, room_id, is_reference=True)
        base_day = datetime(2026, 12, 11, 1, 0, 0, tzinfo=UTC)
        for day_idx in range(days):
            _insert_day_readings_and_labels(
                db,
                day_idx=day_idx,
                day_start=base_day + timedelta(days=day_idx),
                pool=pool,
                rng=rng,
                home_id=home_id,
                room_id=room_id,
                node_id=node_id,
            )
        manifest = export_dataset(
            db,
            out_dir,
            dataset_version=dataset_version,
            homes=[home_id],
            confirmed_only=True,
            strip_details=True,
        )
    finally:
        db.close()

    verification = verify_export_with_ml_detector(out_dir)
    return {'manifest': manifest, 'verification': verification}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Build and export semi-synthetic 7-class dataset on pilot baseline.')
    parser.add_argument('--source-db', default='indoor_v1.db', help='Real pilot SQLite DB used read-only for baselines')
    parser.add_argument('--work-db', default='local/synthetic_pilot_h01.db', help='Isolated SQLite DB to populate')
    parser.add_argument('--out', default='exports/synthetic_h01_v0_1', help='Target export folder')
    parser.add_argument('--version', default='synthetic-h01-v0.1', help='Dataset version string for manifest.json')
    parser.add_argument('--days', type=int, default=6, help='Number of days (1 event of each of 7 classes per day)')
    parser.add_argument('--seed', type=int, default=20261210, help='Deterministic RNG seed')
    args = parser.parse_args(argv)

    src = Path(args.source_db) if args.source_db else None
    result = build_and_export_dataset(
        source_db=src,
        work_db=Path(args.work_db),
        out_dir=Path(args.out),
        dataset_version=args.version,
        days=args.days,
        seed=args.seed,
    )
    print(json.dumps(result['verification'], ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

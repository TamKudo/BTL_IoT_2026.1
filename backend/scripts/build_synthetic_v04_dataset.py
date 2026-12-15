"""Build synthetic-h01-v0.4 from the supplied v0.3 simulator, not sensor data.

Profiles are fixed simulation assumptions, not tuned against RF predictions.
Usage: python -m backend.scripts.build_synthetic_v04_dataset --out <new directory>
"""
import argparse
import hashlib
import json
import math
import random
from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from backend.app.schemas import LabelOut, ReadingOut
from backend.scripts.build_synthetic_pilot_dataset import (
    KEYS,
    context_for,
    fmt,
    response,
)

DATASET_VERSION = 'synthetic-h01-v0.4'
SEED = 20261215
EXPORTED_AT = '2026-12-13T02:20:00.000Z'
DAYS = tuple(range(1, 13))
SLOTS = ((14, 0), (16, 0), (18, 30))
# PM2.5, VOC raw decrease, CO2, temperature, humidity. Strong/weak PM ranges
# overlap across sources; VOC-only cleaning and weak boiling may be missed.
PROFILES = {
    'occupied_room': ((0, 4), (0, 4), (120, 550), (400, 900), (0, 0.8), (0, 3), (1.3, 1.8)),
    'frying': ((45, 110), (12, 35), (400, 1200), (20, 180), (0.8, 3.2), (0, 4), (1.2, 1.7)),
    'boiling': ((26, 42), (0, 12), (20, 180), (0, 100), (0.6, 2.0), (4, 11), (1.3, 1.9)),
    'mosquito_incense': ((28, 85), (10, 30), (180, 550), (0, 80), (0, 0.5), (-0.5, 0.5), (1.2, 1.8)),
    'incense': ((30, 95), (12, 32), (80, 330), (0, 80), (0, 0.5), (-0.5, 0.5), (1.05, 1.5)),
    'cleaning': ((30, 45), (0, 12), (650, 1600), (0, 60), (-0.3, 0.3), (0, 3), (1.3, 1.9)),
    'outdoor_inflow': ((28, 75), (8, 25), (0, 180), (-120, 30), (-1.0, 0.4), (-3, 2), (1.5, 2.2)),
}


def make_session(rng, session, start, label_counts, strength_counts):
    base = {'pm25': rng.uniform(15, 45), 'voc_raw': rng.uniform(30000, 32300),
            'co2': rng.uniform(480, 1000), 'temperature': rng.uniform(24, 30),
            'humidity': rng.uniform(62, 78)}
    base_ratio = rng.uniform(1.3, 1.8)
    names = list(PROFILES)
    rng.shuffle(names)
    labels, events, cursor = [], [], 180
    schedule = [('background', 60, 120, False)]
    for name in names:
        cursor += 360
        duration = rng.randint(180, 300)  # Same distribution for every source.
        weak = (session + list(PROFILES).index(name)) % 4 == 0
        schedule.append((name, cursor, duration, weak))
        cursor += duration
    for number, (name, begin, duration, weak) in enumerate(schedule):
        context = context_for(name, rng)
        if name != 'background':
            profile = PROFILES[name]
            airing = (0.75 if context['window_open'] else 1.0) * (0.85 if context['fan_on'] else 1.0)
            ranges = [profile[1] if weak else profile[0], *profile[2:6]]
            amp = {key: rng.uniform(*bounds) * airing for key, bounds in zip(KEYS, ranges, strict=True)}
            if weak and name == 'occupied_room':
                amp['co2'] *= 0.4
            events.append({'start': begin, 'duration': duration, 'speed': rng.uniform(0.7, 1.4),
                           'amp': amp, 'pm_ratio': rng.uniform(*profile[6])})
            strength_counts[name]['weak' if weak else 'strong'] += 1
        label = {
            'label_id': f'L_syn4_{session:03d}_{number:02d}', 'home_id': 'H01', 'room_id': 'R01',
            'source_label': name, 'start_at': fmt(start + timedelta(seconds=begin)),
            'end_at': fmt(start + timedelta(seconds=begin + duration)), 'context': context,
            'details': None, 'label_quality': 'confirmed', 'state': 'completed', 'revision': 1,
        }
        LabelOut.model_validate(label)
        labels.append(label)
        label_counts[name] += 1
    total = cursor + 360
    bumps = [(rng.randrange(total), rng.uniform(2, 9)) for _ in range(rng.randint(3, 7))]
    drops = [(at, at + rng.randint(8, 30), rng.random() < 0.4)
             for at in (rng.randrange(400, total) for _ in range(rng.randint(0, 2)))]
    phase = {key: rng.uniform(0, 6.28) for key in KEYS}
    swing = {'pm25': 2, 'voc_raw': 40, 'co2': 25, 'temperature': 0.2, 'humidity': 0.8}
    scd, sgp_skip = None, 0
    for second in range(total):
        moment = start + timedelta(seconds=second, milliseconds=4 if rng.random() < 0.12 else 0)
        signals = {}
        for key in KEYS:
            change = sum(response(event, key, second) for event in events)
            signals[key] = base[key] + swing[key] * math.sin(second / 420 + phase[key])
            signals[key] += -change if key == 'voc_raw' else change
        drop = next((d for d in drops if d[0] <= second < d[1]), None)
        if second >= 9 and drop is None and (scd is None or second - scd[0] >= 5):
            t_raw = round((signals['temperature'] + rng.gauss(0, 0.04) + 45) * 65535 / 175)
            h_raw = round((signals['humidity'] + rng.gauss(0, 0.15)) * 65535 / 100)
            scd = (second, float(round(signals['co2'] + rng.gauss(0, 5))),
                   round(-45 + 175 * t_raw / 65535, 5), round(100 * h_raw / 65535, 5), fmt(moment))
        fresh = scd is not None and second - scd[0] <= 15 and drop is None
        if drop and drop[2]:
            sgp_skip = 3
        sgp_ok = sgp_skip == 0
        if sgp_skip and not (drop and drop[2]):
            sgp_skip -= 1
        bump = sum(height * math.exp(-((second - at) / 6) ** 2) for at, height in bumps)
        pm25 = max(0.0, signals['pm25'] + bump + rng.gauss(0, 0.8))
        pm10 = base['pm25'] * base_ratio + 1.5 * bump
        pm10 += sum(response(event, 'pm25', second) * event['pm_ratio'] for event in events)
        record = {
            'schema_version': '1.0', 'home_id': 'H01', 'room_id': 'R01', 'node_id': 'N01',
            'boot_id': f'B_syn4_{session:03d}', 'seq': second, 'uptime_ms': 6000 + second * 1000,
            'timestamp': fmt(moment), 'time_synced': True, 'pm25': round(pm25, 1),
            'pm10': round(max(pm25, pm10 + rng.gauss(0, 2)), 1),
            'voc_raw': max(0, round(signals['voc_raw'] + rng.gauss(0, 8))) if sgp_ok else None,
            'co2': scd[1] if fresh else None, 'temperature': scd[2] if fresh else None,
            'humidity': scd[3] if fresh else None, 'scd40_sample_at': scd[4] if fresh else None,
            'sensor_flags': {'sds011': 'ok', 'sgp40': 'ok' if sgp_ok else 'error',
                             'scd40': 'ok' if fresh else 'warming_up' if scd is None else 'stale'},
            'received_at': fmt(moment + timedelta(milliseconds=rng.randint(80, 350))),
        }
        ReadingOut.model_validate(record)
        yield record, labels if second == 0 else []


def generate_dataset(out_dir, *, days=DAYS, slots=SLOTS, seed=SEED):
    out = Path(out_dir)
    if any((out / name).exists() for name in ('readings.jsonl', 'labels.json', 'manifest.json')):
        raise FileExistsError('Dataset files already exist; choose a new output directory')
    if not days or not slots:
        raise ValueError('At least one day and session slot are required')
    rng = random.Random(seed)
    lines, labels, ok, counts = [], [], Counter(), Counter()
    strengths = {name: Counter() for name in PROFILES}
    first_at = last_at = None
    for session, (day, hour, minute) in enumerate(
            ((day, hour, minute) for day in days for hour, minute in slots), 1):
        start = datetime(2026, 12, day, hour, minute, tzinfo=timezone(timedelta(hours=7))).astimezone(UTC)
        start += timedelta(seconds=rng.randrange(600), milliseconds=rng.randrange(1000))
        for row, session_labels in make_session(rng, session, start, counts, strengths):
            labels.extend(session_labels)
            first_at = first_at or row['timestamp']
            last_at = row['timestamp']
            ok.update(name for name, flag in row['sensor_flags'].items() if flag == 'ok')
            lines.append(json.dumps(row, separators=(',', ':'), allow_nan=False) + '\n')
    readings_bytes = ''.join(lines).encode('utf-8')
    labels_bytes = (json.dumps(labels, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    count = len(lines)
    manifest = {
        'export_format_version': '1.0', 'schema_version': '1.0',
        'dataset_version': DATASET_VERSION, 'exported_at': EXPORTED_AT,
        'filters': {'homes': ['H01'], 'exclude_demo': True, 'from': None, 'to': None,
                    'confirmed_only': True, 'strip_details': True},
        'files': {
            'readings': {'path': 'readings.jsonl', 'count': count, 'sha256': hashlib.sha256(readings_bytes).hexdigest()},
            'labels': {'path': 'labels.json', 'count': len(labels), 'sha256': hashlib.sha256(labels_bytes).hexdigest()},
        },
        'nodes': [{'home_id': 'H01', 'room_id': 'R01', 'node_id': 'N01', 'is_reference': True}],
        'readings_quality': {
            'exported_synced_count': count, 'excluded_unsynced_count': 0,
            'time_range_utc': {'min_timestamp': first_at, 'max_timestamp': last_at},
            'sensor_ok_counts': dict(ok),
            'by_node': {'N01': {'exported_count': count, 'unsynced_count': 0, 'missing_packets_current_boot': 0}},
        },
        'labels_quality': {
            'exported_completed_count': len(labels), 'confirmed_count': len(labels), 'uncertain_count': 0,
            'excluded_active_count': 0, 'excluded_cancelled_count': 0, 'excluded_uncertain_count': 0,
            'by_source_label': dict(sorted(counts.items())), 'by_home': {'H01': len(labels)},
            'label_revisions': {label['label_id']: label['revision'] for label in labels},
        },
        'simulation': {
            'kind': 'synthetic', 'seed': seed, 'days': list(days), 'slots': list(slots),
            'source_script': 'backend/scripts/build_synthetic_v04_dataset.py',
            'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'profiles': PROFILES, 'source_strength_counts': strengths, 'duration_s': [180, 300],
            'assumptions': 'Profiles including particle ratios are unvalidated simulation assumptions; no RF/test tuning.',
        },
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / 'readings.jsonl').write_bytes(readings_bytes)
    (out / 'labels.json').write_bytes(labels_bytes)
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        manifest = generate_dataset(args.out)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(json.dumps({'dataset_version': DATASET_VERSION,
                      'readings': manifest['files']['readings']['count'],
                      'labels': manifest['files']['labels']['count'], 'output': str(args.out)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

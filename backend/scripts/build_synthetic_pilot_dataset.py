"""Generate the SIMULATED dataset synthetic-h01-v0.3 (not sensor measurements).

Usage: python -m backend.scripts.build_synthetic_pilot_dataset --out <new directory>

Harder than v0.2 on purpose: weak and strong events, overlapping classes,
duration independent of class, different rooms conditions, small unlabeled
disturbances and short sensor dropouts. All ranges are assumptions, not data.
"""
import argparse
import hashlib
import json
import math
import random
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from backend.app.schemas import LabelOut, ReadingOut

DATASET_VERSION = 'synthetic-h01-v0.3'
SEED = 20261213
EXPORTED_AT = '2026-12-08T02:20:00.000Z'
DAYS = range(2, 8)                                # 02/12 .. 07/12
SLOTS = [(14, 0), (16, 0), (18, 30)]              # local start times, UTC+7
# Peak change per class: PM2.5 up, VOC raw down, CO2, temperature, humidity.
CLASSES = {
    'occupied_room':    ((0, 4),   (150, 600),  (100, 800), (0, 0.8),    (0, 3)),
    'frying':           ((20, 90), (150, 600),  (20, 200),  (0.3, 2.5),  (0, 3)),
    'boiling':          ((0, 30),  (20, 150),   (0, 150),   (0.2, 2.0),  (1, 8)),
    'mosquito_incense': ((20, 80), (100, 400),  (0, 80),    (0, 0.5),    (-0.5, 0.5)),
    'incense':          ((25, 90), (80, 300),   (0, 80),    (0, 0.5),    (-0.5, 0.5)),
    'cleaning':         ((0, 30),  (250, 1000), (0, 60),    (-0.3, 0.3), (0, 3)),
    'outdoor_inflow':   ((12, 60), (0, 200),    (-80, 20),  (-1.0, 0.5), (-3, 2)),
}
KEYS = ('pm25', 'voc_raw', 'co2', 'temperature', 'humidity')
RESPONSE = {  # delay, rise time constant, fall time constant (seconds)
    'pm25': (4, 8, 15), 'voc_raw': (2, 8, 25), 'co2': (10, 45, 70),
    'temperature': (10, 60, 90), 'humidity': (10, 60, 80),
}


def fmt(moment):
    return moment.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def response(event, key, second):
    t, duration, amplitude = second - event['start'], event['duration'], event['amp'][key]
    delay, rise, fall = (v * event['speed'] for v in RESPONSE[key])
    if t <= delay or amplitude == 0:
        return 0.0
    peak = amplitude * (1 - math.exp(-(min(t, duration) - delay) / rise))
    return peak if t <= duration else peak * math.exp(-(t - duration) / fall)


def context_for(name, rng):
    return {
        'door_open': name == 'outdoor_inflow' or rng.random() < 0.3,
        'window_open': name == 'outdoor_inflow' or rng.random() < 0.4,
        'fan_on': rng.random() < 0.5,
        'occupancy': rng.randint(3, 6) if name == 'occupied_room' else rng.randint(0, 2),
    }


def amplitudes(name, context, rng):
    if name == 'background':
        return dict.fromkeys(KEYS, 0.0)
    # One shared strength (distance, amount) plus separate variation per signal.
    strength = rng.random()
    airing = (0.75 if context['window_open'] else 1.0) * (0.85 if context['fan_on'] else 1.0)
    result = {}
    for key, (low, high) in zip(KEYS, CLASSES[name]):
        position = 0.6 * strength + 0.4 * rng.random()
        result[key] = (low + (high - low) * position) * airing
    return result


def generate_dataset(out_dir):
    """Generate the supplied v0.3 simulation, validated before publication."""
    out = Path(out_dir)
    filenames = ('readings.jsonl', 'labels.json', 'manifest.json')
    if any((out / name).exists() for name in filenames):
        raise FileExistsError('Output already contains dataset files; choose a new directory')
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    labels, lines, ok = [], [], {'sds011': 0, 'sgp40': 0, 'scd40': 0}
    first_at = last_at = None
    session = 0
    for day in DAYS:
        for hour, minute in SLOTS:
            session += 1
            local = datetime(2026, 12, day, hour, minute,
                             tzinfo=timezone(timedelta(hours=7)))
            t0 = local.astimezone(UTC) + timedelta(
                seconds=rng.randrange(1200), milliseconds=rng.randrange(1000))
            base = {'pm25': rng.uniform(15, 55), 'voc_raw': rng.uniform(30000, 32300),
                    'co2': rng.uniform(480, 1000), 'temperature': rng.uniform(24, 30),
                    'humidity': rng.uniform(62, 86)}
            pm_ratio = rng.uniform(1.3, 1.8)

            names = list(CLASSES)
            rng.shuffle(names)
            events, cursor = [], 90
            for number, name in enumerate(['background', *names]):
                # Duration has the same distribution for every class.
                duration = 100 if name == 'background' else rng.randint(60, 300)
                if number:
                    cursor += rng.randint(320, 360)
                context = context_for(name, rng)
                events.append({'start': cursor, 'duration': duration,
                               'speed': rng.uniform(0.7, 1.5),
                               'amp': amplitudes(name, context, rng)})
                labels.append({
                    'home_id': 'H01', 'room_id': 'R01', 'source_label': name,
                    'start_at': fmt(t0 + timedelta(seconds=cursor)), 'context': context,
                    'details': None, 'label_quality': 'confirmed',
                    'label_id': f'L_syn3_{session:02d}_{number:02d}',
                    'end_at': fmt(t0 + timedelta(seconds=cursor + duration)),
                    'state': 'completed', 'revision': 2,
                })
                cursor += duration
            total = cursor + 320

            # Small unlabeled PM2.5 bumps, for example someone walking past.
            bumps = [(rng.randrange(total), rng.uniform(2, 9)) for _ in range(rng.randint(3, 7))]
            # Loose wire: SCD40 gives nothing for a while, sometimes SGP40 too.
            drops = [(start, start + rng.randint(8, 35), rng.random() < 0.4)
                     for start in (rng.randrange(400, total) for _ in range(rng.randint(0, 3)))]
            phase = {k: rng.uniform(0, 6.28) for k in KEYS}
            swing = {'pm25': 2.0, 'voc_raw': 40, 'co2': 25, 'temperature': 0.2, 'humidity': 0.8}
            scd, sgp_skip = None, 0
            for second in range(total):
                moment = t0 + timedelta(seconds=second,
                                        milliseconds=4 if rng.random() < 0.12 else 0)

                def value(key, base=base, swing=swing, second=second, phase=phase, events=events):
                    signal = base[key] + swing[key] * math.sin(second / 420 + phase[key])
                    change = sum(response(e, key, second) for e in events)
                    return signal - change if key == 'voc_raw' else signal + change

                drop = next((d for d in drops if d[0] <= second < d[1]), None)
                uptime = 6000 + second * 1000
                if uptime >= 15000 and drop is None and (scd is None or second - scd[0] >= 5):
                    t_raw = round((value('temperature') + rng.gauss(0, 0.04) + 45) * 65535 / 175)
                    h_raw = round((value('humidity') + rng.gauss(0, 0.15)) * 65535 / 100)
                    scd = (second, float(round(value('co2') + rng.gauss(0, 5))),
                           round(-45 + 175 * t_raw / 65535, 5),
                           round(100 * h_raw / 65535, 5), fmt(moment))
                fresh = scd is not None and second - scd[0] <= 15 and drop is None
                scd_flag = 'ok' if fresh else 'warming_up' if scd is None else 'stale'
                if drop and drop[2]:
                    sgp_skip = 3
                sgp_ok = sgp_skip == 0
                if sgp_skip and not (drop and drop[2]):
                    sgp_skip -= 1
                bump = sum(h * math.exp(-((second - at) / 6) ** 2) for at, h in bumps)
                pm25 = max(0.0, value('pm25') + bump + rng.gauss(0, 0.8))
                record = {
                    'schema_version': '1.0', 'home_id': 'H01', 'node_id': 'N01',
                    'boot_id': f'B{100 + session}', 'room_id': 'R01', 'seq': 6 + second,
                    'uptime_ms': uptime, 'timestamp': fmt(moment), 'pm25': round(pm25, 1),
                    'pm10': round(max(pm25, pm25 * pm_ratio + rng.gauss(0, 2)), 1),
                    'voc_raw': round(value('voc_raw') + rng.gauss(0, 8)) if sgp_ok else None,
                    'co2': scd[1] if fresh else None,
                    'temperature': scd[2] if fresh else None,
                    'humidity': scd[3] if fresh else None,
                    'scd40_sample_at': scd[4] if fresh else None, 'time_synced': True,
                    'sensor_flags': {'sds011': 'ok', 'sgp40': 'ok' if sgp_ok else 'error',
                                     'scd40': scd_flag},
                    'received_at': fmt(moment + timedelta(milliseconds=rng.randint(80, 350))),
                }
                ReadingOut.model_validate(record)
                for name_, flag in record['sensor_flags'].items():
                    ok[name_] += flag == 'ok'
                first_at = first_at or record['timestamp']
                last_at = record['timestamp']
                lines.append(json.dumps(record, separators=(',', ':')) + '\n')

    for label in labels:
        LabelOut.model_validate(label)
    readings_bytes = ''.join(lines).encode()
    labels_bytes = (json.dumps(labels, indent=2) + '\n').replace('\n', '\r\n').encode()
    (out / 'readings.jsonl').write_bytes(readings_bytes)
    (out / 'labels.json').write_bytes(labels_bytes)
    count = len(lines)
    by_label = {}
    for label in labels:
        by_label[label['source_label']] = by_label.get(label['source_label'], 0) + 1
    manifest = {
        'export_format_version': '1.0', 'schema_version': '1.0',
        'dataset_version': DATASET_VERSION, 'exported_at': EXPORTED_AT,
        'filters': {'homes': ['H01'], 'exclude_demo': True, 'from': None, 'to': None,
                    'confirmed_only': True, 'strip_details': True},
        'files': {
            'readings': {'path': 'readings.jsonl', 'count': count,
                         'sha256': hashlib.sha256(readings_bytes).hexdigest()},
            'labels': {'path': 'labels.json', 'count': len(labels),
                       'sha256': hashlib.sha256(labels_bytes).hexdigest()},
        },
        'nodes': [{'home_id': 'H01', 'room_id': 'R01', 'node_id': 'N01', 'is_reference': True}],
        'readings_quality': {
            'exported_synced_count': count, 'excluded_unsynced_count': 0,
            'time_range_utc': {'min_timestamp': first_at, 'max_timestamp': last_at},
            'sensor_ok_counts': ok,
            'by_node': {'N01': {'exported_count': count, 'unsynced_count': 0,
                                'missing_packets_current_boot': 0}},
        },
        'labels_quality': {
            'exported_completed_count': len(labels), 'confirmed_count': len(labels),
            'uncertain_count': 0, 'excluded_active_count': 0, 'excluded_cancelled_count': 0,
            'excluded_uncertain_count': 0, 'by_source_label': dict(sorted(by_label.items())),
            'by_home': {'H01': len(labels)},
            'label_revisions': {l['label_id']: l['revision'] for l in labels},
        },
    }
    (out / 'manifest.json').write_bytes(
        (json.dumps(manifest, indent=2) + '\n').replace('\n', '\r\n').encode())

    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', nargs='?', type=Path, help='New output directory')
    parser.add_argument('--out', type=Path, help='New output directory (alternative to positional)')
    args = parser.parse_args(argv)
    if (args.directory is None) == (args.out is None):
        parser.error('Specify one output directory, either positional or --out')
    output = args.out or args.directory
    try:
        manifest = generate_dataset(output)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(json.dumps({'dataset_version': manifest['dataset_version'],
                      'readings': manifest['files']['readings']['count'],
                      'labels': manifest['files']['labels']['count'], 'output': str(output)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

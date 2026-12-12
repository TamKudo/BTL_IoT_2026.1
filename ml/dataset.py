"""Prepare reproducible ML-06 event datasets from a Contract v1 export."""

import argparse
import json
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import timedelta
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.app.schemas import LabelOut, ReadingOut
from ml.detector import PM25Detector
from ml.features import extract_features
from ml.readings import (
    clean_readings,
    format_timestamp,
    parse_timestamp,
    usable_measurement,
)

ROOT = Path(__file__).resolve().parents[1]
LOCAL_TIME = ZoneInfo('Asia/Ho_Chi_Minh')
CONTEXT = timedelta(seconds=360)
PRIMARY_CLASSES = frozenset({
    'incense', 'frying', 'boiling', 'mosquito_incense', 'cleaning',
    'occupied_room', 'outdoor_inflow',
})


def load_export(directory):
    """Validate the input before using its records or trusting its metadata."""
    manifest = json.loads((directory / 'manifest.json').read_bytes())
    if manifest['export_format_version'] != '1.0' or manifest['schema_version'] != '1.0':
        raise ValueError('Only export format 1.0 and schema 1.0 are supported')
    result = {}
    for name, filename, model in (
        ('readings', 'readings.jsonl', ReadingOut), ('labels', 'labels.json', LabelOut),
    ):
        data = (directory / filename).read_bytes()
        info = manifest['files'][name]
        if info['path'] != filename or sha256(data).hexdigest() != info['sha256']:
            raise ValueError(f'{filename}: path or SHA-256 differs from manifest')
        rows = [json.loads(line) for line in data.splitlines()] if name == 'readings' else json.loads(data)
        if not isinstance(rows, list) or len(rows) != info['count']:
            raise ValueError(f'{filename}: count differs from manifest')
        for row in rows:
            model.model_validate(row)
        result[name] = rows
    labels = result['labels']
    revisions = {label['label_id']: label['revision'] for label in labels}
    if len(revisions) != len(labels) or revisions != manifest['labels_quality']['label_revisions']:
        raise ValueError('Duplicate label IDs or label revisions differ from manifest')
    return manifest, result['readings'], labels


def _available_at(row):
    return max(parse_timestamp(row['timestamp']), parse_timestamp(row['received_at']))


def _ground_truth(label):
    return label['state'] == 'completed' and label['label_quality'] == 'confirmed'


def _overlaps(start, end, label):
    return (parse_timestamp(label['start_at']) < end
            and (label['end_at'] is None or start < parse_timestamp(label['end_at'])))


def replay_events(readings):
    """Replay accepted packets in arrival order, matching realtime late-packet rejection."""
    cleaned = clean_readings(readings)
    if cleaned.conflicts:
        raise ValueError('Conflicting duplicate readings require review before dataset preparation')
    streams = defaultdict(list)
    for rows in cleaned.by_node.values():
        for row in rows:
            streams[row['home_id'], row['room_id'], row['node_id']].append(row)
    accepted = {}
    events = {}
    late_count = 0
    for stream, rows in sorted(streams.items()):
        detector = PM25Detector()
        last = None
        accepted[stream] = []
        for row in sorted(rows, key=lambda item: (_available_at(item), parse_timestamp(item['timestamp']))):
            measured_at = parse_timestamp(row['timestamp'])
            if last is not None and measured_at <= last:
                late_count += 1
                continue
            last = measured_at
            accepted[stream].append(row)
            event = detector.process(row)
            if event is None:
                continue
            identity = json.dumps([*stream, event.start_at], separators=(',', ':'))
            event_key = 'E_ml06_' + sha256(identity.encode()).hexdigest()[:16]
            if event_key not in events:
                events[event_key] = {'detected_available_at': format_timestamp(_available_at(row))}
            events[event_key].update(asdict(event), event_key=event_key, event=event)
    return list(events.values()), accepted, {**cleaned.summary, 'late_readings': late_count}


def annotate_events(events, streams, labels):
    """Keep ambiguous, unconfirmed and unfinished cases in the audit, outside training."""
    for row in events:
        event = row['event']
        stream = (event.home_id, event.room_id, event.node_id)
        end = parse_timestamp(event.end_at or streams[stream][-1]['timestamp'])
        matches = [label for label in labels
                   if (label['home_id'], label['room_id']) == stream[:2]
                   and label['state'] != 'cancelled'
                   and _overlaps(parse_timestamp(event.start_at), end, label)]
        confirmed = [label for label in matches if _ground_truth(label)]
        reason = None
        if event.end_at is None:
            reason = 'ongoing_event'
        elif any(not _ground_truth(label) for label in matches):
            reason = 'unconfirmed_labels'
        elif len(confirmed) != 1:
            reason = 'ambiguous_labels' if confirmed else 'no_label'
        elif confirmed[0]['source_label'] not in PRIMARY_CLASSES:
            reason = 'non_primary_class'
        row.update(label_ids=[label['label_id'] for label in confirmed],
                   review_label_ids=[label['label_id'] for label in matches if not _ground_truth(label)],
                   source_label=confirmed[0]['source_label'] if len(confirmed) == 1 else None,
                   exclusion_reason=reason, eligible=reason is None, split=None)


def split_events(events, labels, test_groups):
    """Hold out homes, or the latest local days for a single-home dataset."""
    truth = [label for label in labels if _ground_truth(label)]
    multi_home = len({label['home_id'] for label in truth}) > 1

    def group(label):
        if multi_home:
            return label['home_id']
        return parse_timestamp(label['start_at']).astimezone(LOCAL_TIME).date().isoformat()

    groups = sorted({group(label) for label in truth})
    if len(groups) <= test_groups:
        raise ValueError('Need more homes/days than --test-groups to reserve both train and test')
    test = set(groups[-test_groups:])
    label_splits = {label['label_id']: 'test' if group(label) in test else 'train' for label in truth}
    for event in events:
        if event['eligible']:
            event['split'] = label_splits[event['label_ids'][0]]
    test_events = [event for event in events if event['split'] == 'test']
    for event in events:
        if event['split'] != 'train':
            continue
        for held_out in test_events:
            same_stream = all(event[key] == held_out[key] for key in ('home_id', 'room_id', 'node_id'))
            context_start = max(parse_timestamp(event['start_at']), parse_timestamp(held_out['start_at'])) - CONTEXT
            context_end = min(parse_timestamp(event['end_at']), parse_timestamp(held_out['end_at']))
            if same_stream and context_start <= context_end:
                event.update(split=None, eligible=False, exclusion_reason='shared_context_with_test')
                break
    return {
        'method': 'home' if multi_home else 'local_day',
        'timezone': 'Asia/Ho_Chi_Minh',
        'train_groups': [value for value in groups if value not in test],
        'test_groups': sorted(test),
        'train_event_ids': [event['event_key'] for event in events if event['split'] == 'train'],
        'test_event_ids': [event['event_key'] for event in events if event['split'] == 'test'],
        'train_label_ids': sorted(key for key, value in label_splits.items() if value == 'train'),
        'test_label_ids': sorted(key for key, value in label_splits.items() if value == 'test'),
    }


def build_samples(events, streams, labels):
    """Anchor early windows to ground truth and preserve missing predictions explicitly."""
    by_id = {label['label_id']: label for label in labels}
    times = {key: [parse_timestamp(row['timestamp']) for row in rows] for key, rows in streams.items()}
    samples = []
    for row in events:
        if row['split'] is None:
            continue
        event = row['event']
        stream = (event.home_id, event.room_id, event.node_id)
        label_start = parse_timestamp(by_id[row['label_ids'][0]]['start_at'])
        end = parse_timestamp(event.end_at)
        left = bisect_left(times[stream], parse_timestamp(event.start_at) - CONTEXT)
        for window in (30, 60, 120, None):
            cutoff = end if window is None else label_start + timedelta(seconds=window)
            status = 'available'
            if window is not None and cutoff < parse_timestamp(row['detected_available_at']):
                status = 'not_detected'
            elif window is not None and cutoff >= end:
                status = 'event_closed'
            snapshot = None
            if status == 'available':
                right = bisect_right(times[stream], cutoff)
                snapshot = extract_features(event, streams[stream][left:right], as_of=format_timestamp(cutoff))
            samples.append({
                'event_key': row['event_key'], 'label_ids': row['label_ids'],
                'home_id': event.home_id, 'room_id': event.room_id, 'node_id': event.node_id,
                'source_label': row['source_label'], 'split': row['split'],
                'window_s': window, 'as_of': format_timestamp(cutoff),
                'status': status, 'feature_version': 'features_v1', 'features': snapshot,
            })
    return samples


def prepare_dataset(directory, *, kind, test_groups=2):
    if kind not in ('real', 'synthetic') or type(test_groups) is not int or test_groups < 1:
        raise ValueError('kind must be real/synthetic and test_groups must be a positive integer')
    directory = Path(directory)
    manifest, readings, labels = load_export(directory)
    if kind == 'real' and 'synthetic' in manifest['dataset_version'].lower():
        raise ValueError('A synthetic dataset version cannot be marked as real')
    if not readings:
        raise ValueError('No readings in this export')
    events, streams, summary = replay_events(readings)
    annotate_events(events, streams, labels)
    split = split_events(events, labels, test_groups)
    samples = build_samples(events, streams, labels)
    counts = {part: defaultdict(Counter) for part in ('train', 'test')}
    for event in events:
        if event['split'] is not None:
            counts[event['split']][event['home_id']][event['source_label']] += 1
    matched_ids = {label_id for event in events for label_id in event['label_ids']}
    room_times = defaultdict(list)
    for stream, rows in streams.items():
        room_times[stream[:2]].extend(parse_timestamp(row['timestamp']) for row in rows)
    for values in room_times.values():
        values.sort()
    labels_without_readings = []
    for label in labels:
        if label['state'] == 'completed':
            values = room_times[label['home_id'], label['room_id']]
            left = bisect_left(values, parse_timestamp(label['start_at']))
            right = bisect_left(values, parse_timestamp(label['end_at']))
            if left == right:
                labels_without_readings.append(label['label_id'])
    overlaps = []
    for first, second in combinations(labels, 2):
        if (first['state'] != 'cancelled' and second['state'] != 'cancelled'
                and (first['home_id'], first['room_id']) == (second['home_id'], second['room_id'])):
            end = parse_timestamp(first['end_at'] or readings[-1]['timestamp'])
            if _overlaps(parse_timestamp(first['start_at']), end, second):
                overlaps.append([first['label_id'], second['label_id']])
    code_files = ['ml/dataset.py', 'ml/detector.py', 'ml/features.py', 'ml/readings.py',
                  'backend/app/schemas/telemetry.py', 'backend/app/schemas/labels.py',
                  'backend/app/schemas/common.py', 'contracts/v1.schema.json']
    fingerprints = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in code_files}
    warnings = []
    if kind == 'synthetic':
        warnings.append('Synthetic data supports pipeline development and synthetic evaluation.')
    if split['method'] == 'local_day':
        warnings.append('One home: this split measures within-home differences across days.')
    for part in ('train', 'test'):
        present = {event['source_label'] for event in events if event['split'] == part}
        missing = sorted(PRIMARY_CLASSES - present)
        if missing:
            warnings.append(f'{part} has no eligible events for: {", ".join(missing)}')
    report = {
        'preparation_version': 'ml06-v1', 'dataset_version': manifest['dataset_version'],
        'dataset_kind': kind, 'feature_version': 'features_v1',
        'source_files': {**manifest['files'], 'manifest_sha256': sha256((directory / 'manifest.json').read_bytes()).hexdigest()},
        'code_sha256': fingerprints, 'early_window_clock': 'label_start',
        'split': split, 'counts_by_split_home_class': counts,
        'ready_for_training': bool(split['train_event_ids'] and split['test_event_ids']),
        'warnings': warnings,
        'quality': {
            'readings': summary,
            'sensor_flags': {name: Counter(row['sensor_flags'][name] for row in readings)
                             for name in ('sds011', 'sgp40', 'scd40')},
            'null_measurements': {name: sum(row[name] is None for row in readings)
                                  for name in ('pm25', 'pm10', 'voc_raw', 'co2', 'temperature', 'humidity')},
            'unusable_measurements': {name: sum(usable_measurement(row, name) is None for row in readings)
                                      for name in ('pm25', 'voc_raw', 'co2')},
            'excluded_labels': [{'label_id': label['label_id'], 'state': label['state'],
                                 'label_quality': label['label_quality']} for label in labels if not _ground_truth(label)],
            'overlapping_label_pairs': overlaps,
            'labels_without_readings': labels_without_readings,
            'unmatched_label_ids': [label['label_id'] for label in labels
                                    if _ground_truth(label) and label['label_id'] not in matched_ids],
            'background_label_ids': [label['label_id'] for label in labels if label['source_label'] == 'background'],
            'event_exclusions': Counter(row['exclusion_reason'] for row in events if not row['eligible']),
            'sample_status': Counter(row['status'] for row in samples),
            'missing_features': Counter(name for row in samples if row['features'] is not None
                                        for name, value in row['features']['values'].items() if value is None),
            'low_pm_coverage_samples': [
                {'event_key': row['event_key'], 'window_s': row['window_s']}
                for row in samples if row['features'] is not None
                and (row['features']['values']['valid_sample_ratio'] is None
                     or row['features']['values']['valid_sample_ratio'] < 0.8)
            ],
        },
        'events': [{key: value for key, value in row.items() if key != 'event'} for row in events],
    }
    return report, samples


def write_dataset(directory, report, samples):
    """Allow identical reruns and refuse to replace a different prepared dataset."""
    directory = Path(directory)
    sample_text = ''.join(json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n'
                          for row in samples)
    saved_report = {**report, 'samples_file': {
        'path': 'samples.jsonl', 'count': len(samples),
        'sha256': sha256(sample_text.encode('utf-8')).hexdigest(),
    }}
    files = {
        'samples.jsonl': sample_text,
        'dataset.json': json.dumps(saved_report, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + '\n',
    }
    for name, content in files.items():
        path = directory / name
        if path.exists() and path.read_bytes() != content.encode('utf-8'):
            raise FileExistsError(f'{path} differs; choose a new output directory')
    directory.mkdir(parents=True, exist_ok=True)
    # Publish complete files with exclusive hard links, samples before metadata.
    # An interrupted or concurrent run can retry without publishing partial JSON.
    for name, content in files.items():
        # Inherit the output directory's permissions. Windows temporary
        # directories have a private ACL that hard links would carry into VS Code.
        staged = directory / f'.{name}.{uuid4().hex}.tmp'
        try:
            with staged.open('xb') as handle:
                handle.write(content.encode('utf-8'))
            try:
                (directory / name).hardlink_to(staged)
            except FileExistsError:
                if (directory / name).read_bytes() != content.encode('utf-8'):
                    raise
        finally:
            staged.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Directory containing the three export files')
    parser.add_argument('--out', type=Path, required=True, help='Prepared dataset directory, separate from input')
    parser.add_argument('--kind', choices=('real', 'synthetic'), required=True)
    parser.add_argument('--test-groups', type=int, default=2, help='Number of held-out homes or latest local days')
    args = parser.parse_args(argv)
    if args.input.resolve() == args.out.resolve():
        parser.error('--out must differ from --input')
    try:
        report, samples = prepare_dataset(args.input, kind=args.kind, test_groups=args.test_groups)
        write_dataset(args.out, report, samples)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(json.dumps({
        'dataset_version': report['dataset_version'], 'dataset_kind': report['dataset_kind'],
        'train_events': len(report['split']['train_event_ids']),
        'test_events': len(report['split']['test_event_ids']), 'samples': len(samples),
        'ready_for_training': report['ready_for_training'], 'output': str(args.out),
    }, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

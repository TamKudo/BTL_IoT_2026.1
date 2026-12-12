"""ML-08: label-clock early classification and detector audit on a locked export."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.pipeline import Pipeline

from ml.baseline import MODEL_VERSION as RULE_VERSION
from ml.baseline import classify_source
from ml.dataset import LOCAL_TIME, ROOT, load_export
from ml.detector import DetectedEvent
from ml.readings import format_timestamp, parse_timestamp
from ml.train import (
    CLASSES,
    FEATURE_NAMES,
    RF_PARAMS,
    feature_matrix,
    load_dataset,
    write_run,
)

WINDOWS = (30, 60, 120)
MODEL_VERSION = 'rf-early-v1'
NO_PREDICTION = 'no_prediction'  # Evaluation-only sentinel, never an API source_label.
SENSOR_GROUPS = {
    'pm': {'pm25_peak', 'pm25_delta', 'pm25_slope', 'pm10_peak',
           'pm25_pm10_ratio', 'valid_sample_ratio'},
    'voc': {'voc_raw_delta'},
    'scd40': {'co2_delta', 'temperature_delta', 'humidity_delta'},
}


def load_inputs(prepared, exported):
    metadata, events, _, digest = load_dataset(prepared)
    manifest, readings, labels = load_export(Path(exported))
    if (metadata['early_window_clock'] != 'label_start'
            or manifest['dataset_version'] != metadata['dataset_version']
            or manifest['files'] != {key: metadata['source_files'][key] for key in manifest['files']}
            or sha256((Path(exported) / 'manifest.json').read_bytes()).hexdigest()
            != metadata['source_files']['manifest_sha256']):
        raise ValueError('Export/clock differs from locked ML-06 dataset')
    labels = {label['label_id']: label for label in labels}
    samples = {}
    for line in (Path(prepared) / 'samples.jsonl').read_bytes().splitlines():
        row = json.loads(line)
        window = row['window_s']
        if window is None:
            continue
        event = events[row['event_key']]
        label = labels[event['label_ids'][0]]
        cutoff = parse_timestamp(label['start_at']) + timedelta(seconds=window)
        if parse_timestamp(row['as_of']) != cutoff:
            raise ValueError('Early snapshot must use label_start + window_s')
        available = cutoff >= parse_timestamp(event['detected_available_at'])
        before_end = cutoff < parse_timestamp(event['end_at'])
        status = 'not_detected' if not available else 'available' if before_end else 'event_closed'
        if row['status'] != status:
            raise ValueError('Early sample status differs from detection availability/closure')
        samples[row['event_key'], window] = row
    expected = {(key, window) for key, event in events.items()
                if event['split'] in ('train', 'test') for window in WINDOWS}
    if set(samples) != expected:
        raise ValueError('Every eligible event requires all three early windows')
    ends = {}
    for row in readings:
        key = row['home_id'], row['room_id'], row['node_id']
        ends[key] = max(ends.get(key, row['timestamp']), row['timestamp'])
    return metadata, events, labels, samples, ends, digest


def overlap(event, label, ends):
    if (event['home_id'], event['room_id']) != (label['home_id'], label['room_id']):
        return False
    end = event['end_at'] or ends[event['home_id'], event['room_id'], event['node_id']]
    return (parse_timestamp(event['start_at']) < parse_timestamp(label['end_at'])
            and parse_timestamp(label['start_at']) < parse_timestamp(end))


def distribution(values):
    if not values:
        return {'count': 0, 'min': None, 'median': None, 'mean': None, 'p95': None, 'max': None}
    return {'count': len(values), 'min': min(values), 'median': float(np.median(values)),
            'mean': float(np.mean(values)), 'p95': float(np.percentile(values, 95)), 'max': max(values)}


def detector_audit(events, labels, test_ids, ends, in_test):
    truth = [labels[key] for key in test_ids if labels[key]['source_label'] in CLASSES]
    rows, used = [], set()
    for label in sorted(truth, key=lambda row: (parse_timestamp(row['start_at']), row['label_id'])):
        matches = [event for event in events.values() if overlap(event, label, ends)]
        start = parse_timestamp(label['start_at'])
        candidates = [event for event in matches if event['event_key'] not in used]
        first = min(candidates, key=lambda event: (
            abs((parse_timestamp(event['detected_at']) - start).total_seconds()), event['event_key']), default=None)
        if first:
            used.add(first['event_key'])
        rows.append({'label_id': label['label_id'], 'source_label': label['source_label'],
                     'home_id': label['home_id'], 'detected': first is not None,
                     'matched_event_key': first['event_key'] if first else None,
                     'event_keys': sorted(event['event_key'] for event in matches),
                     'delay_s': (parse_timestamp(first['detected_at']) - start).total_seconds() if first else None,
                     'available_delay_s': (parse_timestamp(first['detected_available_at']) - start).total_seconds()
                     if first else None})
    false_alarms, unscored = [], []
    for event in events.values():
        if not in_test(event):
            continue
        matches = [label for label in labels.values() if label['state'] != 'cancelled'
                   and label['end_at'] is not None and overlap(event, label, ends)]
        if any(label['label_id'] in test_ids and label['source_label'] in CLASSES for label in matches):
            continue
        if matches and all(label['state'] == 'completed' and label['label_quality'] == 'confirmed'
                           and label['source_label'] == 'background' for label in matches):
            false_alarms.append(event['event_key'])
        else:
            unscored.append(event['event_key'])

    def summarize(selected):
        detected = [row for row in selected if row['detected']]
        return {'labels': len(selected), 'detected': len(detected), 'missed': len(selected) - len(detected),
                'pre_label_detections': sum(row['delay_s'] < 0 for row in detected),
                'delay_s': distribution([row['delay_s'] for row in detected]),
                'available_delay_s': distribution([row['available_delay_s'] for row in detected]),
                'by_window': {str(window): {
                    'detected': sum(row['available_delay_s'] is not None and row['available_delay_s'] <= window
                                    for row in selected),
                    'not_detected': sum(row['available_delay_s'] is None or row['available_delay_s'] > window
                                        for row in selected)} for window in WINDOWS}}

    return {**summarize(rows), 'false_alarm_count': len(false_alarms),
            'false_alarm_event_keys': sorted(false_alarms), 'unscored_event_keys': sorted(unscored),
            'background_labels': sum(labels[key]['source_label'] == 'background' for key in test_ids),
            'by_class': {name: summarize([row for row in rows if row['source_label'] == name]) for name in CLASSES},
            'by_home': {home: {**summarize([row for row in rows if row['home_id'] == home]),
                              'false_alarm_count': sum(events[key]['home_id'] == home for key in false_alarms)}
                        for home in sorted({row['home_id'] for row in rows})}, 'label_details': rows}


def fit_early(rows, removed):
    candidates = [name for name in FEATURE_NAMES if name not in removed]
    if not rows:
        return {'pipeline': None, 'reason': 'no_available_train_samples', 'training_event_ids': []}
    matrix = feature_matrix((row['features'] for row in rows), candidates)
    active = [name for index, name in enumerate(candidates) if not np.isnan(matrix[:, index]).all()]
    usable = [row for row in rows if any(row['features']['values'][name] is not None for name in active)]
    if not usable:
        return {'pipeline': None, 'reason': 'no_observed_train_features', 'training_event_ids': []}
    pipeline = Pipeline([('imputer', SimpleImputer(strategy='median', add_indicator=True)),
                         ('rf', RandomForestClassifier(**RF_PARAMS))])
    pipeline.fit(feature_matrix((row['features'] for row in usable), active),
                 [row['source_label'] for row in usable])
    return {'pipeline': pipeline, 'reason': None, 'active_features': active,
            'training_event_ids': sorted(row['event_key'] for row in usable),
            'train_class_counts': dict(Counter(row['source_label'] for row in usable)),
            'missing_train_classes': sorted(set(CLASSES) - {row['source_label'] for row in usable})}


def predict_early(model, snapshot):
    if model['pipeline'] is None:
        return NO_PREDICTION
    matrix = feature_matrix([snapshot], model['active_features'])
    return 'unknown' if np.isnan(matrix).all() else str(model['pipeline'].predict(matrix)[0])


def summarize_predictions(rows, method):
    truth = [row['source_label'] for row in rows]
    predicted = [row['predictions'][method] for row in rows]
    columns = [*CLASSES, 'unknown', NO_PREDICTION]
    result = {
        'support': len(rows), 'no_prediction_count': predicted.count(NO_PREDICTION),
        'unknown_count': predicted.count('unknown'),
        'status_counts': dict(Counter(row['status'] for row in rows)),
        'missing_test_classes': sorted(set(CLASSES) - set(truth)),
        'macro_f1': float(f1_score(truth, predicted, labels=CLASSES, average='macro', zero_division=0)) if rows else None,
        'matrix_rows': CLASSES, 'matrix_columns': columns,
        'confusion_matrix': confusion_matrix(truth, predicted, labels=columns).tolist()[:len(CLASSES)] if rows else [],
        'per_class': classification_report(truth, predicted, labels=CLASSES, output_dict=True, zero_division=0) if rows else {},
    }
    denominator = len(rows)
    result['no_prediction_ratio'] = result['no_prediction_count'] / denominator if denominator else None
    result['unknown_ratio'] = result['unknown_count'] / denominator if denominator else None
    available = [row for row in rows if row['predictions'][method] != NO_PREDICTION]
    result['available_macro_f1'] = float(f1_score(
        [row['source_label'] for row in available], [row['predictions'][method] for row in available],
        labels=CLASSES, average='macro', zero_division=0)) if available else None
    return result


def evaluate_fold(events, labels, samples, train_ids, test_ids, *, ablation):
    models, records, windows = {}, [], {}
    variants = {'rf': set()}
    if ablation:
        variants.update({f'rf_without_{name}': fields for name, fields in SENSOR_GROUPS.items()})
    test_labels = [labels[key] for key in sorted(test_ids) if labels[key]['source_label'] in CLASSES]
    for window in WINDOWS:
        train_rows = [row for (key, offset), row in sorted(samples.items())
                      if key in train_ids and offset == window and row['status'] == 'available']
        fitted = {name: fit_early(train_rows, removed) for name, removed in variants.items()}
        models[str(window)] = fitted
        current = []
        for label in test_labels:
            candidates = [event for event in events.values() if event['eligible']
                          and event['label_ids'] == [label['label_id']]
                          and (event['event_key'], window) in samples]
            available = [event for event in candidates
                         if samples[event['event_key'], window]['status'] == 'available']
            chosen = min(available or candidates,
                         key=lambda event: parse_timestamp(event['detected_available_at']), default=None)
            sample = samples[chosen['event_key'], window] if chosen else None
            status = sample['status'] if sample else 'no_eligible_event'
            predictions = dict.fromkeys(['rule', *variants], NO_PREDICTION)
            if status == 'available':
                detected = DetectedEvent(**{name: chosen[name] for name in DetectedEvent.__dataclass_fields__})
                predictions['rule'] = classify_source(detected, sample['features'])
                predictions.update({name: predict_early(model, sample['features']) for name, model in fitted.items()})
            current.append({'label_id': label['label_id'], 'home_id': label['home_id'],
                            'source_label': label['source_label'], 'window_s': window,
                            'as_of': format_timestamp(parse_timestamp(label['start_at']) + timedelta(seconds=window)),
                            'event_key': chosen['event_key'] if chosen else None,
                            'status': status, 'features': sample['features'] if sample else None,
                            'predictions': predictions})
        methods = ['rule', *variants]
        overall = {method: summarize_predictions(current, method) for method in methods}
        by_class = {}
        for name in CLASSES:
            selected = [row for row in current if row['source_label'] == name]
            by_class[name] = {method: {
                **overall[method]['per_class'].get(name, {}),
                'no_prediction_count': sum(row['predictions'][method] == NO_PREDICTION for row in selected),
                'unknown_count': sum(row['predictions'][method] == 'unknown' for row in selected),
                'no_prediction_ratio': (sum(row['predictions'][method] == NO_PREDICTION for row in selected)
                                        / len(selected)) if selected else None,
                'unknown_ratio': (sum(row['predictions'][method] == 'unknown' for row in selected)
                                  / len(selected)) if selected else None} for method in methods}
        windows[str(window)] = {
            'train_available_events': len(train_rows),
            'models': {name: {key: value for key, value in model.items() if key != 'pipeline'}
                       for name, model in fitted.items()},
            'overall': overall, 'by_class': by_class,
            'by_home': {home: {method: summarize_predictions(
                [row for row in current if row['home_id'] == home], method) for method in methods}
                for home in sorted({row['home_id'] for row in current})},
        }
        records.extend(current)
    return windows, records, models


def evaluate(prepared, exported):
    metadata, events, labels, samples, ends, digest = load_inputs(prepared, exported)
    split = metadata['split']
    train_ids, test_ids = set(split['train_event_ids']), set(split['test_label_ids'])
    windows, records, models = evaluate_fold(events, labels, samples, train_ids, test_ids, ablation=True)

    def in_test(event):
        group = event['home_id'] if split['method'] == 'home' else (
            parse_timestamp(event['start_at']).astimezone(LOCAL_TIME).date().isoformat())
        return event['split'] == 'test' or (event['split'] is None and group in split['test_groups'])

    detection = detector_audit(events, labels, test_ids, ends, in_test)
    homes = sorted({labels[key]['home_id'] for key in split['train_label_ids'] + split['test_label_ids']})
    loho = {'status': 'skipped', 'reason': 'Need at least two homes; current export has one home.', 'folds': {}}
    if len(homes) >= 2:
        loho.update(status='completed', reason=None)
        all_ids = set(split['train_label_ids'] + split['test_label_ids'])
        for home in homes:
            fold_train = {key for key, event in events.items() if event['eligible'] and event['home_id'] != home}
            fold_test = {key for key in all_ids if labels[key]['home_id'] == home}
            fold_windows, fold_records, fold_models = evaluate_fold(
                events, labels, samples, fold_train, fold_test, ablation=False)
            loho['folds'][home] = {
                'train_event_ids': sorted(fold_train), 'test_label_ids': sorted(fold_test), 'windows': fold_windows,
                'detection': detector_audit(events, labels, fold_test, ends,
                                             lambda event, held_home=home: event['home_id'] == held_home)}
            models['loho_' + home] = fold_models
            records.extend({**row, 'fold': 'loho_' + home} for row in fold_records)
    report = {
        'evaluation_version': 'ml08-v1', 'dataset_version': metadata['dataset_version'],
        'dataset_kind': metadata['dataset_kind'], 'dataset_sha256': digest,
        'dataset_samples_sha256': metadata['samples_file']['sha256'], 'feature_version': 'features_v1',
        'model_version': MODEL_VERSION, 'baseline_version': RULE_VERSION, 'early_window_clock': 'label_start',
        'code_sha256': {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in
                        ('ml/evaluate.py', 'ml/train.py', 'ml/baseline.py')},
        'feature_code_sha256': metadata['code_sha256'], 'source_files': metadata['source_files'],
        'label_quality_audit': {key: metadata['quality'][key] for key in
                                ('labels_without_readings', 'overlapping_label_pairs', 'excluded_labels')},
        'dependencies': {name: version(name) for name in ('scikit-learn', 'numpy', 'scipy', 'joblib', 'threadpoolctl')},
        'split': split, 'rf_params': RF_PARAMS, 'windows': windows, 'detection': detection, 'leave_one_home_out': loho,
        'warnings': [*metadata['warnings'],
                     'Seven-class macro-F1 includes no_prediction and unknown as false negatives.',
                     'No carry-forward after event closure; event_closed has no prediction at that horizon.',
                     'False alarms counted only in confirmed background; unlabelled/ambiguous events are unscored.',
                     'Detection matches one-to-one in label start order: overlapping same home/room event nearest onset.',
                     'Signed detection delay uses detected_at; availability delay includes received_at.',
                     'Ablation removes classifier features only; the detector and sample eligibility stay fixed.',
                     'Per-horizon RF fits only available train snapshots at that horizon; no final snapshots.',
                     'LOHO folds are separate exploratory fits; never used to tune the primary held-out test.',
                     'No probability calibration: confidence is not assessed; predictions remain uncertain.'],
    }
    bundle = {'model_version': MODEL_VERSION, 'feature_version': 'features_v1',
              'dataset_sha256': digest, 'models': models}
    return bundle, report, records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Locked ML-06 directory')
    parser.add_argument('--export', type=Path, required=True, help='Matching readings/labels/manifest export')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.resolve() in (args.input.resolve(), args.export.resolve()):
        parser.error('--out must differ from --input and --export')
    try:
        bundle, report, records = evaluate(args.input, args.export)
        write_run(args.out, bundle, report, records)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(json.dumps({'dataset_version': report['dataset_version'], 'output': str(args.out),
                      'macro_f1': {window: {method: values['macro_f1'] for method, values in cell['overall'].items()}
                                   for window, cell in report['windows'].items()},
                      'detection': {key: report['detection'][key] for key in ('labels', 'detected', 'missed', 'false_alarm_count')},
                      'leave_one_home_out': report['leave_one_home_out']['status']}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Train and compare a final-event Random Forest with rule-v2 (ML-07)."""

import argparse
import io
import json
import platform
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.pipeline import Pipeline

from backend.app.schemas.events import FeatureSnapshot, FeatureValues
from ml.baseline import MODEL_VERSION as RULE_VERSION
from ml.baseline import build_rule_prediction
from ml.dataset import PRIMARY_CLASSES, ROOT
from ml.detector import DetectedEvent
from ml.readings import parse_timestamp

MODEL_VERSION = 'rf-final-v1'
FEATURE_NAMES = tuple(FeatureValues.model_fields)
CLASSES = sorted(PRIMARY_CLASSES)
RF_PARAMS = {
    'n_estimators': 200, 'max_depth': None, 'min_samples_leaf': 2,
    'max_features': 'sqrt', 'class_weight': 'balanced',
    'random_state': 42, 'n_jobs': 1,
}


def load_dataset(directory):
    """Check the ML-06 lock, event/label separation and final snapshot coverage."""
    directory = Path(directory)
    metadata_bytes = (directory / 'dataset.json').read_bytes()
    metadata = json.loads(metadata_bytes)
    if (metadata['preparation_version'] != 'ml06-v1'
            or metadata['feature_version'] != 'features_v1'
            or metadata['dataset_kind'] not in ('real', 'synthetic')
            or metadata['ready_for_training'] is not True):
        raise ValueError('Expected a ready ML-06 features_v1 dataset with explicit kind')
    for name, digest in metadata['code_sha256'].items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'ML-06 code fingerprint differs: {name}; rebuild to a new version')
    info = metadata['samples_file']
    if info['path'] != 'samples.jsonl':
        raise ValueError('Expected samples.jsonl')
    data = (directory / info['path']).read_bytes()
    if sha256(data).hexdigest() != info['sha256']:
        raise ValueError('Samples SHA-256 differs from the ML-06 lock')
    rows = [json.loads(line) for line in data.splitlines()]
    if len(rows) != info['count']:
        raise ValueError('Samples count differs from the ML-06 lock')
    split = metadata['split']
    for suffix in ('event_ids', 'label_ids', 'groups'):
        train, test = (split[f'{part}_{suffix}'] for part in ('train', 'test'))
        if len(set(train)) != len(train) or len(set(test)) != len(test) or set(train) & set(test):
            raise ValueError(f'Train/test overlap or duplicates in {suffix}')
    events = {event['event_key']: event for event in metadata['events']}
    if len(events) != len(metadata['events']):
        raise ValueError('Duplicate event metadata')
    expected = {}
    for part in ('train', 'test'):
        ids = split[f'{part}_event_ids']
        if not ids or set(ids) != {key for key, event in events.items() if event['split'] == part}:
            raise ValueError(f'{part} event list is empty or inconsistent')
        for key in ids:
            event = events[key]
            if (event['eligible'] is not True or event['source_label'] not in PRIMARY_CLASSES
                    or len(event['label_ids']) != 1
                    or not set(event['label_ids']) <= set(split[f'{part}_label_ids'])):
                raise ValueError(f'Invalid training event: {key}')
            expected[key] = part
    seen, final = set(), {}
    for row in rows:
        key, window = row['event_key'], row['window_s']
        if key not in expected or row['split'] != expected[key]:
            raise ValueError('Sample split differs from locked event split')
        event = events[key]
        if (window is not None and (type(window) is not int or window not in (30, 60, 120))
                or (key, window) in seen):
            raise ValueError('Invalid or duplicate event/window sample')
        seen.add((key, window))
        if (row['feature_version'] != 'features_v1'
                or any(row[field] != event[field] for field in
                       ('source_label', 'label_ids', 'home_id', 'room_id', 'node_id'))):
            raise ValueError('Sample identity/label/feature version differs from metadata')
        if row['status'] not in ('available', 'not_detected', 'event_closed'):
            raise ValueError('Invalid sample status')
        if row['status'] == 'available':
            FeatureSnapshot.model_validate(row['features'])
            if row['features']['as_of'] != row['as_of']:
                raise ValueError('Snapshot as_of differs from sample')
        elif row['features'] is not None:
            raise ValueError('Unavailable sample must have null features')
        if window is None:
            if row['status'] != 'available' or parse_timestamp(row['as_of']) != parse_timestamp(event['end_at']):
                raise ValueError('A final sample must be available at end_at')
            final[key] = row
    if set(final) != set(expected):
        raise ValueError('Every locked train/test event needs exactly one final sample')
    selected = {part: [final[key] for key in sorted(final) if expected[key] == part]
                for part in ('train', 'test')}
    return metadata, events, selected, sha256(metadata_bytes).hexdigest()


def feature_matrix(snapshots, names=FEATURE_NAMES):
    """Only sensor features enter the estimator; null becomes internal NaN."""
    snapshots = list(snapshots)
    for snapshot in snapshots:
        FeatureSnapshot.model_validate(snapshot)
    return np.array([[np.nan if snapshot['values'][name] is None else snapshot['values'][name]
                      for name in names] for snapshot in snapshots], dtype=float)


def predict_snapshot(model, snapshot):
    """Use the fitted feature order and preprocessing for final-event inference."""
    if model['model_version'] != MODEL_VERSION or model['feature_version'] != 'features_v1':
        raise ValueError('Unsupported model/feature version')
    matrix = feature_matrix([snapshot], model['active_features'])
    if np.isnan(matrix).all():
        return 'unknown'
    return str(model['pipeline'].predict(matrix)[0])


def metrics(truth, predictions):
    """Seven-class macro-F1 counts unknown as a false negative, never drops it."""
    return {
        'macro_f1': float(f1_score(truth, predictions, labels=CLASSES, average='macro', zero_division=0)),
        'per_class': classification_report(truth, predictions, labels=CLASSES,
                                           output_dict=True, zero_division=0),
        'confusion_matrix': confusion_matrix(truth, predictions, labels=[*CLASSES, 'unknown']).tolist()[:-1],
        'matrix_rows': CLASSES, 'matrix_columns': [*CLASSES, 'unknown'],
        'unknown_count': predictions.count('unknown'),
        'unknown_ratio': predictions.count('unknown') / len(predictions),
        'test_events': len(truth),
    }


def train(directory):
    metadata, events, selected, dataset_digest = load_dataset(directory)
    train_rows, test_rows = selected['train'], selected['test']
    train_matrix = feature_matrix(row['features'] for row in train_rows)
    # A column absent throughout train cannot provide evidence at test time.
    active = [name for index, name in enumerate(FEATURE_NAMES)
              if not np.isnan(train_matrix[:, index]).all()]
    if not active:
        raise ValueError('No observed training features')
    if any(all(row['features']['values'][name] is None for name in active) for row in train_rows):
        raise ValueError('Training event has no observed active features')
    pipeline = Pipeline([
        ('imputer', SimpleImputer(strategy='median', add_indicator=True)),
        ('rf', RandomForestClassifier(**RF_PARAMS)),
    ])
    pipeline.fit(feature_matrix((row['features'] for row in train_rows), active),
                 [row['source_label'] for row in train_rows])
    dependencies = {name: version(name) for name in ('scikit-learn', 'numpy', 'scipy', 'joblib', 'threadpoolctl')}
    code = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in
            ('ml/train.py', 'ml/baseline.py', 'backend/app/schemas/events.py')}
    model = {
        'model_version': MODEL_VERSION, 'feature_version': 'features_v1',
        'feature_names': list(FEATURE_NAMES), 'active_features': active,
        'dataset_sha256': dataset_digest, 'dataset_version': metadata['dataset_version'],
        'dataset_kind': metadata['dataset_kind'], 'pipeline': pipeline,
        'code_sha256': code, 'dependencies': dependencies,
    }
    predictions = []
    for row in test_rows:
        event = events[row['event_key']]
        detected = DetectedEvent(**{name: event[name] for name in DetectedEvent.__dataclass_fields__})
        rule = build_rule_prediction(detected, row['features'], window_s=None)
        rf = {**rule, 'source_label': predict_snapshot(model, row['features']),
              'method': 'rf', 'model_version': MODEL_VERSION}
        predictions.append({'event_key': row['event_key'], 'source_label': row['source_label'],
                            'rule': rule, 'rf': rf})
    truth = [row['source_label'] for row in test_rows]
    warnings = list(metadata['warnings'])
    warnings.append('Final detected, eligible events only; no early or end-to-end detection metrics (ML-08).')
    warnings.append('RF probabilities are uncalibrated: confidence=null and decision_status=uncertain.')
    for part, rows in selected.items():
        missing = sorted(PRIMARY_CLASSES - {row['source_label'] for row in rows})
        if missing:
            warnings.append(f'{part} missing classes: {", ".join(missing)}; macro-F1 still averages seven classes.')
    report = {
        **{key: value for key, value in model.items() if key != 'pipeline'},
        'evaluation_version': 'ml07-v1', 'evaluation_window': 'final',
        'baseline_version': RULE_VERSION, 'python_version': platform.python_version(),
        'dataset_samples_sha256': metadata['samples_file']['sha256'],
        'feature_code_sha256': metadata['code_sha256'], 'source_files': metadata['source_files'],
        'split': metadata['split'], 'warnings': warnings, 'rf_params': RF_PARAMS,
        'preprocessing': 'Train-only active columns, median imputation and missing indicators; no scaling.',
        'dropped_all_null_train_features': sorted(set(FEATURE_NAMES) - set(active)),
        'counts': {part: dict(Counter(row['source_label'] for row in rows)) for part, rows in selected.items()},
        'evaluated_test_event_ids': [row['event_key'] for row in test_rows],
        'metrics': {method: metrics(truth, [row[method]['source_label'] for row in predictions])
                    for method in ('rule', 'rf')},
    }
    return model, report, predictions


def write_run(directory, model, report, predictions):
    """Permit identical reruns; never replace a different experiment."""
    buffer = io.BytesIO()
    joblib.dump(model, buffer)
    model_bytes = buffer.getvalue()
    predictions_bytes = ''.join(json.dumps(row, sort_keys=True, allow_nan=False) + '\n'
                                for row in predictions).encode('utf-8')
    saved_report = {**report, 'artifacts': {
        name: sha256(data).hexdigest() for name, data in
        (('model.joblib', model_bytes), ('test_predictions.jsonl', predictions_bytes))}}
    files = {'model.joblib': model_bytes, 'test_predictions.jsonl': predictions_bytes,
             'report.json': (json.dumps(saved_report, indent=2, sort_keys=True, allow_nan=False) + '\n').encode('utf-8')}
    directory = Path(directory)
    for name, data in files.items():
        path = directory / name
        if path.exists() and path.read_bytes() != data:
            raise FileExistsError(f'{path} differs; choose a new output directory')
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        path = directory / name
        try:
            with path.open('xb') as handle:
                handle.write(data)
        except FileExistsError:
            if path.read_bytes() != data:
                raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Locked ML-06 dataset directory')
    parser.add_argument('--out', type=Path, required=True, help='Separate experiment output directory')
    args = parser.parse_args(argv)
    if args.input.resolve() == args.out.resolve():
        parser.error('--out must differ from --input')
    try:
        model, report, predictions = train(args.input)
        write_run(args.out, model, report, predictions)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(json.dumps({'model_version': MODEL_VERSION, 'dataset_kind': report['dataset_kind'],
                      'macro_f1': {key: value['macro_f1'] for key, value in report['metrics'].items()},
                      'output': str(args.out)}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

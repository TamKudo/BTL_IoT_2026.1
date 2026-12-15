"""ML-09: fit RF snapshots on the detected_at clock used by the live API."""

import argparse
import json
from datetime import timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

from ml.confidence import DECISION_POLICY
from ml.dataset import CONTEXT, ROOT, load_export, replay_events
from ml.evaluate import fit_early
from ml.features import extract_features
from ml.readings import format_timestamp, parse_timestamp
from ml.train import RF_PARAMS, load_dataset, write_run

MODEL_VERSION = 'rf-realtime-v2'
WINDOWS = (30, 60, 120, None)


def train_runtime(prepared, exported):
    metadata, locked, _, digest = load_dataset(prepared)
    exported = Path(exported)
    manifest, readings, _ = load_export(exported)
    if (manifest['dataset_version'] != metadata['dataset_version']
            or sha256((exported / 'manifest.json').read_bytes()).hexdigest()
            != metadata['source_files']['manifest_sha256']):
        raise ValueError('Export differs from the locked dataset')
    events, streams, _ = replay_events(readings)
    replayed = {row['event_key']: row for row in events}
    train_ids = set(metadata['split']['train_event_ids'])
    models, descriptions = {}, {}
    for window in WINDOWS:
        rows = []
        for key in sorted(train_ids):
            event = replayed[key]['event']
            if any(getattr(event, name) != locked[key][name] for name in event.__dataclass_fields__):
                raise ValueError('Replayed event differs from the ML-06 lock')
            cutoff = (parse_timestamp(event.end_at) if window is None else
                      parse_timestamp(event.detected_at) + timedelta(seconds=window))
            if window is not None and (cutoff >= parse_timestamp(event.end_at)
                                       or cutoff < parse_timestamp(replayed[key]['detected_available_at'])):
                continue
            context_start = parse_timestamp(event.start_at) - CONTEXT
            observed = [row for row in streams[event.home_id, event.room_id, event.node_id]
                        if context_start <= parse_timestamp(row['timestamp']) <= cutoff]
            snapshot = extract_features(event, observed, as_of=format_timestamp(cutoff))
            rows.append({'event_key': key, 'source_label': locked[key]['source_label'], 'features': snapshot})
        tag = 'final' if window is None else str(window)
        models[tag] = fit_early(rows, set())
        descriptions[tag] = {name: value for name, value in models[tag].items() if name != 'pipeline'}
    report = {
        'model_version': MODEL_VERSION, 'feature_version': 'features_v1', 'prediction_clock': 'detected_at',
        'dataset_version': metadata['dataset_version'], 'dataset_kind': metadata['dataset_kind'],
        'dataset_sha256': digest, 'source_files': metadata['source_files'], 'split': metadata['split'],
        'feature_code_sha256': metadata['code_sha256'], 'rf_params': RF_PARAMS, 'windows': descriptions,
        'decision_policy': DECISION_POLICY,
        'training_code_sha256': {name: sha256((ROOT / name).read_bytes()).hexdigest()
                                for name in ('ml/runtime_model.py', 'ml/evaluate.py', 'ml/train.py', 'ml/confidence.py')},
        'dependencies': {name: version(name) for name in ('scikit-learn', 'numpy', 'scipy', 'joblib', 'threadpoolctl')},
        'warnings': [*metadata['warnings'], 'Train split only; no accuracy claim for the detected_at models.',
                     'Confidence is RF predict_proba agreement, not calibrated real-world accuracy.',
                     'Acceptance thresholds are fixed engineering policy; not selected using test outcomes.'],
    }
    bundle = {key: value for key, value in report.items() if key != 'windows'}
    bundle['models'] = models
    return bundle, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--export', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.resolve() in (args.input.resolve(), args.export.resolve()):
        parser.error('--out must differ from the data directories')
    try:
        bundle, report = train_runtime(args.input, args.export)
        write_run(args.out, bundle, report, [])
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(json.dumps({'model_version': MODEL_VERSION, 'output': str(args.out),
                      'train_counts': {tag: len(model['training_event_ids'])
                                       for tag, model in bundle['models'].items()}}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Contract v1 realtime RF pipeline; the factory is called by the backend."""

import io
import json
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path

import joblib

from backend.app.core.config import load_settings
from backend.app.workers.ml_orchestrator import ThanhMlPipelineAdapter
from ml.baseline import MIN_PM_COVERAGE, build_rule_prediction
from ml.confidence import DECISION_POLICY, accepted, rank_candidates
from ml.dataset import ROOT
from ml.detector import PM25Detector
from ml.features import extract_features
from ml.runtime_model import MODEL_VERSION, WINDOWS


def load_model(directory):
    """Load trusted local joblib only after checking its manifest and feature revision."""
    directory = Path(directory)
    report = json.loads((directory / 'report.json').read_bytes())
    data = (directory / 'model.joblib').read_bytes()
    if (report['model_version'] != MODEL_VERSION or report['feature_version'] != 'features_v1'
            or report['prediction_clock'] != 'detected_at'
            or sha256(data).hexdigest() != report['artifacts']['model.joblib']
            or report.get('decision_policy') != DECISION_POLICY):
        raise ValueError('Invalid realtime model manifest/hash/clock')
    for name, digest in report['feature_code_sha256'].items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'Feature revision differs: {name}; rebuild the realtime model')
    for name, expected in report['dependencies'].items():
        if version(name) != expected:
            raise ValueError(f'{name} version differs from the trained model')
    bundle = joblib.load(io.BytesIO(data))
    if (bundle['model_version'] != MODEL_VERSION or bundle['prediction_clock'] != 'detected_at'
            or set(bundle['models']) != {'final', '30', '60', '120'}
            or bundle.get('decision_policy') != DECISION_POLICY):
        raise ValueError('Invalid realtime model bundle')
    return bundle


def build_rf_prediction(bundle, event, snapshot, *, window_s):
    if window_s not in WINDOWS or type(window_s) is bool:
        raise ValueError('Unsupported prediction window')
    prediction = build_rule_prediction(event, snapshot, window_s=window_s)
    values = snapshot['values']
    tag = 'final' if window_s is None else str(window_s)
    candidates = []
    if (values['pm25_peak'] is not None and values['valid_sample_ratio'] is not None
            and values['valid_sample_ratio'] >= MIN_PM_COVERAGE):
        candidates = rank_candidates(bundle['models'][tag], snapshot)
    return {**prediction, 'source_label': candidates[0]['source_label'] if candidates else 'unknown',
            'confidence': candidates[0]['confidence'] if candidates else None,
            'decision_status': 'accepted' if accepted(candidates) else 'uncertain',
            'method': 'rf', 'model_version': MODEL_VERSION}


def create_pipeline(*, model_path=None):
    bundle = load_model(model_path or load_settings().ml_model_path)

    def predict(event, snapshot, *, window_s):
        prediction = build_rf_prediction(bundle, event, snapshot, window_s=window_s)
        tag = 'final' if window_s is None else str(window_s)
        candidates = rank_candidates(bundle['models'][tag], snapshot) if prediction['confidence'] is not None else []
        return prediction, candidates[:3]

    return ThanhMlPipelineAdapter(PM25Detector(), extract_features, predict)

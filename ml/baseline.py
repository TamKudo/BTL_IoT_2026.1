"""Rule-based baseline and contract v1 prediction payloads (ML-05)."""

from collections.abc import Iterable, Iterator, Mapping
from datetime import timedelta

from ml.detector import DetectedEvent
from ml.features import FeatureSnapshot, extract_features
from ml.readings import format_timestamp, parse_timestamp

MODEL_VERSION = 'rule-v2'
PREDICTION_WINDOWS = (30, 60, 120)
MIN_PM_COVERAGE = 0.8
HIGH_PM_EXCESS = 30.0


def _at_least(value: float | None, threshold: float) -> bool:
    return value is not None and value >= threshold


def classify_source(event: DetectedEvent, snapshot: FeatureSnapshot) -> str:
    """Suggest one source from the observed signals, or abstain on ambiguity."""
    values = snapshot['values']
    pm25_peak = values['pm25_peak']
    if pm25_peak is None or not _at_least(values['valid_sample_ratio'], MIN_PM_COVERAGE):
        return 'unknown'

    high_pm = pm25_peak - event.baseline_pm25 >= HIGH_PM_EXCESS
    voc = values['voc_raw_delta']
    voc_drop = None if voc is None else -voc
    temperature = values['temperature_delta']
    humidity = values['humidity_delta']
    co2 = values['co2_delta']

    if high_pm:
        if _at_least(voc_drop, 200) and _at_least(temperature, 1.0):
            return 'frying'
        return 'unknown'

    matches = []
    if _at_least(humidity, 3.0) and _at_least(temperature, 0.5):
        matches.append('boiling')
    if _at_least(voc_drop, 500) and co2 is not None and co2 < 50:
        matches.append('cleaning')
    if _at_least(co2, 150):
        matches.append('occupied_room')
    return matches[0] if len(matches) == 1 else 'unknown'


def build_rule_prediction(
    event: DetectedEvent,
    snapshot: FeatureSnapshot,
    *,
    window_s: int | None,
) -> dict:
    """Build the POST body for a scheduled or final prediction."""
    as_of = parse_timestamp(snapshot['as_of'])
    end = parse_timestamp(event.end_at) if event.end_at is not None else None
    if window_s is None:
        if as_of != end:
            raise ValueError('A final prediction requires as_of=end_at of a closed event')
    else:
        if type(window_s) is not int or window_s not in PREDICTION_WINDOWS:
            raise ValueError('window_s must be 30, 60, 120 or None')
        elapsed = as_of - parse_timestamp(event.detected_at)
        if elapsed != timedelta(seconds=window_s) or (end is not None and as_of >= end):
            raise ValueError('An early prediction requires detected_at + window_s before closure')

    return {
        'window_s': window_s,
        'as_of': snapshot['as_of'],
        'feature_version': 'features_v1',
        'features': snapshot,
        'source_label': classify_source(event, snapshot),
        'confidence': None,
        'model_version': MODEL_VERSION,
        'method': 'rule',
        'decision_status': 'uncertain',
        'review_of_prediction_id': None,
    }


def closed_event_requests(event: DetectedEvent, readings: Iterable[Mapping]) -> Iterator[dict]:
    """Export a closed replay event's request bodies in submission order."""
    if event.end_at is None:
        raise ValueError('This replay export requires a closed event')
    observed = list(readings)
    detected = parse_timestamp(event.detected_at)
    end = parse_timestamp(event.end_at)

    yield {'event_create_request': event.create_payload()}
    for window_s in PREDICTION_WINDOWS:
        offset = timedelta(seconds=window_s)
        if offset >= end - detected:
            break
        snapshot = extract_features(event, observed, as_of=format_timestamp(detected + offset))
        yield {'prediction_create_request': build_rule_prediction(event, snapshot, window_s=window_s)}

    snapshot = extract_features(event, observed, as_of=event.end_at)
    yield {'event_patch_request': {**event.patch_payload(), 'features': snapshot}}
    yield {'final_prediction_request': build_rule_prediction(event, snapshot, window_s=None)}
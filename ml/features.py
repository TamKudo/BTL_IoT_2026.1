"""Build a point-in-time features_v1 snapshot for training and inference."""

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from math import isfinite
from statistics import StatisticsError, linear_regression, median
from typing import TypedDict

from ml.detector import DetectedEvent
from ml.readings import (
    Scd40Guard,
    format_timestamp,
    parse_timestamp,
    usable_measurement,
)

BASELINE_LOOKBACK = timedelta(seconds=300)
SLOT = timedelta(seconds=1)
SCD40_FIELDS = ('co2', 'temperature', 'humidity')


class FeatureSnapshot(TypedDict):
    as_of: str
    values: dict[str, float | None]


def _slope(points: list[tuple[timedelta, float]]) -> float | None:
    if len(points) < 2:
        return None
    times = [offset.total_seconds() for offset, _ in points]
    values = [value for _, value in points]
    try:
        slope = linear_regression(times, values).slope
    except (StatisticsError, OverflowError):
        return None
    return slope if isfinite(slope) else None


def _difference(value: float | None, baseline: float | None) -> float | None:
    if value is None or baseline is None:
        return None
    delta = value - baseline
    return delta if isfinite(delta) else None


def _sorted_guarded(readings: Iterable[Mapping], event: DetectedEvent, cutoff: datetime) -> list[Mapping]:
    timed = []
    for row in readings:
        if (row.get('home_id'), row.get('room_id'), row.get('node_id')) != (
            event.home_id, event.room_id, event.node_id,
        ) or row.get('timestamp') is None or row.get('time_synced') is not True:
            continue
        measured_at = parse_timestamp(row['timestamp'])
        received_at = row.get('received_at')
        available_at = max(measured_at, parse_timestamp(received_at)) if received_at else measured_at
        if available_at <= cutoff:
            timed.append((available_at, measured_at, row))
    # Apply the guard when a packet becomes available. A delayed failure must
    # not retroactively suppress baseline samples observed before its arrival.
    timed.sort(key=lambda item: item[:2])
    guard = Scd40Guard()
    guarded = [guard.apply(row) for _, _, row in timed]
    guarded.sort(key=lambda row: parse_timestamp(row['timestamp']))
    return guarded


def extract_features(
    event: DetectedEvent,
    readings: Iterable[Mapping],
    *,
    as_of: str,
) -> FeatureSnapshot:
    """Compute all 11 v1 values using deduplicated readings known by as_of.

    Feed the same accepted stream in replay and live use. If received_at is
    present, it also bounds availability. Otherwise timestamp is the replay clock.
    """
    start = parse_timestamp(event.start_at)
    cutoff = parse_timestamp(as_of)
    if cutoff < start or (event.end_at is not None and cutoff > parse_timestamp(event.end_at)):
        raise ValueError('as_of must be within the event window')

    # Keyed by sample time, so one SCD40 sample repeated in many readings counts once.
    before: dict[str, dict[datetime, float]] = {name: {} for name in ('voc_raw', *SCD40_FIELDS)}
    during: dict[str, dict[datetime, float]] = {name: {} for name in ('voc_raw', *SCD40_FIELDS)}
    latest_pm25: tuple[datetime, float] | None = None
    pm25_points: list[tuple[timedelta, float]] = []
    pm10_peak = None
    occupied_slots: set[int] = set()
    observed_window = False

    for reading in _sorted_guarded(readings, event, cutoff):
        if (reading.get('home_id'), reading.get('room_id'), reading.get('node_id')) != (
            event.home_id, event.room_id, event.node_id,
        ):
            continue
        raw_timestamp = reading.get('timestamp')
        if raw_timestamp is None or reading.get('time_synced') is not True:
            continue
        timestamp = parse_timestamp(raw_timestamp)
        if timestamp > cutoff or start - timestamp > BASELINE_LOOKBACK:
            continue
        received_at = reading.get('received_at')
        available_at = max(timestamp, parse_timestamp(received_at)) if received_at is not None else timestamp
        if available_at > cutoff:
            continue

        if timestamp >= start:
            observed_window = True
            pm25 = usable_measurement(reading, 'pm25')
            if pm25 is not None:
                offset = timestamp - start
                pm25_points.append((offset, pm25))
                # Round to the nearest second: timestamps jitter by a few milliseconds.
                occupied_slots.add((offset + SLOT / 2) // SLOT)
                latest_pm25 = (timestamp, pm25)
            pm10 = usable_measurement(reading, 'pm10')
            if pm10 is not None and (pm10_peak is None or pm10 > pm10_peak):
                pm10_peak = pm10

        voc = usable_measurement(reading, 'voc_raw')
        if voc is not None:
            if available_at < start:
                before['voc_raw'][timestamp] = voc
            elif timestamp >= start:
                during['voc_raw'][timestamp] = voc

        scd40_timestamp = reading.get('scd40_sample_at')
        if scd40_timestamp is None:
            continue
        sample_at = parse_timestamp(scd40_timestamp)
        if sample_at > timestamp or start - sample_at > BASELINE_LOOKBACK:
            continue
        if available_at < start:
            target = before
        elif sample_at >= start:
            target = during
        else:
            continue
        for field in SCD40_FIELDS:
            value = usable_measurement(reading, field)
            if value is not None:
                target[field][sample_at] = value

    pm25_peak = max((value for _, value in pm25_points), default=None)
    ratio = pm25_peak / pm10_peak if pm25_peak is not None and pm10_peak else None
    expected_slots = (cutoff - start + SLOT / 2) // SLOT + 1
    values = {
        'pm25_peak': pm25_peak,
        'pm25_delta': _difference(latest_pm25[1] if latest_pm25 else None, event.baseline_pm25),
        'pm25_slope': _slope(pm25_points),
        'pm10_peak': pm10_peak,
        'pm25_pm10_ratio': ratio if ratio is not None and isfinite(ratio) else None,
        'duration_s': (cutoff - start).total_seconds(),
        'valid_sample_ratio': len(occupied_slots) / expected_slots if observed_window else None,
    }
    # Largest change since the event started, against the median before it.
    # VOC raw falls when VOC rises, so its delta is normally negative.
    for field in ('voc_raw', *SCD40_FIELDS):
        pick = min if field == 'voc_raw' else max
        values[f'{field}_delta'] = _difference(
            pick(during[field].values()) if during[field] else None,
            median(before[field].values()) if before[field] else None,
        )
    return {'as_of': format_timestamp(cutoff), 'values': values}

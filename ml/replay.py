"""Replay two synthetic PM2.5 scenarios as contract v1 JSON Lines."""

import argparse
import json
from collections.abc import Iterator
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from ml.baseline import closed_event_requests
from ml.detector import PM25Detector
from ml.features import extract_features
from ml.readings import MEASUREMENT_FIELDS, format_timestamp


def replay_readings(*, include_multisensor: bool = False) -> Iterator[dict]:
    """Yield one reading per simulated second, with the stable scenario first."""
    baseline = (5,) * 60
    elevated = (80,) * 12
    scenarios = (
        ('demo-stable', baseline * 3),
        ('demo-spike', baseline + elevated + baseline),
    )
    if include_multisensor:
        scenarios += (('demo-multisensor', baseline + (80,) * 130 + baseline),)
    timestamp = datetime(2026, 11, 26, 1, tzinfo=UTC)
    second = timedelta(seconds=1)
    missing_measurements = dict.fromkeys(MEASUREMENT_FIELDS)

    for node_id, pm25_values in scenarios:
        for seq, pm25 in enumerate(pm25_values):
            reading = {
                'schema_version': '1.0',
                'home_id': 'demo',
                'room_id': 'R01',
                'node_id': node_id,
                'boot_id': 'B001',
                'seq': seq,
                'uptime_ms': seq * 1000,
                'timestamp': timestamp.isoformat(timespec='seconds').replace('+00:00', 'Z'),
                **missing_measurements,
                'pm25': pm25,
                'scd40_sample_at': None,
                'time_synced': True,
                'sensor_flags': {'sds011': 'ok', 'sgp40': 'error', 'scd40': 'error'},
            }
            if node_id == 'demo-multisensor':
                scd40_delay = seq % 5
                reading.update(
                    pm10=pm25 * 1.25,
                    voc_raw=24400 if seq >= len(baseline) else 25000,
                    co2=600,
                    temperature=27 if seq - scd40_delay >= len(baseline) else 25,
                    humidity=55,
                    scd40_sample_at=format_timestamp(timestamp - scd40_delay * second),
                    sensor_flags={'sds011': 'ok', 'sgp40': 'ok', 'scd40': 'ok'},
                )
            yield reading
            timestamp += second


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=('Expected output: 180 readings at 5 ug/m3 from demo-stable, then '
                '132 readings from demo-spike (60 at 5, 12 at 80, 60 at 5). '
                'Timestamps advance by one simulated second per reading.'),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--detect', action='store_true', help='Print event opens and closes instead of readings')
    mode.add_argument('--features', action='store_true', help='Print feature snapshots at detection and closure')
    mode.add_argument('--baseline', action='store_true', help='Export v1 event and rule prediction requests')
    args = parser.parse_args()
    detector = PM25Detector() if args.detect or args.features or args.baseline else None
    observed = []
    for reading in replay_readings(include_multisensor=args.baseline):
        if detector is None:
            print(json.dumps(reading), flush=True)
            continue
        if args.features or args.baseline:
            observed.append(reading)
        event = detector.process(reading)
        if event is None:
            continue
        if args.baseline:
            if event.end_at is not None:
                for request in closed_event_requests(event, observed):
                    print(json.dumps(request, allow_nan=False), flush=True)
            continue
        if args.features:
            output = extract_features(event, observed, as_of=event.end_at or event.detected_at)
        else:
            output = {**asdict(event), 'status': event.status}
        print(json.dumps(output, allow_nan=False), flush=True)


if __name__ == '__main__':
    main()
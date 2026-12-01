"""Replay two synthetic PM2.5 scenarios as contract v1 JSON Lines."""

import argparse
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
import json

from ml.readings import MEASUREMENT_FIELDS


def replay_readings() -> Iterator[dict]:
    """Yield one reading per simulated second, with the stable scenario first."""
    baseline = (5,) * 12
    elevated = (80,) * 12
    scenarios = (
        ('demo-stable', baseline * 3),
        ('demo-spike', baseline + elevated + baseline),
    )
    timestamp = datetime(2026, 11, 26, 1, tzinfo=timezone.utc)
    second = timedelta(seconds=1)
    missing_measurements = dict.fromkeys(MEASUREMENT_FIELDS)

    for node_id, pm25_values in scenarios:
        for seq, pm25 in enumerate(pm25_values):
            yield {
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
                'sensor_flags': {'pms5003': 'ok', 'sgp41': 'error', 'scd40': 'error'},
            }
            timestamp += second


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=('Expected output: 36 readings at 5 ug/m3 from demo-stable, then '
                '36 readings from demo-spike (12 at 5, 12 at 80, 12 at 5). '
                'Timestamps advance by one simulated second per reading.'),
    )
    parser.parse_args()
    for reading in replay_readings():
        print(json.dumps(reading), flush=True)


if __name__ == '__main__':
    main()

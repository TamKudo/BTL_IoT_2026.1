"""Prepare contract v1 telemetry for offline ML replay (ML-01)."""

import argparse
import json
import re
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import isfinite
from pathlib import Path

DEFAULT_INPUT = Path(__file__).resolve().parents[1] / 'contracts/fixtures/telemetry.json'
MEASUREMENT_SENSORS = {
    'pm25': 'sds011', 'pm10': 'sds011', 'voc_raw': 'sgp40',
    'co2': 'scd40', 'temperature': 'scd40', 'humidity': 'scd40',
}
MEASUREMENT_FIELDS = tuple(MEASUREMENT_SENSORS)
UTC_TIMESTAMP = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{3})?Z')
IDENTIFIER = re.compile(r'[A-Za-z0-9_-]{1,64}')
VOC_RAW_INVALID_FROM = 65000  # 65529/65535 are read failures flagged 'ok'
SCD40_SETTLE = timedelta(seconds=60)


def parse_timestamp(value: str) -> datetime:
    """Parse the two UTC timestamp formats allowed by contract v1."""
    if not isinstance(value, str) or not UTC_TIMESTAMP.fullmatch(value):
        raise ValueError(f'Invalid contract v1 timestamp: {value!r}')
    return datetime.fromisoformat(value)


def format_timestamp(timestamp: datetime) -> str:
    """Format a UTC datetime from the v1 reading pipeline."""
    return timestamp.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def usable_measurement(reading: Mapping, field: str) -> float | None:
    flags = reading.get('sensor_flags')
    value = reading.get(field)
    if not isinstance(flags, Mapping) or flags.get(MEASUREMENT_SENSORS[field]) != 'ok':
        return None
    if type(value) not in (int, float) or (field != 'temperature' and value < 0):
        return None
    if (field == 'voc_raw' and type(value) is not int) or (field == 'humidity' and value > 100):
        return None
    if field == 'voc_raw' and value >= VOC_RAW_INVALID_FROM:
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if isfinite(value) else None


class Scd40Guard:
    """Workaround until the firmware is fixed.

    While the SCD40 is failing, and for SCD40_SETTLE afterwards, mark both SCD40
    and SGP40 as unusable. Feed readings of each node in timestamp order.
    """

    def __init__(self) -> None:
        self._bad_at: dict[str, datetime] = {}

    def apply(self, reading: Mapping) -> Mapping:
        flags = reading.get('sensor_flags')
        timestamp = reading.get('timestamp')
        if not isinstance(flags, Mapping) or timestamp is None:
            return reading
        now = parse_timestamp(timestamp)
        node_id = reading.get('node_id')
        if flags.get('scd40') != 'ok':
            self._bad_at[node_id] = now
        last_bad = self._bad_at.get(node_id)
        if last_bad is None or now - last_bad >= SCD40_SETTLE:
            return reading
        return {**reading, 'sensor_flags': {**flags, 'scd40': 'error', 'sgp40': 'error'}}


@dataclass
class ReplayReadings:
    by_node: dict[str, list[dict]] = field(default_factory=dict)
    total_readings: int = 0
    duplicates: int = 0
    without_timestamp: int = 0
    skipped_status: int = 0
    conflicts: list[dict] = field(default_factory=list)

    @property
    def summary(self) -> dict:
        return {
            'total_readings': self.total_readings,
            'valid_readings': sum(len(rows) for rows in self.by_node.values()),
            'duplicates': self.duplicates,
            'without_timestamp': self.without_timestamp,
            'skipped_status': self.skipped_status,
            'conflicting_duplicates': len(self.conflicts),
            'nodes': {node: len(rows) for node, rows in self.by_node.items()},
        }


def clean_readings(readings: Iterable[dict]) -> ReplayReadings:
    """Group telemetry by node, keeping the first payload for each sample key.

    The caller supplies contract v1 telemetry, without status messages. This
    checks sample keys and replay timestamps, not the full sensor schema.
    Missing measurement fields become None; existing values/flags are preserved.
    Deduplication precedes time filtering and sorting, so first means first in
    input order. Missing-time counts exclude deliveries already counted as dupes.
    """
    result = ReplayReadings()
    seen = {}
    for reading in readings:
        if not isinstance(reading, dict):
            raise ValueError('Each reading must be a JSON object')
        for name in ('node_id', 'boot_id'):
            value = reading.get(name)
            if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
                raise ValueError(f'Invalid {name}: {value!r}')
        seq = reading.get('seq')
        if type(seq) is not int or seq < 0:
            raise ValueError(f'Invalid seq: {seq!r}')

        result.total_readings += 1
        key = (reading['node_id'], reading['boot_id'], seq)
        if key in seen:
            result.duplicates += 1
            if seen[key] != reading:
                result.conflicts.append({
                    'key': dict(zip(('node_id', 'boot_id', 'seq'), key)),
                    'kept': deepcopy(seen[key]),
                    'discarded': deepcopy(reading),
                })
            continue
        seen[key] = deepcopy(reading)

        timestamp = reading.get('timestamp')
        if timestamp is None:
            result.without_timestamp += 1
            continue
        parse_timestamp(timestamp)
        if reading.get('time_synced') is not True:
            raise ValueError('A timestamp requires time_synced=true')

        cleaned = deepcopy(reading)
        for name in (*MEASUREMENT_FIELDS, 'scd40_sample_at'):
            cleaned.setdefault(name, None)
        result.by_node.setdefault(reading['node_id'], []).append(cleaned)

    # Parse timestamps instead of sorting strings: seconds and milliseconds
    # forms can otherwise be ordered incorrectly within the same second.
    result.by_node = dict(sorted(result.by_node.items()))
    for rows in result.by_node.values():
        rows.sort(key=lambda row: (
            parse_timestamp(row['timestamp']), row['boot_id'], row['seq'],
        ))
    return result


def load_fixture(path: str | Path = DEFAULT_INPUT) -> ReplayReadings:
    """Read the shared scenario-name -> payload fixture, excluding node status."""
    fixture = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(fixture, dict):
        raise ValueError('Fixture must be an object mapping scenario names to payloads')
    readings = []
    skipped_status = 0
    for name, payload in fixture.items():
        if not isinstance(payload, dict):
            raise ValueError(f'Fixture scenario {name!r} must be a JSON object')
        if 'online' in payload and 'seq' not in payload:
            skipped_status += 1
        else:
            readings.append(payload)
    result = clean_readings(readings)
    result.skipped_status = skipped_status
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, default=DEFAULT_INPUT,
                        help='Path to the contract v1 telemetry fixture')
    parser.add_argument('--output', type=Path,
                        help='Write summary, grouped readings and conflicts as JSON')
    args = parser.parse_args(argv)
    if args.output and args.output.resolve() == args.input.resolve():
        parser.error('--output must differ from --input')
    try:
        result = load_fixture(args.input)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps({
                'summary': result.summary,
                'by_node': result.by_node,
                'conflicts': result.conflicts,
            }, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    except (OSError, ValueError) as error:
        parser.exit(1, f'Error: {error}\n')
    print(json.dumps(result.summary, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
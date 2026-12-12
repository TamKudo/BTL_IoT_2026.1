import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator

from ml.detector import DetectedEvent
from ml.features import extract_features
from ml.readings import format_timestamp
from ml.replay import main

START = datetime(2026, 11, 26, 1, tzinfo=UTC)
SCHEMA = Path(__file__).resolve().parents[1] / 'contracts' / 'v1.schema.json'


def timestamp(second: float) -> str:
    return format_timestamp(START + timedelta(seconds=second))


class MLFeaturesTest(unittest.TestCase):
    def setUp(self):
        self.event = DetectedEvent('H01', 'R01', 'N01', timestamp(0), timestamp(2), 10.0)

    def reading(self, second, **changes):
        return {
            'home_id': 'H01', 'room_id': 'R01', 'node_id': 'N01', 'time_synced': True,
            'timestamp': timestamp(second), 'sensor_flags': {'sds011': 'ok', 'sgp40': 'ok', 'scd40': 'ok'},
            **changes,
        }

    def features(self, readings, as_of=2):
        return extract_features(self.event, iter(readings), as_of=timestamp(as_of))

    def test_all_features_use_extremes_and_median_baseline_per_sensor(self):
        readings = [
            self.reading(-31, voc_raw=500, co2=400, scd40_sample_at=timestamp(-31)),
            self.reading(-5, pm25=99, pm10=999, voc_raw=1500, co2=500, temperature=-2,
                         humidity=50, scd40_sample_at=timestamp(-6)),
            self.reading(-1, voc_raw=2000, humidity=45, scd40_sample_at=timestamp(-2)),
            self.reading(0, pm25=20, pm10=40, voc_raw=2800, co2=640, temperature=1,
                         humidity=52, scd40_sample_at=timestamp(0)),
            self.reading(0.5, pm25=25, pm10=60, co2=640, temperature=1, humidity=52,
                         scd40_sample_at=timestamp(0)),
            self.reading(2, pm25=40, pm10=50, voc_raw=2300, co2=680, temperature=3,
                         humidity=44, scd40_sample_at=timestamp(1.5)),
        ]
        snapshot = self.features(readings)
        self.assertEqual(snapshot, {'as_of': timestamp(2), 'values': {
            'pm25_peak': 40.0, 'pm25_delta': 30.0, 'pm25_slope': 10.0,
            'pm10_peak': 60.0, 'pm25_pm10_ratio': 40 / 60, 'voc_raw_delta': 800.0,
            'co2_delta': 230.0, 'temperature_delta': 5.0, 'humidity_delta': 4.5,
            'duration_s': 2.0, 'valid_sample_ratio': 1.0,
        }})
        self.assertEqual(self.features(reversed(readings)), snapshot)

    def test_pm25_delta_uses_last_value_and_regression_uses_measured_times(self):
        values = self.features([
            self.reading(0, pm25=10), self.reading(0.5, pm25=25), self.reading(2, pm25=15),
        ])['values']
        self.assertEqual(values['pm25_peak'], 25.0)
        self.assertEqual(values['pm25_delta'], 5.0)
        self.assertAlmostEqual(values['pm25_slope'], 5 / 13)
        delayed = self.features([
            self.reading(2, pm25=15),
            self.reading(1, pm25=50, received_at=timestamp(3)),
        ], as_of=3)['values']
        self.assertEqual(delayed['pm25_delta'], 5.0)

    def test_median_uses_full_300_seconds_and_scd40_sample_is_counted_once(self):
        readings = [self.reading(-300, voc_raw=25000, co2=600, scd40_sample_at=timestamp(-300)),
                    self.reading(-100, voc_raw=25000, co2=600, scd40_sample_at=timestamp(-100))]
        readings.extend(self.reading(i, voc_raw=24000, co2=900, scd40_sample_at=timestamp(-30))
                        for i in range(-30, 0))
        readings.extend([self.reading(0, voc_raw=23000, co2=1000, scd40_sample_at=timestamp(0)),
                         self.reading(2, voc_raw=24900, co2=650, scd40_sample_at=timestamp(2))])
        values = self.features(readings)['values']
        self.assertEqual(values['voc_raw_delta'], -1000)
        self.assertEqual(values['co2_delta'], 400)

    def test_guard_ignores_failures_received_after_cutoff_and_in_other_rooms(self):
        readings = [self.reading(-2, voc_raw=25000), self.reading(0, pm25=20, voc_raw=24000)]
        expected = self.features(readings)
        failure = self.reading(-1, sensor_flags={'scd40': 'error'}, received_at=timestamp(3))
        self.assertEqual(self.features([*readings, failure]), expected)
        failure['received_at'] = timestamp(1)
        self.assertEqual(self.features([*readings, failure]), expected)
        failure.pop('received_at')
        failure['room_id'] = 'R02'
        self.assertEqual(self.features([*readings, failure]), expected)

    def test_jittered_slots_keep_coverage_and_exclude_future_readings(self):
        readings = [self.reading(0, pm25=20)]
        readings.extend(self.reading(i - 0.003 if i % 2 else i + 0.003, pm25=20)
                        for i in range(1, 20))
        values = self.features(readings, as_of=19.997)['values']
        self.assertEqual(values['valid_sample_ratio'], 20 / 21)
        self.assertEqual(self.features([*readings, self.reading(20, pm25=999)],
                                       as_of=19.997)['values'], values)

    def test_later_measurements_and_late_arrival_cannot_change_snapshot(self):
        readings = [self.reading(-2, voc_raw=1000), self.reading(0, pm25=30, voc_raw=1200),
                    self.reading(2, pm25=40)]
        expected = self.features(readings)
        for value in (30, 999):
            with self.subTest(value=value):
                self.assertEqual(self.features([
                    *readings,
                    self.reading(2.001, pm25=value, voc_raw=value),
                    self.reading(1, pm25=value, voc_raw=value, received_at=timestamp(2.001)),
                    self.reading(-1, voc_raw=value, received_at=timestamp(2.001)),
                    self.reading(3, scd40_sample_at=timestamp(1), co2=value),
                ]), expected)
        closed = replace(self.event, end_at=timestamp(10))
        self.assertEqual(extract_features(closed, readings, as_of=timestamp(2)), expected)

    def test_baseline_excludes_measurements_unavailable_before_start(self):
        readings = [
            self.reading(-30, voc_raw=1000, co2=500, scd40_sample_at=timestamp(-30)),
            self.reading(-1, voc_raw=3000, co2=700, scd40_sample_at=timestamp(-1), received_at=timestamp(0)),
            self.reading(0, voc_raw=1400, co2=700, scd40_sample_at=timestamp(-1)),
        ]
        values = self.features(readings)['values']
        self.assertEqual(values['voc_raw_delta'], 400.0)
        self.assertIsNone(values['co2_delta'])
        readings.append(self.reading(2, co2=600, scd40_sample_at=timestamp(2)))
        self.assertEqual(self.features(readings)['values']['co2_delta'], 100.0)

    def test_scd40_delta_uses_sample_time_instead_of_packet_time(self):
        readings = [
            self.reading(-2, co2=500, scd40_sample_at=timestamp(-2)),
            self.reading(0, co2=550, scd40_sample_at=timestamp(0)),
            self.reading(1, co2=600, scd40_sample_at=timestamp(1)),
            self.reading(2, co2=550, scd40_sample_at=timestamp(0)),
        ]
        self.assertEqual(self.features(readings)['values']['co2_delta'], 100.0)

    def test_absent_invalid_and_cross_node_measurements(self):
        readings = [
            self.reading(-301, voc_raw=1000),
            self.reading(-2, co2=500, scd40_sample_at=timestamp(-301)),
            self.reading(0, pm25=0, pm10=0, voc_raw=1200, co2=400, scd40_sample_at=timestamp(0)),
            self.reading(1, pm25=True, pm10=float('inf'), voc_raw='1500', co2=900, scd40_sample_at=timestamp(2)),
            self.reading(1.1, pm25=99, sensor_flags={'sds011': 'stale'}),
            self.reading(1.2, pm25=99, node_id='N02'),
            self.reading(1.3, pm25=99, room_id='R02'),
            self.reading(1.4, pm25=99, home_id='H02'),
            self.reading(1.5, pm25=99, timestamp=None, time_synced=False),
        ]
        values = self.features(readings)['values']
        self.assertEqual(values['pm25_peak'], 0.0)
        self.assertEqual(values['pm25_delta'], -10.0)
        self.assertEqual(values['pm10_peak'], 0.0)
        self.assertEqual(values['valid_sample_ratio'], 1 / 3)
        for key in ('pm25_pm10_ratio', 'pm25_slope', 'voc_raw_delta', 'co2_delta',
                    'humidity_delta', 'temperature_delta'):
            self.assertIsNone(values[key])

    def test_coverage_and_as_of_boundaries_use_fractional_event_start(self):
        event = replace(self.event, start_at=timestamp(0.25), end_at=timestamp(2.25))
        readings = [self.reading(0.249, pm25=100), self.reading(0.25, pm25=20),
                    self.reading(1.249, pm25=25), self.reading(1.25, pm25=None),
                    self.reading(2.25, pm25=30), self.reading(2.251, pm25=100)]
        values = extract_features(event, readings, as_of=timestamp(2.25))['values']
        self.assertEqual(values['valid_sample_ratio'], 1.0)
        self.assertEqual(values['duration_s'], 2.0)
        self.assertEqual(values['pm25_peak'], 30.0)
        self.assertEqual(extract_features(event, readings, as_of=timestamp(0.25))['values']['valid_sample_ratio'], 1.0)
        for second in (0.249, 2.251):
            with self.subTest(second=second), self.assertRaises(ValueError):
                extract_features(event, readings, as_of=timestamp(second))

    def test_no_readings_and_all_invalid_readings_have_distinct_coverage(self):
        self.assertIsNone(self.features([])['values']['valid_sample_ratio'])
        values = self.features([self.reading(0, pm25=None)])['values']
        self.assertEqual(values['valid_sample_ratio'], 0.0)
        self.assertIsNone(values['pm25_peak'])
        self.assertIsNone(values['pm25_delta'])

    def test_two_pm25_values_at_same_time_have_no_regression_slope(self):
        values = self.features([self.reading(0, pm25=2), self.reading(0, pm25=3)])['values']
        self.assertEqual(values['pm25_peak'], 3.0)
        self.assertIsNone(values['pm25_slope'])
        self.assertEqual(values['valid_sample_ratio'], 1 / 3)

    def test_cli_snapshot_and_patch_payload_match_v1_schema(self):
        with patch('sys.argv', ['replay', '--features']), redirect_stdout(io.StringIO()) as stdout:
            main()
        first, final = map(json.loads, stdout.getvalue().splitlines())
        schema = json.loads(SCHEMA.read_text(encoding='utf-8'))
        validator = Draft202012Validator({**schema, '$ref': '#/$defs/featureSnapshot'})
        for snapshot in (first, final, self.features([self.reading(1)])):
            validator.validate(snapshot)
        self.assertEqual(first['as_of'], '2026-11-26T01:04:02.000Z')
        self.assertEqual(first['values']['duration_s'], 2.0)
        self.assertEqual(first['values']['pm25_delta'], 75.0)
        self.assertEqual(final['as_of'], '2026-11-26T01:04:21.000Z')
        self.assertEqual(final['values']['duration_s'], 21.0)
        self.assertEqual(final['values']['pm25_delta'], 0.0)

        closed = replace(self.event, end_at=timestamp(2))
        payload = {**closed.patch_payload(), 'features': self.features([self.reading(2, pm25=40)])}
        Draft202012Validator({**schema, '$ref': '#/$defs/eventPatch'}).validate(payload)


if __name__ == '__main__':
    unittest.main()

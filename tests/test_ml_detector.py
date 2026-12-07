import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from ml.detector import PM25Detector
from ml.readings import load_fixture
from ml.replay import main, replay_readings

START = datetime(2026, 11, 26, 1, tzinfo=UTC)


def timestamp(second: int) -> str:
    return (START + timedelta(seconds=second)).isoformat().replace('+00:00', 'Z')


class MLDetectorTest(unittest.TestCase):
    def setUp(self):
        self.detector = PM25Detector()
        self.template = load_fixture().by_node['N01'][0]

    def process(self, second, pm25, **changes):
        reading = {**self.template, 'seq': second, 'uptime_ms': second * 1000,
                   'timestamp': timestamp(second), 'pm25': pm25, **changes}
        return self.detector.process(reading)

    def test_replay_cli_keeps_raw_readings_and_reports_one_event(self):
        with patch('sys.argv', ['replay']), redirect_stdout(io.StringIO()) as stdout:
            main()
        readings = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(readings, list(replay_readings()))
        self.assertEqual(len(readings), 72)

        with patch('sys.argv', ['replay', '--detect']), redirect_stdout(io.StringIO()) as stdout:
            main()
        events = [json.loads(line) for line in stdout.getvalue().splitlines()]
        ongoing = {
            'home_id': 'demo', 'room_id': 'R01', 'node_id': 'demo-spike',
            'start_at': '2026-11-26T01:00:48.000Z', 'detected_at': '2026-11-26T01:00:50.000Z',
            'baseline_pm25': 5.0, 'end_at': None, 'status': 'ongoing',
        }
        self.assertEqual(events, [ongoing, {
            **ongoing, 'end_at': '2026-11-26T01:01:09.000Z', 'status': 'closed',
        }])

    def test_interleaved_nodes_keep_their_own_baselines_and_clocks(self):
        self.assertIsNone(self.process(0, 5))
        self.assertIsNone(self.process(10, 100, node_id='N02'))
        self.assertIsNone(self.process(1, 80))
        self.assertIsNone(self.process(11, 80, node_id='N02'))
        self.assertIsNone(self.process(2, 80))
        self.assertIsNone(self.process(12, 80, node_id='N02'))
        event = self.process(3, 80)
        self.assertEqual(event.node_id, 'N01')
        self.assertEqual(event.baseline_pm25, 5)
        self.assertIsNone(self.process(13, 80, node_id='N02'))

    def test_unusable_pm_does_not_initialize_baseline_or_count_towards_transitions(self):
        self.assertIsNone(self.process(0, None))
        self.assertIsNone(self.process(1, 80, timestamp=None, time_synced=False))
        self.assertIsNone(self.process(2, 5))
        self.assertIsNone(self.process(3, 80))
        self.assertIsNone(self.process(4, 80, sensor_flags={**self.template['sensor_flags'], 'sds011': 'stale'}))
        for second, value in enumerate((None, float('nan'), float('inf'), -1, True, '80', 10**400), start=5):
            with self.subTest(value=value):
                self.assertIsNone(self.process(second, value))
        self.assertIsNone(self.process(12, 80))
        ongoing = self.process(13, 80)
        self.assertEqual(ongoing.baseline_pm25, 5)
        self.assertEqual(ongoing.start_at, '2026-11-26T01:00:03.000Z')
        for second in range(14, 23):
            self.assertIsNone(self.process(second, 5))
        self.assertIsNone(self.process(23, None))
        closed = self.process(24, 0)
        self.assertEqual(closed.end_at, '2026-11-26T01:00:24.000Z')
        self.assertIsNone(ongoing.end_at)

    def test_late_or_equal_timestamp_does_not_rewind_state(self):
        self.assertIsNone(self.process(0, 5))
        self.assertIsNone(self.process(1, 80))
        self.assertIsNone(self.process(4, None))
        self.assertIsNone(self.process(2, 80))
        self.assertIsNone(self.process(4, 80, timestamp='2026-11-26T01:00:04.000Z'))
        self.assertIsNone(self.process(5, 80))
        event = self.process(6, 80)
        self.assertEqual(event.start_at, '2026-11-26T01:00:01.000Z')
        self.assertEqual(event.detected_at, '2026-11-26T01:00:06.000Z')
        for second in range(7, 16):
            self.assertIsNone(self.process(second, 5))
        self.assertIsNone(self.process(14, 80))
        self.assertIsNone(self.process(15, 5))
        self.assertEqual(self.process(16, 5).end_at, '2026-11-26T01:00:16.000Z')

    def test_thresholds_are_strict_and_samples_in_hysteresis_reset_counts(self):
        self.assertIsNone(self.process(0, 0))
        for second in range(1, 4):
            self.assertIsNone(self.process(second, 15))
        self.assertIsNone(self.process(4, 80))
        self.assertIsNone(self.process(5, 80))
        self.assertIsNone(self.process(6, 5))
        self.assertIsNone(self.process(7, 80))
        self.assertIsNone(self.process(8, 80))
        event = self.process(9, 80)
        self.assertEqual(event.start_at, '2026-11-26T01:00:07.000Z')
        expected_baseline = 0.98 * (15 * (1 - 0.98**3)) + 0.02 * 5
        self.assertAlmostEqual(event.baseline_pm25, expected_baseline)
        for second in range(10, 19):
            self.assertIsNone(self.process(second, 0))
        self.assertIsNone(self.process(19, event.baseline_pm25 + 5))
        for second in range(20, 29):
            self.assertIsNone(self.process(second, 0))
        self.assertEqual(self.process(29, 0).end_at, '2026-11-26T01:00:29.000Z')

    def test_gap_closes_at_last_valid_sample_and_reinitializes_baseline(self):
        for second, pm25 in enumerate((5, 80, 80)):
            self.assertIsNone(self.process(second, pm25))
        ongoing = self.process(3, 80)
        self.assertEqual(ongoing.status, 'ongoing')
        self.assertIsNone(self.process(33, 80))
        self.assertIsNone(self.process(60, None))
        closed = self.process(64, 100)
        self.assertEqual(closed.end_at, '2026-11-26T01:00:33.000Z')
        self.assertEqual(closed.start_at, ongoing.start_at)
        for second in range(65, 68):
            self.assertIsNone(self.process(second, 100))

    def test_malformed_synced_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            self.detector.process({**self.template, 'timestamp': '2026-02-30T01:00:00Z'})
        self.assertIsNone(self.process(0, 5))


if __name__ == '__main__':
    unittest.main()

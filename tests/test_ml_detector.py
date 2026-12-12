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

    def warm(self, pm25=5, node_id='N01'):
        for second in range(-30, 0):
            self.assertIsNone(self.process(second, pm25, node_id=node_id))

    def test_replay_cli_keeps_raw_readings_and_reports_one_event(self):
        with patch('sys.argv', ['replay']), redirect_stdout(io.StringIO()) as stdout:
            main()
        readings = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(readings, list(replay_readings()))
        self.assertEqual(len(readings), 312)

        with patch('sys.argv', ['replay', '--detect']), redirect_stdout(io.StringIO()) as stdout:
            main()
        events = [json.loads(line) for line in stdout.getvalue().splitlines()]
        ongoing = {
            'home_id': 'demo', 'room_id': 'R01', 'node_id': 'demo-spike',
            'start_at': '2026-11-26T01:04:00.000Z', 'detected_at': '2026-11-26T01:04:02.000Z',
            'baseline_pm25': 5.0, 'end_at': None, 'status': 'ongoing', 'trigger': 'pm25',
        }
        self.assertEqual(events, [ongoing, {
            **ongoing, 'end_at': '2026-11-26T01:04:21.000Z', 'status': 'closed',
        }])

    def test_interleaved_nodes_keep_their_own_baselines_and_clocks(self):
        self.warm()
        self.warm(100, 'N02')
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
        self.warm()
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
        self.warm()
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
        self.warm(0)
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
        self.assertEqual(event.baseline_pm25, 0)
        for second in range(10, 19):
            self.assertIsNone(self.process(second, 0))
        self.assertIsNone(self.process(19, event.baseline_pm25 + 5))
        for second in range(20, 29):
            self.assertIsNone(self.process(second, 0))
        self.assertEqual(self.process(29, 0).end_at, '2026-11-26T01:00:29.000Z')

    def test_gap_closes_at_last_valid_sample_and_reinitializes_baseline(self):
        self.warm()
        for second, pm25 in enumerate((5, 80, 80)):
            self.assertIsNone(self.process(second, pm25))
        ongoing = self.process(3, 80)
        self.assertEqual(ongoing.status, 'ongoing')
        self.assertIsNone(self.process(33, 80))
        closed = self.process(64, 100)
        self.assertEqual(closed.end_at, '2026-11-26T01:00:33.000Z')
        self.assertEqual(closed.start_at, ongoing.start_at)
        for second in range(65, 68):
            self.assertIsNone(self.process(second, 100))

    def test_warmup_prevents_first_spike_from_opening_an_event(self):
        for second in range(30):
            self.assertIsNone(self.process(second, 80))
        self.assertIsNone(self.process(30, 80))

    def test_timeout_closes_and_relearns_baseline(self):
        self.warm()
        for second in range(1801):
            event = self.process(second, 80)
            if second == 2:
                self.assertEqual(event.status, 'ongoing')
            elif second == 1800:
                self.assertEqual(event.end_at, '2026-11-26T01:30:00.000Z')
            else:
                self.assertIsNone(event)
        for second in range(1801, 1840):
            self.assertIsNone(self.process(second, 80))

    def test_co2_uses_new_samples_and_can_trigger_with_flat_pm(self):
        for second in range(30):
            self.assertIsNone(self.process(second, 10, co2=600,
                scd40_sample_at=timestamp(second // 5 * 5)))
        for second in range(30, 40):
            self.assertIsNone(self.process(second, 10, co2=800,
                scd40_sample_at=timestamp(second // 5 * 5)))
        event = self.process(40, 10, co2=800, scd40_sample_at=timestamp(40))
        self.assertEqual(event.trigger, 'co2')
        self.assertEqual(event.start_at, '2026-11-26T01:00:30.000Z')
        self.assertEqual(event.detected_at, '2026-11-26T01:00:40.000Z')

    def test_voc_trigger_stays_disabled(self):
        for second in range(60):
            self.assertIsNone(self.process(second, 10, voc_raw=25000 if second < 30 else 24000))

    def test_malformed_synced_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            self.detector.process({**self.template, 'timestamp': '2026-02-30T01:00:00Z'})
        self.assertIsNone(self.process(0, 5))


if __name__ == '__main__':
    unittest.main()

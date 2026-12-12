import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ml.readings import (
    DEFAULT_INPUT,
    MEASUREMENT_FIELDS,
    Scd40Guard,
    clean_readings,
    format_timestamp,
    load_fixture,
    main,
    usable_measurement,
)


class MLReadingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(DEFAULT_INPUT.read_text(encoding='utf-8'))

    def packet(self, **changes):
        packet = deepcopy(self.fixture['valid'])
        packet.update(changes)
        return packet

    def test_voc_invalid_sentinel_filter_keeps_raw_measurements(self):
        for raw, expected in ((64999, 64999.0), (65000, None), (65535, None)):
            packet = self.packet(voc_raw=raw)
            self.assertEqual(usable_measurement(packet, 'voc_raw'), expected)
            self.assertEqual(packet['voc_raw'], raw)

    def test_scd40_guard_recovers_at_60_seconds_and_is_per_node(self):
        guard = Scd40Guard()
        start = datetime(2026, 11, 26, tzinfo=UTC)
        def sample(second, **changes):
            return self.packet(timestamp=format_timestamp(start + timedelta(seconds=second)), **changes)
        failed = sample(0, sensor_flags={'sds011': 'ok', 'sgp40': 'ok', 'scd40': 'error'})
        self.assertEqual(guard.apply(failed)['sensor_flags']['sgp40'], 'error')
        recovering = sample(59)
        self.assertEqual(guard.apply(recovering)['sensor_flags']['scd40'], 'error')
        self.assertEqual(recovering['sensor_flags']['scd40'], 'ok')
        self.assertEqual(guard.apply(sample(59, node_id='N02'))['sensor_flags']['sgp40'], 'ok')
        self.assertEqual(guard.apply(sample(60))['sensor_flags']['scd40'], 'ok')

    def test_shared_fixture_counts_and_missing_measurements(self):
        result = load_fixture()
        self.assertEqual(result.summary, {
            'total_readings': 5, 'valid_readings': 3, 'duplicates': 1,
            'without_timestamp': 1, 'skipped_status': 2,
            'conflicting_duplicates': 0, 'nodes': {'N01': 3},
        })
        self.assertEqual(result.by_node['N01'], [
            self.fixture['valid'], self.fixture['sensor_unavailable'],
            self.fixture['reboot'],
        ])
        unavailable = result.by_node['N01'][1]
        self.assertNotIn('nox_raw', MEASUREMENT_FIELDS)
        self.assertNotIn('nox_raw', unavailable)
        self.assertIn('sgp40', unavailable['sensor_flags'])
        self.assertTrue(all(unavailable[name] is None for name in MEASUREMENT_FIELDS))
        self.assertIsNone(unavailable['scd40_sample_at'])

    def test_interleaved_nodes_reboot_and_timestamp_order(self):
        packets = [
            self.packet(node_id='N02', timestamp='2026-11-26T01:00:00.100Z'),
            self.packet(boot_id='B002', seq=0, timestamp='2026-11-26T01:00:00.100Z'),
            self.packet(seq=121, timestamp='2026-11-26T01:00:00.100Z'),
            self.packet(timestamp='2026-11-26T01:00:00Z'),
            self.packet(seq=119, timestamp='2026-11-26T00:59:59.999Z'),
            self.packet(node_id='N02', seq=119, timestamp='2026-11-26T01:00:00Z'),
        ]
        result = clean_readings(packets)
        self.assertEqual(result.summary['valid_readings'], 6)
        self.assertEqual(result.duplicates, 0)
        self.assertEqual([(row['boot_id'], row['seq']) for row in result.by_node['N01']],
                         [('B001', 119), ('B001', 120), ('B001', 121), ('B002', 0)])
        for rows in result.by_node.values():
            times = [datetime.fromisoformat(row['timestamp']) for row in rows]
            self.assertEqual(times, sorted(times))

    def test_same_sequence_across_boots_is_not_duplicate(self):
        result = clean_readings([self.packet(), self.packet(boot_id='B002')])
        self.assertEqual(result.summary['valid_readings'], 2)
        self.assertEqual(result.duplicates, 0)

    def test_equal_second_and_millisecond_timestamps_use_boot_and_sequence(self):
        result = clean_readings([
            self.packet(seq=121, timestamp='2026-11-26T01:00:00Z'),
            self.packet(seq=120, timestamp='2026-11-26T01:00:00.000Z'),
        ])
        self.assertEqual([row['seq'] for row in result.by_node['N01']], [120, 121])

    def test_conflict_keeps_first_before_sorting_and_does_not_change_input(self):
        first = self.packet(timestamp='2026-11-26T01:00:02Z')
        duplicate = self.packet(home_id='H02', pm25=99)
        original = deepcopy([first, duplicate])
        result = clean_readings([first, duplicate])
        self.assertEqual(result.by_node['N01'], [first])
        self.assertEqual(result.duplicates, 1)
        self.assertEqual(result.conflicts, [{
            'key': {'node_id': 'N01', 'boot_id': 'B001', 'seq': 120},
            'kept': first, 'discarded': duplicate,
        }])
        result.by_node['N01'][0]['sensor_flags']['sds011'] = 'error'
        self.assertEqual([first, duplicate], original)

    def test_unsynced_not_backfilled_from_received_time_or_later_delivery(self):
        unsynced = self.packet(timestamp=None, scd40_sample_at=None, time_synced=False,
                               received_at='2026-11-26T01:00:30Z')
        result = clean_readings([unsynced, deepcopy(unsynced), self.packet()])
        self.assertEqual(result.by_node, {})
        self.assertEqual(result.without_timestamp, 1)
        self.assertEqual(result.duplicates, 2)
        self.assertEqual(len(result.conflicts), 1)

    def test_omitted_values_become_null_and_real_zero_is_preserved(self):
        packet = self.packet(pm25=0, pm10=0)
        del packet['co2']
        del packet['timestamp']
        self.assertEqual(clean_readings([packet]).without_timestamp, 1)
        packet['timestamp'] = '2026-11-26T01:00:00Z'
        result = clean_readings([packet])
        row = result.by_node['N01'][0]
        self.assertIsNone(row['co2'])
        self.assertEqual(row['pm25'], 0)
        self.assertEqual(row['pm10'], 0)
        self.assertNotIn('co2', packet)

    def test_invalid_timestamp_and_sync_state_fail_explicitly(self):
        for timestamp in ('', '2026-11-26', '2026-11-26T01:00:00+00:00',
                          '2026-02-30T01:00:00Z', '2026-11-26T01:00:00.1Z',
                          1795654800, True):
            with self.subTest(timestamp=timestamp), self.assertRaises(ValueError):
                clean_readings([self.packet(timestamp=timestamp)])
        with self.assertRaises(ValueError):
            clean_readings([self.packet(time_synced=False)])

    def test_invalid_sample_key_fails_explicitly(self):
        for changes in ({'node_id': ''}, {'node_id': None}, {'boot_id': 'bad/id'},
                        {'seq': True}, {'seq': -1}, {'seq': '120'}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                clean_readings([self.packet(**changes)])

    def test_empty_readings(self):
        result = clean_readings([])
        self.assertEqual(result.by_node, {})
        self.assertEqual(result.summary['total_readings'], 0)
        self.assertEqual(result.summary['valid_readings'], 0)

    def test_cli_writes_grouped_json_and_counts(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'nested/readings.json'
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                self.assertEqual(main(['--output', str(output)]), 0)
            data = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(json.loads(stdout.getvalue()), data['summary'])
            self.assertEqual(data['summary']['valid_readings'], 3)
            self.assertIsNone(data['by_node']['N01'][1]['pm25'])
            self.assertEqual(data['conflicts'], [])

    def test_cli_reports_input_errors_and_prevents_fixture_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'invalid.json'
            path.write_text('[]', encoding='utf-8')
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(['--input', str(path)])
            self.assertEqual(error.exception.code, 1)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(['--input', str(path), '--output', str(path)])
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(path.read_text(encoding='utf-8'), '[]')


if __name__ == '__main__':
    unittest.main()

import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from server import Store


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.s = Store(':memory:')

    def tearDown(self):
        self.s.db.close()

    def packet(self, i, pm=5):
        return dict(home_id='h', node_id='n', room_id='r', boot_id='b', seq=i, ts=1000+i, pm25=pm)

    def test_event_and_qos_deduplication(self):
        for i in range(100):
            self.s.ingest(self.packet(i, 80 if 30 <= i < 60 else 5))
        self.assertTrue(self.s.ingest(self.packet(0))['duplicate'])
        self.assertEqual(len(self.s.query('samples')), 100)
        e = self.s.query('events')
        self.assertEqual(len(e), 1)
        self.assertIsNotNone(e[0]['end'])
        self.assertEqual(e[0]['source'], 'unknown')

    def test_unsynced_and_nonfinite_rejected(self):
        for ts in (None, float('nan'), float('inf'), True, False, '1001', 0, -1, 2**63, 10**400):
            with self.subTest(ts=ts):
                p = self.packet(1); p['ts'] = ts
                with self.assertRaises(ValueError): self.s.ingest(p)
        self.assertEqual(self.s.query('samples'), [])

    def test_invalid_sequence_rejected(self):
        for seq in (True, -1, '1', 2**63, 10**400):
            with self.subTest(seq=seq):
                p = self.packet(1); p['seq'] = seq
                with self.assertRaises(ValueError): self.s.ingest(p)
        self.assertEqual(self.s.query('samples'), [])

    def test_invalid_sensor_values_rejected(self):
        for value in (True, None, '5', float('nan'), float('inf'), 10**400):
            with self.subTest(value=value):
                with self.assertRaises(ValueError): self.s.ingest(self.packet(1, value))
        self.assertEqual(self.s.query('samples'), [])

    def test_invalid_labels_rejected(self):
        for changes in ({'home_id': ''}, {'home_id': 'h' * 65}, {'start': True},
                        {'start': '1000'}, {'start': -1}, {'end': None}, {'end': 2**63},
                        {'details': []}, {'details': None}):
            with self.subTest(changes=changes):
                p = dict(home_id='h', source='incense', start=1000, end=1100)
                p.update(changes)
                with self.assertRaises(ValueError): self.s.label(p)
        self.assertEqual(self.s.query('labels'), [])

    def test_boot_id_and_labels(self):
        self.s.ingest(self.packet(1))
        p = self.packet(1); p['boot_id'] = 'new'
        self.s.ingest(p)
        self.assertEqual(len(self.s.query('samples')), 2)
        self.s.label(dict(home_id='h', source='incense', start=1000, end=1100))
        self.assertEqual(len(self.s.query('labels', home='h')), 1)
        with self.assertRaises(ValueError):
            self.s.label(dict(home_id='h', source='incense', start=1100, end=1000))


if __name__ == '__main__': unittest.main()

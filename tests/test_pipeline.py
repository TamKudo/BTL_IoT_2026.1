import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from server import Store


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.s = Store(':memory:')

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
        for ts in (None, float('nan'), float('inf')):
            p = self.packet(1); p['ts'] = ts
            with self.assertRaises(ValueError): self.s.ingest(p)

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

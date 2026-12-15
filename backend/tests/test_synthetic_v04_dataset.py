"""Independent reproducibility and contract checks for the v0.4 simulation."""
import io
import json
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr
from hashlib import sha256
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from backend.app.core.db import parse_utc
from backend.scripts.build_synthetic_v04_dataset import (
    PROFILES,
    SEED,
    generate_dataset,
    main,
)
from ml.dataset import load_export


class SyntheticV04Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.directory = cls.root / 'v04'
        cls.manifest = generate_dataset(cls.directory, days=(1, 2, 3, 4), slots=((14, 0),))
        cls.loaded, cls.readings, cls.labels = load_export(cls.directory)

    def test_balanced_sources_strong_weak_and_class_independent_duration(self):
        self.assertEqual(self.loaded['dataset_version'], 'synthetic-h01-v0.4')
        self.assertEqual(Counter(row['source_label'] for row in self.labels),
                         dict.fromkeys(['background', *PROFILES], 4))
        self.assertEqual(self.loaded['simulation']['seed'], SEED)
        for counts in self.loaded['simulation']['source_strength_counts'].values():
            self.assertEqual(counts, {'strong': 3, 'weak': 1})
        for row in self.labels:
            duration = (parse_utc(row['end_at']) - parse_utc(row['start_at'])).total_seconds()
            self.assertTrue(duration == 120 if row['source_label'] == 'background' else 180 <= duration <= 300)
            self.assertIsNone(row['details'])
        for first, second in zip(self.labels, self.labels[1:]):
            self.assertLessEqual(first['end_at'], second['start_at'])

    def test_schema_nulls_sample_cadence_and_no_label_in_sensor_input(self):
        schema_path = Path(__file__).resolve().parents[2] / 'contracts/v1.schema.json'
        schema = json.loads(schema_path.read_bytes())
        for name, rows in [('reading', self.readings[::200]), ('label', self.labels)]:
            validator = Draft202012Validator({**schema, '$ref': f'#/$defs/{name}'}, format_checker=FormatChecker())
            for row in rows:
                validator.validate(row)
        warmup = stale = 0
        repeats = 0
        previous = None
        for row in self.readings:
            self.assertNotIn('source_label', row)
            self.assertNotIn('context', row)
            self.assertGreaterEqual(row['pm10'], row['pm25'])
            self.assertLessEqual(row['timestamp'], row['received_at'])
            if previous:
                self.assertLess(previous['timestamp'], row['timestamp'])
                repeats += row['scd40_sample_at'] is not None and row['scd40_sample_at'] == previous['scd40_sample_at']
            flag = row['sensor_flags']['scd40']
            warmup += flag == 'warming_up'
            stale += flag == 'stale'
            if flag != 'ok':
                self.assertTrue(all(row[k] is None for k in ('co2', 'temperature', 'humidity', 'scd40_sample_at')))
            else:
                self.assertLessEqual(row['scd40_sample_at'], row['timestamp'])
            if row['sensor_flags']['sgp40'] != 'ok':
                self.assertIsNone(row['voc_raw'])
            previous = row
        self.assertEqual(warmup, 4 * 9)
        self.assertGreater(stale, 0)
        self.assertGreater(repeats, len(self.readings) // 2)

    def test_manifest_hashes_counts_and_generator_provenance(self):
        for name, info in self.loaded['files'].items():
            data = (self.directory / info['path']).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), info['sha256'])
            self.assertEqual(info['count'], len(self.readings if name == 'readings' else self.labels))
        source = Path(self.loaded['simulation']['source_script'])
        self.assertEqual(sha256(source.read_bytes()).hexdigest(), self.loaded['simulation']['source_sha256'])
        self.assertEqual(self.loaded['readings_quality']['sensor_ok_counts'],
                         {name: sum(row['sensor_flags'][name] == 'ok' for row in self.readings)
                          for name in ('sds011', 'sgp40', 'scd40')})

    def test_same_seed_reproduces_every_byte(self):
        other = self.root / 'second'
        generate_dataset(other, days=(1, 2, 3, 4), slots=((14, 0),))
        for name in ('readings.jsonl', 'labels.json', 'manifest.json'):
            self.assertEqual((self.directory / name).read_bytes(), (other / name).read_bytes())

    def test_existing_or_partial_exports_are_never_replaced(self):
        original = (self.directory / 'manifest.json').read_bytes()
        with self.assertRaises(FileExistsError):
            generate_dataset(self.directory)
        self.assertEqual(original, (self.directory / 'manifest.json').read_bytes())
        partial = self.root / 'partial'
        partial.mkdir()
        (partial / 'labels.json').write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            generate_dataset(partial)
        self.assertEqual((partial / 'labels.json').read_bytes(), b'keep')
        self.assertFalse((partial / 'readings.jsonl').exists())

    def test_invalid_configuration_and_missing_cli_output_fail_cleanly(self):
        for config in ({'days': ()}, {'slots': ()}):
            with self.assertRaises(ValueError):
                generate_dataset(self.root / 'empty', **config)
        self.assertFalse((self.root / 'empty').exists())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main([])


if __name__ == '__main__':
    unittest.main()

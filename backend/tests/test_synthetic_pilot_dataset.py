"""Tests for the supplied simulated v0.3 generator, not real sensor data."""

import io
import json
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator, FormatChecker

from backend.scripts.build_synthetic_pilot_dataset import (
    CLASSES,
    generate_dataset,
    main,
)
from ml.dataset import load_export

SCHEMA_PATH = Path(__file__).resolve().parents[2] / 'contracts' / 'v1.schema.json'


class TestSyntheticPilotDataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        cls.directory = cls.root / 'v03'
        cls.manifest = generate_dataset(cls.directory)
        cls.loaded_manifest, cls.readings, cls.labels = load_export(cls.directory)

    def test_full_export_schema_hashes_and_label_coverage(self):
        self.assertEqual(self.manifest, self.loaded_manifest)
        self.assertEqual(self.manifest['dataset_version'], 'synthetic-h01-v0.3')
        self.assertEqual(len(self.readings), 73698)
        self.assertEqual(len(self.labels), 144)
        self.assertEqual(Counter(row['source_label'] for row in self.labels),
                         dict.fromkeys(['background', *CLASSES], 18))
        self.assertEqual({path.name for path in self.directory.iterdir()},
                         {'readings.jsonl', 'labels.json', 'manifest.json'})
        for name, info in self.manifest['files'].items():
            self.assertEqual(sha256((self.directory / info['path']).read_bytes()).hexdigest(), info['sha256'])
            self.assertEqual(info['count'], len(self.readings if name == 'readings' else self.labels))
        self.assertTrue(all(row['details'] is None and row['label_quality'] == 'confirmed'
                            for row in self.labels))
        schema = json.loads(SCHEMA_PATH.read_bytes())
        for definition, records in [('reading', self.readings[::500]), ('label', self.labels)]:
            validator = Draft202012Validator(
                {**schema, '$ref': f'#/$defs/{definition}'}, format_checker=FormatChecker())
            for row in records:
                validator.validate(row)

    def test_dropouts_and_warmup_use_null_and_recovery_has_fresh_timestamp(self):
        flags = Counter(row['sensor_flags']['scd40'] for row in self.readings)
        self.assertEqual(flags['stale'], 527)
        self.assertEqual(flags['warming_up'], 162)
        self.assertEqual(flags['ok'], self.manifest['readings_quality']['sensor_ok_counts']['scd40'])
        for row in self.readings:
            if row['sensor_flags']['scd40'] == 'ok':
                self.assertIsNotNone(row['scd40_sample_at'])
                self.assertLessEqual(row['scd40_sample_at'], row['timestamp'])
            else:
                for key in ('co2', 'temperature', 'humidity', 'scd40_sample_at'):
                    self.assertIsNone(row[key])
            if row['sensor_flags']['sgp40'] != 'ok':
                self.assertIsNone(row['voc_raw'])
        # JSON carries null, which the loader maps to Python None.
        stale = next(row for row in self.readings if row['sensor_flags']['scd40'] == 'stale')
        self.assertIn('"scd40_sample_at":null', json.dumps(stale, separators=(',', ':')))

    def test_reproducible_bytes_without_detector_tuning(self):
        second = self.root / 'second'
        generate_dataset(second)
        for filename in ('readings.jsonl', 'labels.json', 'manifest.json'):
            self.assertEqual((self.directory / filename).read_bytes(), (second / filename).read_bytes())

    def test_existing_export_is_preserved(self):
        before = {path.name: sha256(path.read_bytes()).hexdigest() for path in self.directory.iterdir()}
        with self.assertRaises(FileExistsError):
            generate_dataset(self.directory)
        after = {path.name: sha256(path.read_bytes()).hexdigest() for path in self.directory.iterdir()}
        self.assertEqual(before, after)
        partial = self.root / 'partial'
        partial.mkdir()
        (partial / 'labels.json').write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            generate_dataset(partial)
        self.assertEqual((partial / 'labels.json').read_bytes(), b'keep')
        self.assertFalse((partial / 'readings.jsonl').exists())

    def test_cli_accepts_positional_or_out_and_rejects_missing_or_both(self):
        with patch('backend.scripts.build_synthetic_pilot_dataset.DAYS', [2]), patch(
                'backend.scripts.build_synthetic_pilot_dataset.SLOTS', [(14, 0)]):
            for suffix, arguments in [('positional', []), ('option', ['--out'])]:
                destination = self.root / suffix
                with redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(main([*arguments, str(destination)]), 0)
                summary = json.loads(stdout.getvalue())
                self.assertEqual(summary['dataset_version'], 'synthetic-h01-v0.3')
                self.assertEqual(summary['labels'], 8)
                self.assertEqual(summary['output'], str(destination))
        for arguments in ([], ['one', '--out', 'two']):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(arguments)


if __name__ == '__main__':
    unittest.main()

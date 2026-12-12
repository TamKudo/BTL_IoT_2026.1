"""Tests for backend/scripts/build_synthetic_pilot_dataset.py."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from backend.scripts.build_synthetic_pilot_dataset import (
    EMISSION_CLASSES,
    build_and_export_dataset,
)
from ml.detector import PM25Detector
from ml.features import extract_features

SCHEMA_PATH = Path(__file__).resolve().parents[2] / 'contracts' / 'v1.schema.json'


def _schema_validator(def_name: str) -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding='utf-8'))
    return Draft202012Validator({'$ref': f'#/$defs/{def_name}', '$defs': schema['$defs']}, format_checker=FormatChecker())


class TestSyntheticPilotDataset(unittest.TestCase):
    def test_build_export_matches_v1_schema_and_all_7_classes_detect_cleanly(self) -> None:
        reading_validator = _schema_validator('reading')
        label_validator = _schema_validator('label')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / 'exports' / 'syn_test'
            result = build_and_export_dataset(
                source_db=None,
                work_db=root / 'syn.db',
                out_dir=out_dir,
                dataset_version='synthetic-test-v0.1',
                days=2,
                seed=42,
            )

            manifest = result['manifest']
            ver = result['verification']
            self.assertEqual(manifest['dataset_version'], 'synthetic-test-v0.1')
            self.assertEqual(ver['detected_closed_events'], 14)
            self.assertEqual(ver['matched_single_source_events'], 14)
            self.assertEqual(ver['unmatched_events'], 0)
            self.assertEqual(ver['mixed_events'], 0)
            for cls_name in EMISSION_CLASSES:
                self.assertEqual(ver['matched_by_class'][cls_name], 2)

            labels = json.loads((out_dir / 'labels.json').read_text(encoding='utf-8'))
            self.assertEqual(len(labels), 16)  # 14 emission events + 2 background sessions
            for lbl in labels:
                label_validator.validate(lbl)
                self.assertIsNone(lbl['details'])

            readings = [
                json.loads(line)
                for line in (out_dir / 'readings.jsonl').read_text(encoding='utf-8').splitlines()
            ]
            # Validate sample readings across the file against Contract v1 schema.
            for idx in range(0, len(readings), 50):
                reading_validator.validate(readings[idx])

            # Extract features for each detected event and check physical class signatures.
            detector = PM25Detector()
            by_class: dict[str, list[dict[str, float | None]]] = {c: [] for c in EMISSION_CLASSES}
            for r in readings:
                ev = detector.process(r)
                if ev is not None and ev.status == 'closed':
                    snap = extract_features(ev, readings, as_of=ev.end_at)
                    matched = [
                        lbl['source_label']
                        for lbl in labels
                        if lbl['source_label'] != 'background'
                        and lbl['start_at'] < ev.end_at
                        and lbl['end_at'] > ev.start_at
                    ]
                    self.assertEqual(len(matched), 1)
                    by_class[matched[0]].append(snap['values'])

            # Physically meaningful separation checks across classes:
            incense_ratio = sum(v['pm25_pm10_ratio'] for v in by_class['incense']) / 2
            outdoor_ratio = sum(v['pm25_pm10_ratio'] for v in by_class['outdoor_inflow']) / 2
            self.assertGreater(incense_ratio, outdoor_ratio + 0.15)
            self.assertTrue(all(v['voc_raw_delta'] <= -350 for v in by_class['cleaning']))
            self.assertTrue(all(v['humidity_delta'] >= 2.5 for v in by_class['boiling']))
            self.assertTrue(all(v['co2_delta'] >= 180 for v in by_class['occupied_room']))
            self.assertTrue(all(v['temperature_delta'] >= 0.8 and v['voc_raw_delta'] <= -150 for v in by_class['frying']))


if __name__ == '__main__':
    unittest.main()

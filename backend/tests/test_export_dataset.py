"""Unit tests for M1/M3A/M4 anonymized dataset exporter (backend/scripts/export_dataset.py)."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database
from backend.app.core.errors import AppError
from backend.app.schemas import LabelCreateIn, LabelPatchIn
from backend.app.services.ingest import ingest_telemetry, register_home, register_node
from backend.app.services.labels import create_label, patch_label
from backend.scripts.export_dataset import export_dataset
from backend.scripts.seed_fixtures import seed_fixtures

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
TEL_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)


def _assert_def(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


class TestExportDataset(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.settings = Settings(quarantine_log_path=str(self.tmp_path / 'quarantine.jsonl'))
        self.db = Database(':memory:')
        self.db.init_schema()
        self.svc = TokenInfo('svc', 'service', frozenset({'*'}))

        self.seed_ids = seed_fixtures(self.db, self.settings)

        # Add a 'demo' home with a reading (must be excluded by default).
        register_home(self.db, 'demo', 'Private Demo Home Name')
        register_node(self.db, 'N_DEMO', 'demo', 'R01')
        demo_pkt = copy.deepcopy(TEL_FX['valid'])
        demo_pkt['home_id'] = 'demo'
        demo_pkt['node_id'] = 'N_DEMO'
        ingest_telemetry(self.db, self.settings, demo_pkt, received_at='2026-11-26T01:00:00.500Z')

        # Add 1 completed uncertain label (with details) and 1 cancelled label in H01.
        u_lbl, _ = create_label(
            self.db,
            self.svc,
            LabelCreateIn.model_validate({
                'home_id': 'H01',
                'room_id': 'R01',
                'source_label': 'frying',
                'start_at': '2026-11-26T01:02:30Z',
                'context': {'hood_on': True},
                'details': 'Ghi chú nội bộ cần ẩn khi chia sẻ',
                'label_quality': 'uncertain',
            }),
        )
        self.uncertain_lbl = patch_label(
            self.db,
            self.svc,
            u_lbl.label_id,
            LabelPatchIn.model_validate({'revision': 1, 'state': 'completed', 'end_at': '2026-11-26T01:04:00Z'}),
        )
        c_lbl, _ = create_label(
            self.db,
            self.svc,
            LabelCreateIn.model_validate({
                'home_id': 'H01',
                'room_id': 'R01',
                'source_label': 'cleaning',
                'start_at': '2026-11-26T01:06:00Z',
                'context': {},
                'details': None,
            }),
        )
        patch_label(self.db, self.svc, c_lbl.label_id, LabelPatchIn.model_validate({'revision': 1, 'state': 'cancelled'}))

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_export_validates_against_v1_schema_excludes_demo_unsynced_and_anonymizes(self) -> None:
        out_dir = self.tmp_path / 'pilot_v0_1'
        manifest = export_dataset(self.db, out_dir, dataset_version='pilot-v0.1')

        r_file = out_dir / 'readings.jsonl'
        l_file = out_dir / 'labels.json'
        m_file = out_dir / 'manifest.json'
        self.assertTrue(r_file.is_file() and l_file.is_file() and m_file.is_file())

        # Validate every reading line against v1.schema.json & verify chronological ascending order.
        readings = [json.loads(line) for line in r_file.read_text(encoding='utf-8').splitlines() if line.strip()]
        self.assertEqual(len(readings), 3)
        for item in readings:
            _assert_def(item, 'reading')
            self.assertNotEqual(item['home_id'], 'demo')
            self.assertTrue(item['time_synced'])
            self.assertNotIn('nox_raw', item)
            self.assertIn('sgp40', item['sensor_flags'])
        self.assertEqual(
            [r['timestamp'] for r in readings],
            ['2026-11-26T01:00:00.000Z', '2026-11-26T01:00:01.000Z', '2026-11-26T01:00:10.000Z'],
        )
        self.assertIsNone(readings[1]['pm25'])  # sensor_unavailable keeps null
        self.assertIsNone(readings[1]['voc_raw'])
        self.assertEqual(readings[1]['sensor_flags']['sgp40'], 'warming_up')

        # Validate every label against v1.schema.json.
        labels = json.loads(l_file.read_text(encoding='utf-8'))
        self.assertEqual(len(labels), 2)
        for lbl in labels:
            _assert_def(lbl, 'label')
            self.assertEqual(lbl['state'], 'completed')

        # Check manifest quality stats, revisions, SHA-256 checksums, and anonymization.
        self.assertEqual(manifest['readings_quality']['exported_synced_count'], 3)
        self.assertEqual(manifest['readings_quality']['excluded_unsynced_count'], 1)
        self.assertEqual(manifest['readings_quality']['sensor_ok_counts'], {'sds011': 2, 'sgp40': 2, 'scd40': 2})
        lq = manifest['labels_quality']
        self.assertEqual(lq['confirmed_count'], 1)
        self.assertEqual(lq['uncertain_count'], 1)
        self.assertEqual(lq['excluded_active_count'], 1)
        self.assertEqual(lq['excluded_cancelled_count'], 1)
        self.assertEqual(lq['label_revisions'][self.seed_ids['label_completed_id']], 2)
        self.assertEqual(lq['label_revisions'][self.uncertain_lbl.label_id], 2)

        self.assertEqual(manifest['files']['readings']['sha256'], hashlib.sha256(r_file.read_bytes()).hexdigest())
        self.assertEqual(manifest['files']['labels']['sha256'], hashlib.sha256(l_file.read_bytes()).hexdigest())

        for exported_path in (r_file, l_file, m_file):
            raw_text = exported_path.read_text(encoding='utf-8')
            self.assertNotIn('Home 1 (Fixture)', raw_text)
            self.assertNotIn('Private Demo Home Name', raw_text)

    def test_export_filters_confirmed_only_strip_details_time_range_and_validation(self) -> None:
        out_dir = self.tmp_path / 'locked_v1_0'
        manifest = export_dataset(
            self.db,
            out_dir,
            dataset_version='v1.0',
            homes=['H01'],
            from_ts='2026-11-26T01:00:00Z',
            to_ts='2026-11-26T01:00:05Z',
            confirmed_only=True,
            strip_details=True,
        )
        readings = [json.loads(line) for line in (out_dir / 'readings.jsonl').read_text(encoding='utf-8').splitlines() if line]
        self.assertEqual(len(readings), 2)  # 01:00:00 and 01:00:01; excludes 01:00:10
        labels = json.loads((out_dir / 'labels.json').read_text(encoding='utf-8'))
        self.assertEqual(len(labels), 1)
        self.assertEqual(labels[0]['label_quality'], 'confirmed')
        self.assertIsNone(labels[0]['details'])
        self.assertEqual(manifest['labels_quality']['excluded_uncertain_count'], 0)

        # Strip details on uncertain label too when full range exported.
        out_strip = self.tmp_path / 'strip_all'
        m_strip = export_dataset(self.db, out_strip, dataset_version='v1.1', confirmed_only=False, strip_details=True)
        labels_strip = json.loads((out_strip / 'labels.json').read_text(encoding='utf-8'))
        self.assertTrue(all(lbl['details'] is None for lbl in labels_strip))
        self.assertEqual(m_strip['labels_quality']['uncertain_count'], 1)

        # Confirmed-only across full range excludes the uncertain label and records count.
        out_conf = self.tmp_path / 'conf_only'
        m_conf = export_dataset(self.db, out_conf, dataset_version='v1.2', confirmed_only=True)
        self.assertEqual(m_conf['labels_quality']['exported_completed_count'], 1)
        self.assertEqual(m_conf['labels_quality']['excluded_uncertain_count'], 1)

        # include demo when exclude_demo=False
        out_demo = self.tmp_path / 'with_demo'
        m_demo = export_dataset(self.db, out_demo, dataset_version='demo-1', exclude_demo=False)
        self.assertEqual(m_demo['readings_quality']['exported_synced_count'], 4)

        with self.assertRaises(ValueError):
            export_dataset(self.db, out_demo, dataset_version='   ')
        with self.assertRaises(ValueError):
            export_dataset(self.db, out_demo, dataset_version='v1', homes=[])
        with self.assertRaises(AppError):
            export_dataset(
                self.db,
                out_demo,
                dataset_version='v1',
                from_ts='2026-11-26T02:00:00Z',
                to_ts='2026-11-26T01:00:00Z',
            )

    def test_docs_export_format_examples_match_v1_schema(self) -> None:
        md = (REPO_ROOT / 'docs' / 'EXPORT_FORMAT.md').read_text(encoding='utf-8')
        blocks = re.findall(r'```json\n(.*?)\n```', md, flags=re.DOTALL)
        self.assertGreaterEqual(len(blocks), 3)
        for line in blocks[0].splitlines():
            _assert_def(json.loads(line), 'reading')
        for lbl in json.loads(blocks[1]):
            _assert_def(lbl, 'label')
        manifest_example = json.loads(blocks[2])
        self.assertEqual(manifest_example['export_format_version'], '1.0')


if __name__ == '__main__':
    unittest.main()

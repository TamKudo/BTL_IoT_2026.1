import io
import json
import os
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator

from ml.dataset import load_export, main, prepare_dataset, split_events, write_dataset
from ml.readings import format_timestamp, parse_timestamp
from ml.replay import replay_readings

START = datetime(2026, 12, 11, 1, tzinfo=UTC)


class MLDatasetTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name) / 'export'
        self.directory.mkdir()
        self.readings, self.labels = self.make_records()
        self.write_export()

    def make_records(self, days=3, homes=('H01',)):
        readings, labels = [], []
        template = [row for row in replay_readings(include_multisensor=True)
                    if row['node_id'] == 'demo-multisensor']
        for home_index, home in enumerate(homes):
            for day in range(days):
                start = START + timedelta(days=day)
                for row in template:
                    row = deepcopy(row)
                    measured = start + timedelta(seconds=row['seq'])
                    row.update(home_id=home, node_id=f'N{home_index + 1:02d}', boot_id=f'B{day:03d}',
                               timestamp=format_timestamp(measured),
                               received_at=format_timestamp(measured + timedelta(milliseconds=120)),
                               scd40_sample_at=format_timestamp(measured - timedelta(seconds=row['seq'] % 5)))
                    readings.append(row)
                for source, begin, end in [('background', 0, 60), ('frying', 60, 200)]:
                    labels.append({
                        'label_id': f'L_{home}_{day}_{source}', 'home_id': home, 'room_id': 'R01',
                        'source_label': source, 'start_at': format_timestamp(start + timedelta(seconds=begin)),
                        'end_at': format_timestamp(start + timedelta(seconds=end)),
                        'state': 'completed', 'label_quality': 'confirmed', 'context': {},
                        'details': None, 'revision': 1,
                    })
        return readings, labels

    def write_export(self):
        readings = ''.join(json.dumps(row) + '\n' for row in self.readings).encode()
        labels = json.dumps(self.labels).encode()
        (self.directory / 'readings.jsonl').write_bytes(readings)
        (self.directory / 'labels.json').write_bytes(labels)
        manifest = {
            'export_format_version': '1.0', 'schema_version': '1.0',
            'dataset_version': 'synthetic-test-v0.2',
            'files': {
                'readings': {'path': 'readings.jsonl', 'count': len(self.readings), 'sha256': sha256(readings).hexdigest()},
                'labels': {'path': 'labels.json', 'count': len(self.labels), 'sha256': sha256(labels).hexdigest()},
            },
            'labels_quality': {'label_revisions': {row['label_id']: row['revision'] for row in self.labels}},
        }
        (self.directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

    def prepare(self):
        return prepare_dataset(self.directory, kind='synthetic', test_groups=1)

    def test_single_home_days_split_and_feature_schema(self):
        report, samples = self.prepare()
        split = report['split']
        self.assertEqual(split['method'], 'local_day')
        self.assertEqual(split['train_groups'], ['2026-12-11', '2026-12-12'])
        self.assertEqual(split['test_groups'], ['2026-12-13'])
        self.assertEqual(len(split['train_event_ids']), 2)
        self.assertEqual(len(split['test_event_ids']), 1)
        self.assertTrue(set(split['train_label_ids']).isdisjoint(split['test_label_ids']))
        self.assertTrue(report['ready_for_training'])
        self.assertEqual(report['counts_by_split_home_class']['train']['H01']['frying'], 2)
        self.assertEqual(report['quality']['sample_status'], {'available': 12})
        self.assertEqual(report['quality']['labels_without_readings'], [])
        schema = json.loads((Path(__file__).resolve().parents[1] / 'contracts/v1.schema.json').read_bytes())
        validator = Draft202012Validator({**schema, '$ref': '#/$defs/featureSnapshot'})
        for event in report['events']:
            windows = [sample for sample in samples if sample['event_key'] == event['event_key']]
            self.assertEqual([sample['window_s'] for sample in windows], [30, 60, 120, None])
            self.assertEqual({sample['split'] for sample in windows}, {event['split']})
            self.assertEqual(windows[0]['as_of'], format_timestamp(parse_timestamp(event['start_at']) + timedelta(seconds=30)))
            for sample in windows:
                validator.validate(sample['features'])
                self.assertLess(sample['features']['values']['voc_raw_delta'], 0)

    def test_multiple_homes_are_held_out_together(self):
        self.readings, self.labels = self.make_records(days=2, homes=('H01', 'H02', 'H03'))
        self.write_export()
        report, samples = self.prepare()
        self.assertEqual(report['split']['method'], 'home')
        self.assertEqual(report['split']['train_groups'], ['H01', 'H02'])
        self.assertEqual(report['split']['test_groups'], ['H03'])
        self.assertEqual({row['home_id'] for row in samples if row['split'] == 'test'}, {'H03'})
        self.assertTrue(all(row['home_id'] != 'H03' for row in samples if row['split'] == 'train'))

    def test_hash_count_schema_and_revision_mismatches_are_rejected(self):
        path = self.directory / 'manifest.json'
        for change in ('hash', 'count', 'revision', 'format'):
            with self.subTest(change=change):
                self.write_export()
                manifest = json.loads(path.read_bytes())
                if change == 'hash':
                    manifest['files']['readings']['sha256'] = '0' * 64
                elif change == 'count':
                    manifest['files']['labels']['count'] += 1
                elif change == 'revision':
                    manifest['labels_quality']['label_revisions'][self.labels[0]['label_id']] += 1
                else:
                    manifest['export_format_version'] = '2.0'
                path.write_text(json.dumps(manifest), encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_export(self.directory)
        self.readings[0]['pm25'] = -1
        self.write_export()
        with self.assertRaises(ValueError):
            self.prepare()

    def test_identical_duplicates_are_removed_and_conflicts_stop_preparation(self):
        self.readings.append(deepcopy(self.readings[0]))
        self.write_export()
        report, _ = self.prepare()
        self.assertEqual(report['quality']['readings']['duplicates'], 1)
        self.readings[-1]['pm25'] += 1
        self.write_export()
        with self.assertRaisesRegex(ValueError, 'Conflicting duplicate'):
            self.prepare()

    def test_late_packets_are_rejected_before_replay_and_features(self):
        delayed = self.readings[85]
        delayed['received_at'] = self.readings[87]['received_at']
        self.write_export()
        report, _ = self.prepare()
        self.assertEqual(report['quality']['readings']['late_readings'], 1)

    def test_uncertain_overlaps_are_audited_and_excluded(self):
        uncertain = deepcopy(self.labels[1])
        uncertain.update(label_id='L_uncertain', label_quality='uncertain')
        self.labels.append(uncertain)
        self.write_export()
        report, samples = self.prepare()
        event = report['events'][0]
        self.assertEqual(event['exclusion_reason'], 'unconfirmed_labels')
        self.assertEqual(event['review_label_ids'], ['L_uncertain'])
        self.assertEqual(len(report['quality']['excluded_labels']), 1)
        self.assertTrue(report['quality']['overlapping_label_pairs'])
        self.assertFalse(any(sample['event_key'] == event['event_key'] for sample in samples))

    def test_multiple_sources_remain_ambiguous_for_review(self):
        overlap = deepcopy(self.labels[1])
        overlap.update(label_id='L_other_source', source_label='cleaning')
        self.labels.append(overlap)
        self.write_export()
        report, _ = self.prepare()
        self.assertEqual(report['events'][0]['exclusion_reason'], 'ambiguous_labels')
        self.assertIsNone(report['events'][0]['source_label'])

    def test_unmatched_labels_and_missing_readings_remain_in_audit(self):
        no_readings = deepcopy(self.labels[1])
        no_readings.update(label_id='L_no_readings', room_id='R02')
        self.labels.append(no_readings)
        self.write_export()
        report, _ = self.prepare()
        self.assertIn('L_no_readings', report['quality']['unmatched_label_ids'])
        self.assertIn('L_no_readings', report['quality']['labels_without_readings'])
        self.assertEqual(len(report['quality']['background_label_ids']), 3)

    def test_ongoing_events_are_excluded(self):
        for row in self.readings[-60:]:
            row['pm25'] = 80
        self.write_export()
        report, _ = self.prepare()
        self.assertEqual(report['events'][-1]['exclusion_reason'], 'ongoing_event')

    def test_not_detected_and_closed_windows_are_explicit(self):
        self.labels[1]['start_at'] = format_timestamp(START + timedelta(seconds=30))
        self.labels[3]['start_at'] = format_timestamp(START + timedelta(days=1, seconds=90))
        self.write_export()
        _, samples = self.prepare()
        self.assertEqual(samples[0]['status'], 'not_detected')
        self.assertIsNone(samples[0]['features'])
        self.assertEqual(samples[6]['status'], 'event_closed')
        self.assertIsNone(samples[6]['features'])

    def test_future_values_cannot_change_early_snapshot(self):
        _, original = self.prepare()
        self.readings[160]['voc_raw'] = 22000
        self.write_export()
        _, changed = self.prepare()
        self.assertEqual(original[0], changed[0])
        self.assertNotEqual(original[3]['features'], changed[3]['features'])

    def test_shared_context_is_purged_from_training(self):
        def stamp(minutes):
            return format_timestamp(datetime(2026, 12, 11, 16, 58, tzinfo=UTC) + timedelta(minutes=minutes))
        labels = [{
            'label_id': f'L{i}', 'home_id': 'H01', 'source_label': 'frying',
            'state': 'completed', 'label_quality': 'confirmed', 'start_at': stamp(i * 3),
        } for i in range(2)]
        events = [{
            'event_key': f'E{i}', 'label_ids': [f'L{i}'], 'home_id': 'H01',
            'room_id': 'R01', 'node_id': 'N01', 'start_at': stamp(i * 3),
            'end_at': stamp(i * 3 + 1), 'eligible': True, 'split': None,
        } for i in range(2)]
        split = split_events(events, labels, 1)
        self.assertEqual(split['train_event_ids'], [])
        self.assertEqual(split['test_event_ids'], ['E1'])
        self.assertEqual(events[0]['exclusion_reason'], 'shared_context_with_test')

    def test_synthetic_cannot_be_marked_real_and_groups_must_be_sufficient(self):
        with self.assertRaisesRegex(ValueError, 'cannot be marked as real'):
            prepare_dataset(self.directory, kind='real', test_groups=1)
        for count in (0, -1, True, 3):
            with self.subTest(count=count), self.assertRaises(ValueError):
                prepare_dataset(self.directory, kind='synthetic', test_groups=count)

    def test_output_is_repeatable_and_refuses_a_different_existing_dataset(self):
        report, samples = self.prepare()
        output = Path(self.temporary.name) / 'prepared'
        write_dataset(output, report, samples)
        original = {path.name: path.read_bytes() for path in output.iterdir()}
        saved_report = json.loads(original['dataset.json'])
        self.assertEqual(saved_report['samples_file']['sha256'], sha256(original['samples.jsonl']).hexdigest())
        self.assertEqual(saved_report['samples_file']['count'], len(samples))
        write_dataset(output, *self.prepare())
        self.assertEqual(original, {path.name: path.read_bytes() for path in output.iterdir()})
        changed = deepcopy(report)
        changed['dataset_version'] = 'different'
        with self.assertRaises(FileExistsError):
            write_dataset(output, changed, samples)
        self.assertEqual(original, {path.name: path.read_bytes() for path in output.iterdir()})
        with redirect_stdout(io.StringIO()) as captured:
            self.assertEqual(main(['--input', str(self.directory), '--out', str(output),
                                   '--kind', 'synthetic', '--test-groups', '1']), 0)
        self.assertEqual(json.loads(captured.getvalue())['train_events'], 2)

    def test_interrupted_publication_can_be_retried(self):
        report, samples = self.prepare()
        output = Path(self.temporary.name) / 'interrupted'
        original_link = Path.hardlink_to

        def interrupt(path, target):
            if path.name == 'dataset.json':
                raise OSError('Simulated interruption')
            original_link(path, target)

        with patch.object(Path, 'hardlink_to', interrupt), self.assertRaises(OSError):
            write_dataset(output, report, samples)
        self.assertFalse((output / 'dataset.json').exists())
        write_dataset(output, report, samples)
        saved = json.loads((output / 'dataset.json').read_bytes())
        self.assertEqual(saved['samples_file']['sha256'], sha256((output / 'samples.jsonl').read_bytes()).hexdigest())

    def test_concurrent_identical_publication_is_consistent(self):
        report, samples = self.prepare()
        output = Path(self.temporary.name) / 'concurrent'
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(write_dataset, output, report, samples) for _ in range(2)]
            for future in futures:
                future.result()
        saved = json.loads((output / 'dataset.json').read_bytes())
        self.assertEqual(saved['samples_file']['sha256'], sha256((output / 'samples.jsonl').read_bytes()).hexdigest())

    @unittest.skipUnless(os.name == 'nt', 'Windows file ACL regression')
    def test_output_files_inherit_directory_permissions_on_windows(self):
        report, samples = self.prepare()
        output = Path(self.temporary.name) / 'permissions'
        write_dataset(output, report, samples)
        for name in ('dataset.json', 'samples.jsonl'):
            with self.subTest(name=name):
                result = subprocess.run(
                    ['powershell', '-NoProfile', '-Command',
                     '(Get-Acl -LiteralPath $env:ML06_PERMISSION_FILE).AreAccessRulesProtected'],
                    env={**os.environ, 'ML06_PERMISSION_FILE': str(output / name)},
                    capture_output=True, text=True, check=True,
                )
                self.assertEqual(result.stdout.strip(), 'False')


if __name__ == '__main__':
    unittest.main()

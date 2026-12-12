"""Early evaluation must retain misses and keep horizon/home separation."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
from unittest.mock import patch

import joblib
import numpy as np
import test_ml_dataset as dataset_tests

from ml.dataset import prepare_dataset, write_dataset
from ml.evaluate import (
    NO_PREDICTION,
    RF_PARAMS,
    SENSOR_GROUPS,
    WINDOWS,
    detector_audit,
    evaluate,
    evaluate_fold,
    fit_early,
    load_inputs,
    main,
    predict_early,
    summarize_predictions,
)
from ml.readings import format_timestamp, parse_timestamp
from ml.train import CLASSES, FEATURE_NAMES, write_run


class MLEvaluateTest(unittest.TestCase):
    def setUp(self):
        # Reuse the independent replay/export builder, not local user data.
        self.fixture = dataset_tests.MLDatasetTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.exported = self.fixture.directory
        self.prepared = self.exported.parent / 'prepared'
        self.output = self.exported.parent / 'evaluation'
        self.report, self.samples = self.fixture.prepare()
        write_dataset(self.prepared, self.report, self.samples)
        parameter_patch = patch.dict(RF_PARAMS, n_estimators=8)
        parameter_patch.start()
        self.addCleanup(parameter_patch.stop)

    def save_prepared(self, destination):
        write_dataset(destination, self.report, self.samples)

    def test_end_to_end_reproducibility_model_reload_and_cli(self):
        bundle, report, records = evaluate(self.prepared, self.exported)
        self.assertEqual(report['early_window_clock'], 'label_start')
        self.assertEqual(report['leave_one_home_out']['status'], 'skipped')
        self.assertEqual(report['detection']['labels'], 1)
        self.assertEqual(report['detection']['missed'], 0)
        self.assertEqual(len(records), 3)
        self.assertEqual(set(report['windows']), {'30', '60', '120'})
        for window, cell in report['windows'].items():
            self.assertEqual(cell['overall']['rf']['support'], 1)
            self.assertEqual(cell['by_home']['H01']['rf']['support'], 1)
            self.assertEqual(cell['by_class']['frying']['rf']['support'], 1)
            for model in cell['models'].values():
                self.assertTrue(set(model['training_event_ids']) <= set(self.report['split']['train_event_ids']))
            for group, removed in SENSOR_GROUPS.items():
                names = cell['models'][f'rf_without_{group}']['active_features']
                self.assertTrue(set(names).isdisjoint(removed))
            self.assertEqual(len(bundle['models'][window]['rf']['training_event_ids']), 2)
        write_run(self.output, bundle, report, records)
        restored = joblib.load(self.output / 'model.joblib')
        for row in records:
            for method, model in restored['models'][str(row['window_s'])].items():
                self.assertEqual(predict_early(model, row['features']), row['predictions'][method])
        saved = json.loads((self.output / 'report.json').read_bytes())
        for name, digest in saved['artifacts'].items():
            self.assertEqual(sha256((self.output / name).read_bytes()).hexdigest(), digest)
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(main(['--input', str(self.prepared), '--export', str(self.exported),
                                   '--out', str(self.output)]), 0)
        self.assertEqual(json.loads(stdout.getvalue())['detection']['missed'], 0)

    def test_missed_label_retained_in_every_horizon(self):
        label = deepcopy(self.fixture.labels[-1])
        label.update(label_id='L_missed', source_label='boiling')
        start = parse_timestamp(label['end_at']) + timedelta(seconds=300)
        label.update(start_at=format_timestamp(start), end_at=format_timestamp(start + timedelta(seconds=180)))
        self.fixture.labels.append(label)
        self.fixture.write_export()
        self.report, self.samples = self.fixture.prepare()
        destination = self.prepared.parent / 'with_missed'
        self.save_prepared(destination)
        _, report, records = evaluate(destination, self.exported)
        self.assertEqual(report['detection']['labels'], 2)
        self.assertEqual(report['detection']['missed'], 1)
        self.assertEqual(report['detection']['by_class']['boiling']['missed'], 1)
        self.assertIn('L_missed', report['label_quality_audit']['labels_without_readings'])
        for cell in report['windows'].values():
            for method in ('rule', 'rf'):
                self.assertEqual(cell['overall'][method]['support'], 2)
                self.assertEqual(cell['overall'][method]['no_prediction_count'], 1)
                self.assertEqual(cell['by_class']['boiling'][method]['no_prediction_ratio'], 1)
        missing = [row for row in records if row['label_id'] == 'L_missed']
        self.assertEqual(len(missing), 3)
        self.assertTrue(all(row['predictions']['rf'] == NO_PREDICTION for row in missing))

    def test_no_prediction_unknown_and_empty_support_are_distinct(self):
        rows = [{'source_label': name, 'status': 'available',
                 'predictions': {'rf': name if index == 0 else 'unknown' if index == 1 else NO_PREDICTION}}
                for index, name in enumerate(CLASSES)]
        result = summarize_predictions(rows, 'rf')
        self.assertAlmostEqual(result['macro_f1'], 1 / 7)
        self.assertEqual(result['unknown_count'], 1)
        self.assertEqual(result['no_prediction_count'], 5)
        self.assertEqual(len(result['confusion_matrix'][0]), 9)
        self.assertEqual(sum(row[-1] for row in result['confusion_matrix']), 5)
        empty = summarize_predictions([], 'rf')
        self.assertEqual(empty['support'], 0)
        self.assertIsNone(empty['macro_f1'])
        self.assertIsNone(empty['no_prediction_ratio'])

    def test_future_final_snapshot_does_not_affect_early_models(self):
        before, first_report, first_records = evaluate(self.prepared, self.exported)
        for row in self.samples:
            if row['window_s'] is None:
                row['features']['values']['pm25_peak'] = 1e9
        destination = self.prepared.parent / 'changed_final'
        self.save_prepared(destination)
        after, second_report, second_records = evaluate(destination, self.exported)
        self.assertEqual(first_records, second_records)
        self.assertEqual(first_report['windows'], second_report['windows'])
        for window in ('30', '60', '120'):
            np.testing.assert_array_equal(before['models'][window]['rf']['pipeline']['imputer'].statistics_,
                                          after['models'][window]['rf']['pipeline']['imputer'].statistics_)

    def test_each_horizon_uses_only_its_own_train_samples(self):
        metadata, events, labels, samples, _, _ = load_inputs(self.prepared, self.exported)
        train_ids = set(metadata['split']['train_event_ids'])
        for (key, window), row in samples.items():
            if key in train_ids:
                row['features']['values']['pm25_peak'] = float(window)
            else:
                row['features']['values']['pm25_peak'] = 1e10
        _, _, models = evaluate_fold(events, labels, samples, train_ids,
                                     set(metadata['split']['test_label_ids']), ablation=False)
        for window in WINDOWS:
            model = models[str(window)]['rf']
            index = model['active_features'].index('pm25_peak')
            self.assertEqual(model['pipeline']['imputer'].statistics_[index], window)

    def test_delayed_detection_and_closed_event_produce_no_prediction(self):
        metadata, events, labels, samples, ends, _ = load_inputs(self.prepared, self.exported)
        event = events[metadata['split']['test_event_ids'][0]]
        label = labels[event['label_ids'][0]]
        start = parse_timestamp(label['start_at'])
        event['detected_at'] = format_timestamp(start + timedelta(seconds=20))
        event['detected_available_at'] = format_timestamp(start + timedelta(seconds=31))
        samples[event['event_key'], 30].update(status='not_detected', features=None)
        samples[event['event_key'], 120].update(status='event_closed', features=None)
        windows, records, _ = evaluate_fold(events, labels, samples, set(metadata['split']['train_event_ids']),
                                            set(metadata['split']['test_label_ids']), ablation=False)
        self.assertEqual(windows['30']['overall']['rf']['no_prediction_count'], 1)
        self.assertEqual(windows['120']['overall']['rule']['no_prediction_count'], 1)
        self.assertEqual([row['status'] for row in records], ['not_detected', 'available', 'event_closed'])
        audit = detector_audit(events, labels, set(metadata['split']['test_label_ids']), ends,
                               lambda row: row['split'] == 'test')
        self.assertEqual(audit['by_window']['30']['not_detected'], 1)
        self.assertEqual(audit['by_window']['60']['detected'], 1)
        self.assertEqual(audit['delay_s']['median'], 20)
        self.assertEqual(audit['available_delay_s']['median'], 31)

    def test_false_alarms_require_confirmed_background_and_room_match(self):
        metadata, events, labels, _, ends, _ = load_inputs(self.prepared, self.exported)
        original = events[metadata['split']['test_event_ids'][0]]
        background = next(label for label in labels.values()
                          if label['label_id'] in metadata['split']['test_label_ids']
                          and label['source_label'] == 'background')
        false = deepcopy(original)
        start = parse_timestamp(background['start_at'])
        false.update(event_key='false', start_at=format_timestamp(start + timedelta(seconds=10)),
                     detected_at=format_timestamp(start + timedelta(seconds=12)),
                     detected_available_at=format_timestamp(start + timedelta(seconds=13)),
                     end_at=format_timestamp(start + timedelta(seconds=20)))
        events['false'] = false
        wrong_room = {**false, 'event_key': 'wrong_room', 'room_id': 'R02'}
        events['wrong_room'] = wrong_room
        audit = detector_audit(events, labels, set(metadata['split']['test_label_ids']), ends,
                               lambda row: row['split'] == 'test')
        self.assertEqual(audit['false_alarm_event_keys'], ['false'])
        self.assertIn('wrong_room', audit['unscored_event_keys'])
        self.assertEqual(audit['by_home']['H01']['false_alarm_count'], 1)
        background['label_quality'] = 'uncertain'
        audit = detector_audit(events, labels, set(metadata['split']['test_label_ids']), ends,
                               lambda row: row['split'] == 'test')
        self.assertEqual(audit['false_alarm_count'], 0)
        self.assertIn('false', audit['unscored_event_keys'])

    def test_reject_clock_status_missing_window_and_mismatched_export(self):
        original = deepcopy(self.samples)
        for mutation in ('clock', 'status', 'missing'):
            self.samples = deepcopy(original)
            row = next(row for row in self.samples if row['window_s'] == 30)
            if mutation == 'clock':
                wrong = format_timestamp(parse_timestamp(row['as_of']) + timedelta(seconds=1))
                row['as_of'] = row['features']['as_of'] = wrong
            elif mutation == 'status':
                row.update(status='not_detected', features=None)
            else:
                self.samples.remove(row)
            destination = self.prepared.parent / mutation
            self.save_prepared(destination)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                load_inputs(destination, self.exported)
        manifest_path = self.exported / 'manifest.json'
        manifest = json.loads(manifest_path.read_bytes())
        manifest['dataset_version'] = 'different-export'
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Export/clock'):
            load_inputs(self.prepared, self.exported)

    def test_one_long_event_cannot_detect_two_labels(self):
        metadata, events, labels, _, ends, _ = load_inputs(self.prepared, self.exported)
        key = metadata['split']['test_event_ids'][0]
        original = labels[events[key]['label_ids'][0]]
        second = deepcopy(original)
        second.update(label_id='L_second', source_label='boiling',
                      start_at=format_timestamp(parse_timestamp(original['start_at']) + timedelta(seconds=80)))
        labels['L_second'] = second
        test_ids = set(metadata['split']['test_label_ids']) | {'L_second'}
        audit = detector_audit(events, labels, test_ids, ends, lambda row: row['split'] == 'test')
        self.assertEqual(audit['labels'], 2)
        self.assertEqual(audit['detected'], 1)
        self.assertEqual(audit['missed'], 1)

    def test_empty_training_and_all_null_inference(self):
        self.assertEqual(predict_early(fit_early([], set()), self.samples[0]['features']), NO_PREDICTION)
        rows = [deepcopy(self.samples[0])]
        rows[0]['features']['values'] = dict.fromkeys(FEATURE_NAMES, None)
        self.assertEqual(fit_early(rows, set())['reason'], 'no_observed_train_features')
        model = fit_early([self.samples[0]], set())
        self.assertEqual(predict_early(model, rows[0]['features']), 'unknown')

    def test_leave_one_home_out_never_trains_on_held_home(self):
        self.fixture.readings, self.fixture.labels = self.fixture.make_records(days=2, homes=('H01', 'H02'))
        self.fixture.write_export()
        report, samples = prepare_dataset(self.exported, kind='synthetic', test_groups=1)
        destination = self.prepared.parent / 'two_homes'
        write_dataset(destination, report, samples)
        _, result, records = evaluate(destination, self.exported)
        self.assertEqual(result['leave_one_home_out']['status'], 'completed')
        events = {event['event_key']: event for event in report['events']}
        for home, fold in result['leave_one_home_out']['folds'].items():
            self.assertTrue(all(events[key]['home_id'] != home for key in fold['train_event_ids']))
            self.assertEqual(fold['detection']['labels'], 2)
            for window in fold['windows'].values():
                self.assertEqual(set(window['by_home']), {home})
                for key in window['models']['rf']['training_event_ids']:
                    self.assertNotEqual(events[key]['home_id'], home)
            self.assertEqual(len([row for row in records if row.get('fold') == 'loho_' + home]), 6)

    def test_cli_refuses_source_output(self):
        for source in (self.prepared, self.exported):
            with self.subTest(source=source), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(['--input', str(self.prepared), '--export', str(self.exported), '--out', str(source)])


if __name__ == '__main__':
    unittest.main()

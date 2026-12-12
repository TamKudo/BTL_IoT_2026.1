import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator

from ml.baseline import build_rule_prediction, classify_source, closed_event_requests
from ml.detector import DetectedEvent
from ml.readings import format_timestamp, parse_timestamp
from ml.replay import main, replay_readings

START = datetime(2026, 11, 26, 1, tzinfo=UTC)
SCHEMA = Path(__file__).resolve().parents[1] / 'contracts' / 'v1.schema.json'


def timestamp(second):
    return format_timestamp(START + timedelta(seconds=second))


class MLRuleBaselineTest(unittest.TestCase):
    def setUp(self):
        self.event = DetectedEvent('H01', 'R01', 'N01', timestamp(0), timestamp(2), 10.0, timestamp(62))

    def snapshot(self, second=62, **values):
        return {'as_of': timestamp(second), 'values': {
            'pm25_peak': 30.0, 'pm25_delta': 1.0, 'pm25_slope': 0.0, 'pm10_peak': 45.0,
            'pm25_pm10_ratio': 30 / 45, 'voc_raw_delta': None, 'co2_delta': None,
            'temperature_delta': None, 'humidity_delta': None, 'duration_s': float(second),
            'valid_sample_ratio': 1.0, **values,
        }}

    def test_each_rule_uses_several_signals_at_thresholds(self):
        cases = {
            'frying': {'pm25_peak': 40.0, 'voc_raw_delta': -200, 'temperature_delta': 1.0},
            'boiling': {'humidity_delta': 3.0, 'temperature_delta': 0.5},
            'cleaning': {'voc_raw_delta': -500, 'co2_delta': 49},
            'occupied_room': {'voc_raw_delta': -100, 'co2_delta': 150},
        }
        for label, values in cases.items():
            with self.subTest(label=label):
                snapshot = self.snapshot(**values, valid_sample_ratio=0.8)
                self.assertEqual(classify_source(self.event, snapshot), label)

    def test_unknown_for_missing_low_coverage_or_conflicting_evidence(self):
        cases = (
            {'pm25_peak': 80.0},
            {'pm25_peak': 80.0, 'voc_raw_delta': 400},
            {'co2_delta': 149},
            {'co2_delta': 50, 'voc_raw_delta': -500},
            {'voc_raw_delta': 600, 'pm25_peak': None},
            {'voc_raw_delta': 600, 'valid_sample_ratio': 0.799},
            {'voc_raw_delta': 600, 'valid_sample_ratio': None},
            {'voc_raw_delta': -600, 'co2_delta': 0, 'temperature_delta': 1.0, 'humidity_delta': 4.0},
            {'voc_raw_delta': 10, 'co2_delta': 180, 'temperature_delta': 1.0, 'humidity_delta': 4.0},
        )
        for values in cases:
            with self.subTest(values=values):
                snapshot = self.snapshot(**values)
                payload = build_rule_prediction(self.event, snapshot, window_s=None)
                self.assertEqual(payload['source_label'], 'unknown')
                self.assertEqual(payload['decision_status'], 'uncertain')
                self.assertIsNone(payload['confidence'])

    def test_only_contract_prediction_windows_are_allowed(self):
        opened = replace(self.event, end_at=None)
        early = build_rule_prediction(opened, self.snapshot(32), window_s=30)
        self.assertEqual(early['as_of'], early['features']['as_of'])
        self.assertEqual(early['window_s'], 30)
        for event, snapshot, window in (
            (opened, self.snapshot(), None),
            (self.event, self.snapshot(32), None),
            (self.event, self.snapshot(30), 30),
            (self.event, self.snapshot(62), 60),
            (self.event, self.snapshot(122), 120),
            (self.event, self.snapshot(32), 30.0),
            (self.event, self.snapshot(32), 15),
        ):
            with self.subTest(end=event.end_at, as_of=snapshot['as_of'], window=window), self.assertRaises(ValueError):
                build_rule_prediction(event, snapshot, window_s=window)

    def test_closed_export_skips_window_at_close_and_cuts_off_future_readings(self):
        def reading(second, pm25, voc):
            return {'home_id': 'H01', 'room_id': 'R01', 'node_id': 'N01', 'time_synced': True,
                    'timestamp': timestamp(second), 'pm25': pm25, 'voc_raw': voc,
                    'co2': 600, 'scd40_sample_at': timestamp(second),
                    'sensor_flags': {'sds011': 'ok', 'sgp40': 'ok', 'scd40': 'ok'}}

        readings = [reading(-1, 10, 20000)] + [reading(i, 30, 19500) for i in range(33)]
        requests = list(closed_event_requests(self.event, iter(readings)))
        self.assertEqual([next(iter(item)) for item in requests], [
            'event_create_request', 'prediction_create_request', 'event_patch_request', 'final_prediction_request',
        ])
        early = requests[1]['prediction_create_request']
        self.assertEqual(early['source_label'], 'cleaning')
        self.assertEqual(early['window_s'], 30)
        changed = list(closed_event_requests(self.event, [*readings, reading(33, 999, 60000)]))
        self.assertEqual(changed[1]['prediction_create_request'], early)
        self.assertNotEqual(changed[-1], requests[-1])

    def test_replay_requests_and_multisensor_readings_match_contract_schema(self):
        schema = json.loads(SCHEMA.read_text(encoding='utf-8'))
        definitions = {
            'event_create_request': 'eventCreate', 'event_patch_request': 'eventPatch',
            'prediction_create_request': 'predictionCreate', 'final_prediction_request': 'predictionCreate',
        }
        validators = {key: Draft202012Validator({**schema, '$ref': f'#/$defs/{name}'})
                      for key, name in definitions.items()}
        telemetry = Draft202012Validator({**schema, '$ref': '#/$defs/telemetry'})
        for reading in replay_readings(include_multisensor=True):
            telemetry.validate(reading)

        with patch('sys.argv', ['replay', '--baseline']), redirect_stdout(io.StringIO()) as stdout:
            main()
        groups = {}
        for line in stdout.getvalue().splitlines():
            request, = json.loads(line).items()
            name, body = request
            validators[name].validate(body)
            if name == 'event_create_request':
                groups[body['node_id']] = []
            groups[next(reversed(groups))].append((name, body))

        self.assertEqual(list(groups), ['demo-spike', 'demo-multisensor'])
        cases = {'demo-spike': ([None], 'unknown'), 'demo-multisensor': ([30, 60, 120, None], 'frying')}
        for node_id, (windows, label) in cases.items():
            with self.subTest(node_id=node_id):
                event, *requests = groups[node_id]
                detected = parse_timestamp(event[1]['detected_at'])
                patch_body = dict(requests)['event_patch_request']
                predictions = [body for name, body in requests
                               if name in ('prediction_create_request', 'final_prediction_request')]
                self.assertEqual([prediction['window_s'] for prediction in predictions], windows)
                for prediction in predictions:
                    self.assertEqual(prediction['source_label'], label)
                    self.assertEqual(prediction['method'], 'rule')
                    self.assertEqual(prediction['model_version'], 'rule-v2')
                    self.assertIsNone(prediction['confidence'])
                    self.assertIsNone(prediction['review_of_prediction_id'])
                    self.assertEqual(prediction['features']['as_of'], prediction['as_of'])
                    if prediction['window_s'] is not None:
                        self.assertEqual(parse_timestamp(prediction['as_of']),
                                         detected + timedelta(seconds=prediction['window_s']))
                self.assertEqual(predictions[-1]['features'], patch_body['features'])
                self.assertEqual(predictions[-1]['as_of'], patch_body['end_at'])


if __name__ == '__main__':
    unittest.main()

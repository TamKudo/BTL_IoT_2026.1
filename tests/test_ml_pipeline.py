"""Independent ML-09 training and real RF -> backend -> API checks."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch

import numpy as np
import test_ml_dataset as dataset_tests
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database
from backend.app.services.ingest import register_home, register_node
from backend.app.workers.mqtt_client import MqttIngestBridge
from ml.dataset import ROOT, write_dataset
from ml.detector import DetectedEvent
from ml.pipeline import build_rf_prediction, create_pipeline, load_model
from ml.readings import format_timestamp, parse_timestamp
from ml.runtime_model import MODEL_VERSION, RF_PARAMS, main, train_runtime
from ml.train import write_run


class MLPipelineTest(unittest.TestCase):
    def setUp(self):
        self.fixture = dataset_tests.MLDatasetTest()
        self.fixture.setUp()
        # A single-class RF cannot estimate competing source probabilities.
        self.fixture.labels[3]['source_label'] = 'incense'
        self.fixture.write_export()
        self.addCleanup(self.fixture.doCleanups)
        self.prepared = self.fixture.directory.parent / 'prepared'
        self.model_dir = self.fixture.directory.parent / 'runtime_model'
        metadata, samples = self.fixture.prepare()
        write_dataset(self.prepared, metadata, samples)
        self.metadata = metadata
        parameter_patch = patch.dict(RF_PARAMS, n_estimators=8)
        parameter_patch.start()
        self.addCleanup(parameter_patch.stop)
        self.bundle, self.report = train_runtime(self.prepared, self.fixture.directory)
        write_run(self.model_dir, self.bundle, self.report, [])

    def test_training_clock_train_only_and_repeatability(self):
        second, report = train_runtime(self.prepared, self.fixture.directory)
        self.assertEqual(report, self.report)
        self.assertEqual(report['prediction_clock'], 'detected_at')
        for tag, model in self.bundle['models'].items():
            self.assertEqual(set(model['training_event_ids']), set(self.metadata['split']['train_event_ids']))
            self.assertTrue(set(model['training_event_ids']).isdisjoint(self.metadata['split']['test_event_ids']))
            np.testing.assert_array_equal(model['pipeline']['imputer'].statistics_,
                                          second['models'][tag]['pipeline']['imputer'].statistics_)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['--input', str(self.prepared), '--export', str(self.fixture.directory),
                                   '--out', str(self.model_dir)]), 0)

    def test_loaded_classifier_score_and_contract(self):
        loaded = load_model(self.model_dir)
        event_row = next(row for row in self.metadata['events'] if row['eligible'])
        event = DetectedEvent(**{name: event_row[name] for name in DetectedEvent.__dataclass_fields__})
        from ml.features import extract_features
        as_of = format_timestamp(parse_timestamp(event.detected_at) + timedelta(seconds=30))
        snapshot = extract_features(event, self.fixture.readings, as_of=as_of)
        prediction = build_rf_prediction(loaded, event, snapshot, window_s=30)
        self.assertEqual(prediction['method'], 'rf')
        self.assertGreaterEqual(prediction['confidence'], 0)
        self.assertLessEqual(prediction['confidence'], 1)
        self.assertEqual(prediction['decision_status'], 'uncertain')
        self.assertIn(prediction['source_label'], {'frying', 'incense'})
        schema = json.loads((ROOT / 'contracts/v1.schema.json').read_bytes())
        Draft202012Validator({**schema, '$ref': '#/$defs/predictionCreate'}).validate(prediction)
        snapshot['values']['valid_sample_ratio'] = 0.2
        self.assertEqual(build_rf_prediction(loaded, event, snapshot, window_s=30)['source_label'], 'unknown')
        snapshot['values']['valid_sample_ratio'] = 1.0
        snapshot['values']['pm25_peak'] = None
        self.assertEqual(build_rf_prediction(loaded, event, snapshot, window_s=30)['source_label'], 'unknown')
        with self.assertRaises(ValueError):
            build_rf_prediction(loaded, event, snapshot, window_s=True)

    def test_reject_corrupt_artifact_wrong_clock_and_stale_features(self):
        path = self.model_dir / 'report.json'
        original = json.loads(path.read_bytes())
        for mutation in ('hash', 'clock', 'features', 'dependency', 'policy'):
            report = deepcopy(original)
            if mutation == 'hash':
                report['artifacts']['model.joblib'] = 'bad'
            elif mutation == 'clock':
                report['prediction_clock'] = 'label_start'
            elif mutation == 'features':
                report['feature_code_sha256']['ml/features.py'] = 'bad'
            elif mutation == 'dependency':
                report['dependencies']['scikit-learn'] = '0.0'
            else:
                report['decision_policy']['min_score'] = 0.1
            path.write_text(json.dumps(report), encoding='utf-8')
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                load_model(self.model_dir)
        with self.assertRaises(FileNotFoundError):
            create_pipeline(model_path=self.model_dir / 'missing')

    def test_model_mode_mqtt_bridge_to_api_stores_real_rf(self):
        db = Database(':memory:')
        self.addCleanup(db.close)
        db.init_schema()
        register_home(db, 'H01', 'Synthetic test')
        register_node(db, 'N01', 'H01', 'R01')
        settings = Settings(ml_pipeline_mode='model', ml_model_path=str(self.model_dir), llm_review_mode='mock',
                            api_tokens={'test-user': TokenInfo('test-user', 'user', frozenset({'H01'}))})
        app = create_app(settings, db)
        bridge = MqttIngestBridge(db, settings, on_reading=app.state.ml_orchestrator.enqueue_reading)
        with TestClient(app) as http:
            for row in self.fixture.readings:
                if row['boot_id'] != 'B000':
                    continue
                packet = {key: value for key, value in row.items() if key != 'received_at'}
                result = bridge.handle_message('iot/v1/H01/N01/telemetry', json.dumps(packet),
                                               received_at=packet['timestamp'])
                self.assertEqual(result.status, 'inserted')
            self.assertTrue(app.state.ml_orchestrator.wait_idle(5))
            headers = {'Authorization': 'Bearer test-user'}
            events = http.get('/api/v1/events', params={'home_id': 'H01'}, headers=headers).json()['items']
            self.assertEqual(len(events), 1)
            detail = http.get('/api/v1/events/' + events[0]['event_id'], headers=headers).json()
            self.assertEqual(detail['status'], 'closed')
            predictions = [item for item in detail['predictions'] if item['method'] == 'rf']
            self.assertEqual({item['window_s'] for item in predictions}, {30, 60, 120, None})
            self.assertTrue(all(0 <= item['confidence'] <= 1 for item in predictions))
            self.assertTrue(all(item['model_version'] == MODEL_VERSION for item in predictions))
            self.assertTrue(all(item['source_label'] in {'frying', 'incense'} for item in predictions))
            self.assertEqual(sum(item['method'] == 'llm' for item in detail['predictions']),
                             sum(item['decision_status'] == 'uncertain' for item in predictions))
            schema = json.loads((ROOT / 'contracts/v1.schema.json').read_bytes())
            Draft202012Validator({**schema, '$ref': '#/$defs/event'}).validate(detail)

    def test_training_rejects_different_export_or_output_over_source(self):
        path = self.fixture.directory / 'manifest.json'
        manifest = json.loads(path.read_bytes())
        manifest['dataset_version'] = 'other-version'
        path.write_text(json.dumps(manifest), encoding='utf-8')
        with self.assertRaises(ValueError):
            train_runtime(self.prepared, self.fixture.directory)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['--input', str(self.prepared), '--export', str(self.fixture.directory), '--out', str(self.prepared)])


if __name__ == '__main__':
    unittest.main()

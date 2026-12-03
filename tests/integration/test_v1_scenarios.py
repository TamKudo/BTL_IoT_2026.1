"""Automated Contract v1 integration scenarios 1..6 (see tests/integration/README.md).

Exercises real cross-module boundaries together:
- MQTT ingest bridge (`backend.app.workers.mqtt_client.MqttIngestBridge`)
- SQLite WAL storage + REST `/api/v1` & `/internal/v1` FastAPI app
- ML-01 reading loader (`ml.readings`)
- LLM mock reviewer & prompt guide (`llm.mock_reviewer`, `llm.prompt`)
- Weekly exposure calculator (`backend.reports.weekly_calculator`)
- Shared JSON Schema v1 (`contracts/v1.schema.json`) & fixtures (`contracts/fixtures/`)
"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database
from backend.app.schemas import FeatureValues, ReadingOut
from backend.app.services.ingest import register_home, register_node
from backend.app.workers.mqtt_client import MqttIngestBridge
from backend.reports.weekly_calculator import calculate_and_store_weekly_reports
from llm.mock_reviewer import MODEL_VERSION as MOCK_LLM_VERSION
from llm.mock_reviewer import mock_review
from llm.prompt import FEATURE_GUIDE
from ml.readings import MEASUREMENT_FIELDS, clean_readings

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
TEL_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json').read_text(encoding='utf-8'))
REST_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'rest_api.json').read_text(encoding='utf-8'))
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))

FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_v1_def(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} schema errors: ' + '; '.join(e.message for e in errors))


def _encode(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode('utf-8')


class TestContractV1IntegrationScenarios(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.quarantine_path = Path(self._tmp.name) / 'quarantine.jsonl'
        self.settings = Settings(
            quarantine_log_path=str(self.quarantine_path),
            llm_timeout_s=2.0,
            api_tokens={
                'tok-h01': TokenInfo('u1', 'user', frozenset({'H01'})),
                'tok-h02': TokenInfo('u2', 'user', frozenset({'H02'})),
                'tok-bot': TokenInfo('bot1', 'bot', frozenset({'H01'})),
                'tok-svc': TokenInfo('s1', 'service', frozenset({'*'})),
            },
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1 (Integration)')
        register_home(self.db, 'H02', 'Home 2 (Isolation)')
        register_node(self.db, 'N01', 'H01', 'R01', is_reference=True)
        register_node(self.db, 'N03', 'H01', 'R02', is_reference=True)
        register_node(self.db, 'N02', 'H02', 'R01', is_reference=True)

        self.ml_dispatched: list[ReadingOut] = []
        self.bridge = MqttIngestBridge(self.db, self.settings, on_reading=self.ml_dispatched.append)
        self.app = create_app(self.settings, self.db, llm_reviewer=mock_review)
        self.client = TestClient(self.app, raise_server_exceptions=False)

        self.h01_hdr = {'Authorization': 'Bearer tok-h01'}
        self.h02_hdr = {'Authorization': 'Bearer tok-h02'}
        self.bot_hdr = {'Authorization': 'Bearer tok-bot'}
        self.svc_hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.client.close()
        self.db.close()
        self._tmp.cleanup()

    def test_scenario_1_mqtt_dedup_and_unsynced_isolation(self) -> None:
        """Kịch bản 1: Duplicate telemetry stored once; unsynced stored separately, excluded from API & ML."""
        topic = 'iot/v1/H01/N01/telemetry'
        r1 = self.bridge.handle_message(topic, _encode(TEL_FX['valid']), retained=False)
        r2 = self.bridge.handle_message(topic, _encode(TEL_FX['duplicate']), retained=False)
        r3 = self.bridge.handle_message(topic, _encode(TEL_FX['unsynced']), retained=False)

        self.assertEqual(r1.status, 'inserted')
        self.assertEqual(r2.status, 'duplicate')
        self.assertEqual(r3.status, 'unsynced')

        # Public readings API returns ONLY the 1 synced reading, never the duplicate or unsynced row.
        resp = self.client.get('/api/v1/readings?home_id=H01&node_id=N01', headers=self.h01_hdr)
        self.assertEqual(resp.status_code, 200)
        items = resp.json()['items']
        self.assertEqual(len(items), 1)
        _assert_v1_def(items[0], 'reading')
        self.assertEqual(items[0]['seq'], 120)

        # Realtime ML callback received ONLY the 1 valid synced reading.
        self.assertEqual(len(self.ml_dispatched), 1)
        self.assertEqual(self.ml_dispatched[0].seq, 120)

        # Unsynced packet IS stored separately in SQLite (time_synced=0, timestamp=NULL).
        with self.db.read() as conn:
            total_rows = conn.execute('SELECT COUNT(*) FROM sensor_readings').fetchone()[0]
            unsynced_rows = conn.execute(
                'SELECT COUNT(*) FROM sensor_readings WHERE time_synced = 0 AND timestamp IS NULL'
            ).fetchone()[0]
        self.assertEqual(total_rows, 2)
        self.assertEqual(unsynced_rows, 1)

        # ML-01 offline cleaner agrees with backend on dedup + unsynced counts.
        ml_res = clean_readings([TEL_FX['valid'], TEL_FX['duplicate'], TEL_FX['unsynced']])
        self.assertEqual(ml_res.summary['valid_readings'], 1)
        self.assertEqual(ml_res.summary['duplicates'], 1)
        self.assertEqual(ml_res.summary['without_timestamp'], 1)

    def test_scenario_2_status_online_then_lwt_offline(self) -> None:
        """Kịch bản 2: Status online + telemetry -> online=true, LWT -> online=false for the exact node."""
        st_init = self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr)
        self.assertEqual(st_init.status_code, 200)
        self.assertFalse(st_init.json()['online'])
        _assert_v1_def(st_init.json(), 'nodeStatus')

        # Retained online alone must wait for fresh telemetry confirmation.
        self.bridge.handle_message('iot/v1/H01/N01/status', _encode(TEL_FX['status_online']), retained=True)
        self.assertFalse(self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr).json()['online'])

        # Live status online + fresh telemetry confirms N01 online while N03 stays offline.
        self.bridge.handle_message('iot/v1/H01/N01/status', _encode(TEL_FX['status_online']), retained=False)
        self.bridge.handle_message('iot/v1/H01/N01/telemetry', _encode(TEL_FX['valid']), retained=False)

        st_on = self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr).json()
        _assert_v1_def(st_on, 'nodeStatus')
        self.assertTrue(st_on['online'])
        self.assertEqual(st_on['boot_id'], 'B001')
        self.assertEqual(st_on['sensor_flags'], {'sds011': 'ok', 'sgp40': 'ok', 'scd40': 'ok'})
        self.assertFalse(self.client.get('/api/v1/nodes/N03/status', headers=self.h01_hdr).json()['online'])

        # LWT offline immediately marks N01 offline.
        self.bridge.handle_message('iot/v1/H01/N01/status', _encode(TEL_FX['status_lwt']), retained=False)
        st_off = self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr).json()
        _assert_v1_def(st_off, 'nodeStatus')
        self.assertFalse(st_off['online'])
        self.assertIsNotNone(st_off['last_seen_at'])

    def test_scenario_3_label_lifecycle_revision_409_range_and_home_rbac(self) -> None:
        """Kịch bản 3: Create -> complete -> edit label; stale revision returns 409; range & home RBAC."""
        create_res = self.client.post(
            '/api/v1/labels',
            headers={**self.bot_hdr, 'Idempotency-Key': 'integ-lbl-1'},
            json=REST_FX['label_create_request'],
        )
        self.assertEqual(create_res.status_code, 201)
        created = create_res.json()
        _assert_v1_def(created, 'label')
        label_id = created['label_id']
        self.assertEqual((created['state'], created['revision']), ('active', 1))

        # Complete session (revision 1 -> 2).
        done_res = self.client.patch(
            f'/api/v1/labels/{label_id}',
            headers=self.bot_hdr,
            json=REST_FX['label_patch_request'],
        )
        self.assertEqual(done_res.status_code, 200)
        done = done_res.json()
        _assert_v1_def(done, 'label')
        self.assertEqual((done['state'], done['revision']), ('completed', 2))

        # Edit completed session with latest revision (revision 2 -> 3).
        edit_res = self.client.patch(
            f'/api/v1/labels/{label_id}',
            headers=self.bot_hdr,
            json={'revision': 2, 'source_label': 'frying', 'label_quality': 'uncertain'},
        )
        self.assertEqual(edit_res.status_code, 200)
        edited = edit_res.json()
        self.assertEqual((edited['source_label'], edited['label_quality'], edited['revision']), ('frying', 'uncertain', 3))

        # PATCH with stale revision (2) must return 409 CONFLICT.
        stale_res = self.client.patch(
            f'/api/v1/labels/{label_id}',
            headers=self.bot_hdr,
            json={'revision': 2, 'details': 'Stale overwrite attempt'},
        )
        self.assertEqual(stale_res.status_code, 409)
        self.assertEqual(stale_res.json()['error']['code'], 'CONFLICT')
        _assert_v1_def(stale_res.json(), 'error')

        # Range overlap query includes matching window and excludes disjoint window.
        in_range = self.client.get(
            '/api/v1/labels?home_id=H01&from=2026-11-26T01:01:00Z&to=2026-11-26T01:03:00Z',
            headers=self.h01_hdr,
        )
        self.assertEqual(in_range.status_code, 200)
        self.assertEqual([item['label_id'] for item in in_range.json()['items']], [label_id])

        out_range = self.client.get(
            '/api/v1/labels?home_id=H01&from=2026-11-26T02:00:00Z&to=2026-11-26T03:00:00Z',
            headers=self.h01_hdr,
        )
        self.assertEqual(out_range.status_code, 200)
        self.assertEqual(out_range.json()['items'], [])

        # Home isolation: H02 token blocked from H01 labels on GET and PATCH.
        self.assertEqual(self.client.get('/api/v1/labels?home_id=H01', headers=self.h02_hdr).status_code, 403)
        self.assertEqual(
            self.client.patch(
                f'/api/v1/labels/{label_id}', headers=self.h02_hdr, json={'revision': 3, 'details': 'x'}
            ).status_code,
            403,
        )

    def test_scenario_4_idempotent_event_prediction_and_real_mock_llm_review(self) -> None:
        """Kịch bản 4: Idempotent event/prediction retry + real mock_review keeping ML and LLM separate."""
        # Create event twice with same Idempotency-Key -> 201 then 200 with identical event_id.
        ev1 = self.client.post(
            '/internal/v1/events',
            headers={**self.svc_hdr, 'Idempotency-Key': 'integ-ev-1'},
            json=EVENT_FX['event_create_request'],
        )
        ev2 = self.client.post(
            '/internal/v1/events',
            headers={**self.svc_hdr, 'Idempotency-Key': 'integ-ev-1'},
            json=EVENT_FX['event_create_request'],
        )
        self.assertEqual((ev1.status_code, ev2.status_code), (201, 200))
        event_id = ev1.json()['event_id']
        self.assertEqual(ev2.json()['event_id'], event_id)

        # Create ML prediction twice with same Idempotency-Key -> 201 then 200 with identical prediction_id.
        p1 = self.client.post(
            f'/internal/v1/events/{event_id}/predictions',
            headers={**self.svc_hdr, 'Idempotency-Key': 'integ-pred-1'},
            json=EVENT_FX['prediction_create_request'],
        )
        p2 = self.client.post(
            f'/internal/v1/events/{event_id}/predictions',
            headers={**self.svc_hdr, 'Idempotency-Key': 'integ-pred-1'},
            json=EVENT_FX['prediction_create_request'],
        )
        self.assertEqual((p1.status_code, p2.status_code), (201, 200))
        ml_pred_id = p1.json()['prediction_id']
        self.assertEqual(p2.json()['prediction_id'], ml_pred_id)

        # Run real LLM mock reviewer via /internal/v1/llm/review.
        review_req = {
            **EVENT_FX['llm_review_request'],
            'event_id': event_id,
            'review_of_prediction_id': ml_pred_id,
        }
        review_res = self.client.post('/internal/v1/llm/review', headers=self.svc_hdr, json=review_req)
        self.assertEqual(review_res.status_code, 200)
        review_body = review_res.json()
        _assert_v1_def(review_body, 'llmReviewResponse')
        self.assertEqual(review_body['model_version'], MOCK_LLM_VERSION)
        self.assertEqual(review_body['source_label'], 'unknown')
        self.assertIsNotNone(review_body['follow_up_question'])

        # Save LLM review prediction referencing original ML prediction.
        llm_pred_req = {
            'window_s': 60,
            'as_of': EVENT_FX['prediction_create_request']['as_of'],
            'feature_version': 'features_v1',
            'features': EVENT_FX['prediction_create_request']['features'],
            'source_label': review_body['source_label'],
            'confidence': None,
            'model_version': review_body['model_version'],
            'method': 'llm',
            'decision_status': review_body['decision_status'],
            'review_of_prediction_id': ml_pred_id,
            'explanation': review_body['explanation'],
            'follow_up_question': review_body['follow_up_question'],
        }
        llm_save = self.client.post(
            f'/internal/v1/events/{event_id}/predictions',
            headers={**self.svc_hdr, 'Idempotency-Key': 'integ-pred-llm-1'},
            json=llm_pred_req,
        )
        self.assertEqual(llm_save.status_code, 201)
        llm_pred_id = llm_save.json()['prediction_id']

        # User answers follow-up question via Bot confirmation endpoint without touching ML/LLM or ground truth.
        conf_post = self.client.post(
            f'/api/v1/predictions/{llm_pred_id}/confirmation',
            headers={**self.bot_hdr, 'Idempotency-Key': 'integ-confirm-1'},
            json={'answer': '4-6'},
        )
        self.assertEqual(conf_post.status_code, 201)
        conf_get = self.client.get(f'/api/v1/predictions/{llm_pred_id}/confirmation', headers=self.h01_hdr)
        self.assertEqual(conf_get.status_code, 200)
        self.assertEqual(conf_get.json()['confirmation']['answer'], '4-6')

        # Verify event detail strictly matches v1 schema and preserves BOTH ML and LLM predictions.
        detail = self.client.get(f'/api/v1/events/{event_id}', headers=self.h01_hdr)
        self.assertEqual(detail.status_code, 200)
        detail_body = detail.json()
        _assert_v1_def(detail_body, 'event')
        self.assertEqual(len(detail_body['predictions']), 2)
        ml_out, llm_out = detail_body['predictions']
        self.assertEqual((ml_out['prediction_id'], ml_out['method'], ml_out['source_label']), (ml_pred_id, 'rf', 'occupied_room'))
        self.assertEqual((llm_out['prediction_id'], llm_out['method'], llm_out['review_of_prediction_id']), (llm_pred_id, 'llm', ml_pred_id))
        self.assertIsNone(llm_out['confidence'])

        with self.db.read() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM detected_events').fetchone()[0], 1)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0], 2)

    def test_scenario_5_dashboard_missing_samples_null_confidence_and_weekly_report(self) -> None:
        """Kịch bản 5: Missing node reading (404 NO_READING), null sensors, null confidence & sparse weekly report."""
        # Node N03 has no readings yet -> 404 NO_READING and null sensor_flags.
        r_no_reading = self.client.get('/api/v1/nodes/N03/latest', headers=self.h01_hdr)
        self.assertEqual(r_no_reading.status_code, 404)
        self.assertEqual(r_no_reading.json()['error']['code'], 'NO_READING')
        _assert_v1_def(r_no_reading.json(), 'error')

        # N01 receives sensor_unavailable (all measurements null) + 1 valid reading.
        self.bridge.handle_message('iot/v1/H01/N01/telemetry', _encode(TEL_FX['valid']), retained=False)
        self.bridge.handle_message('iot/v1/H01/N01/telemetry', _encode(TEL_FX['sensor_unavailable']), retained=False)

        latest = self.client.get('/api/v1/nodes/N01/latest', headers=self.h01_hdr)
        self.assertEqual(latest.status_code, 200)
        latest_body = latest.json()
        _assert_v1_def(latest_body, 'reading')
        for field in MEASUREMENT_FIELDS:
            self.assertIsNone(latest_body[field], f'{field} must stay null, never 0')

        # Create closed event with final prediction having confidence=null & source_label='unknown'.
        ev_id = self.client.post(
            '/internal/v1/events', headers=self.svc_hdr, json=EVENT_FX['event_create_request']
        ).json()['event_id']
        self.client.patch(
            f'/internal/v1/events/{ev_id}', headers=self.svc_hdr, json=EVENT_FX['event_patch_request']
        )
        self.client.post(
            f'/internal/v1/events/{ev_id}/predictions',
            headers=self.svc_hdr,
            json=EVENT_FX['final_prediction_request'],
        )

        ev_list = self.client.get('/api/v1/events?home_id=H01', headers=self.h01_hdr)
        self.assertEqual(ev_list.status_code, 200)
        summary = ev_list.json()['items'][0]
        _assert_v1_def(summary, 'eventSummary')
        self.assertIsNone(summary['latest_prediction']['confidence'])
        self.assertEqual(summary['latest_prediction']['source_label'], 'unknown')

        # Before weekly report calculation -> 404 NO_REPORT.
        no_rpt = self.client.get('/api/v1/reports/weekly?home_id=H01&week_start=2026-11-23', headers=self.h01_hdr)
        self.assertEqual(no_rpt.status_code, 404)
        self.assertEqual(no_rpt.json()['error']['code'], 'NO_REPORT')
        _assert_v1_def(no_rpt.json(), 'error')

        # Run weekly_calculator on sparse data (1 valid second out of 100 expected -> coverage=0.01 < 0.7).
        recommender_called = False

        def dummy_recommender(_stats: dict[str, Any]) -> list[str]:
            nonlocal recommender_called
            recommender_called = True
            return ['Should be skipped due to low coverage']

        calculate_and_store_weekly_reports(
            self.db,
            home_id='H01',
            week_start='2026-11-23',
            expected_seconds=100,
            generated_at='2026-11-30T01:00:00Z',
            recommender=dummy_recommender,
        )
        self.assertFalse(recommender_called)

        rpt_room = self.client.get(
            '/api/v1/reports/weekly?home_id=H01&room_id=R01&week_start=2026-11-23', headers=self.h01_hdr
        )
        self.assertEqual(rpt_room.status_code, 200)
        rpt_body = rpt_room.json()
        _assert_v1_def(rpt_body, 'weeklyReport')
        self.assertEqual(rpt_body['coverage_ratio'], 0.01)
        self.assertEqual(rpt_body['recommendations'], [])
        self.assertEqual(rpt_body['unclassified_duration_s'], 1)
        self.assertEqual(rpt_body['by_source'][0]['pm25_integral_ug_min_m3'], 0.2)  # 12.0 / 60

        rpt_home = self.client.get('/api/v1/reports/weekly?home_id=H01&week_start=2026-11-23', headers=self.h01_hdr)
        self.assertEqual(rpt_home.status_code, 200)
        _assert_v1_def(rpt_home.json(), 'weeklyReport')
        self.assertIsNone(rpt_home.json()['room_id'])
        self.assertEqual(rpt_home.json()['coverage_ratio'], 0.005)  # 1 / (100 + 100) across R01 + R02

    def test_scenario_6_sgp40_telemetry_rejects_legacy_nox_and_ml_11_features(self) -> None:
        """Kịch bản 6: Valid SGP40 telemetry succeeds; legacy sgp41/nox_raw/nox_raw_delta rejected; 11 features sync."""
        topic = 'iot/v1/H01/N01/telemetry'

        # 1. Valid SGP40 telemetry (voc_raw present, sensor_flags.sgp40='ok', no nox_raw).
        ok_res = self.bridge.handle_message(topic, _encode(TEL_FX['valid']), retained=False)
        self.assertEqual(ok_res.status, 'inserted')

        # 2. Legacy SGP41/NOx telemetry packets must be rejected and quarantined.
        legacy_nox = {**copy.deepcopy(TEL_FX['reboot']), 'nox_raw': 14000}
        legacy_flag = {
            **copy.deepcopy(TEL_FX['reboot']),
            'seq': 2,
            'sensor_flags': {'sds011': 'ok', 'sgp41': 'ok', 'scd40': 'ok'},
        }
        res_nox = self.bridge.handle_message(topic, _encode(legacy_nox), retained=False)
        res_flag = self.bridge.handle_message(topic, _encode(legacy_flag), retained=False)
        self.assertEqual(res_nox.status, 'rejected')
        self.assertEqual(res_flag.status, 'rejected')

        quarantine_lines = [
            json.loads(line)
            for line in self.quarantine_path.read_text(encoding='utf-8').splitlines()
            if line.strip()
        ]
        self.assertEqual(len(quarantine_lines), 2)
        self.assertTrue(all(entry['reason'] == 'SCHEMA_ERROR' for entry in quarantine_lines))

        # 3. API readings returns only valid SGP40 record with voc_raw and no nox_raw.
        readings = self.client.get('/api/v1/readings?home_id=H01', headers=self.h01_hdr).json()['items']
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0]['voc_raw'], 25000)
        self.assertNotIn('nox_raw', readings[0])
        self.assertEqual(readings[0]['sensor_flags']['sgp40'], 'ok')

        # 4. Internal event/prediction endpoints reject legacy nox_raw_delta in features_v1.
        ev_id = self.client.post(
            '/internal/v1/events', headers=self.svc_hdr, json=EVENT_FX['event_create_request']
        ).json()['event_id']

        bad_patch = copy.deepcopy(EVENT_FX['event_patch_request'])
        bad_patch['features']['values']['nox_raw_delta'] = None
        self.assertEqual(
            self.client.patch(f'/internal/v1/events/{ev_id}', headers=self.svc_hdr, json=bad_patch).status_code,
            400,
        )

        bad_pred = copy.deepcopy(EVENT_FX['prediction_create_request'])
        bad_pred['features']['values']['nox_raw_delta'] = None
        self.assertEqual(
            self.client.post(
                f'/internal/v1/events/{ev_id}/predictions', headers=self.svc_hdr, json=bad_pred
            ).status_code,
            400,
        )

        # 5. ML-01 cleaner & cross-module 11-feature contract alignment (Contract == Backend == LLM).
        self.assertNotIn('nox_raw', MEASUREMENT_FIELDS)
        cleaned = clean_readings(readings)
        self.assertEqual(cleaned.summary['valid_readings'], 1)
        ml_row = cleaned.by_node['N01'][0]
        self.assertEqual(ml_row['voc_raw'], 25000)
        self.assertNotIn('nox_raw', ml_row)

        contract_features = set(SCHEMA['$defs']['featureSnapshot']['properties']['values']['required'])
        backend_features = set(FeatureValues.model_fields)
        llm_features = set(FEATURE_GUIDE)
        self.assertEqual(len(contract_features), 11)
        self.assertNotIn('nox_raw_delta', contract_features)
        self.assertEqual(contract_features, backend_features)
        self.assertEqual(contract_features, llm_features)


if __name__ == '__main__':
    unittest.main()

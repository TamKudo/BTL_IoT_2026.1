"""HTTP API integration tests for Week 1 Slice 5B: events, reports, /internal/v1, CORS & seed."""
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
from backend.app.services.ingest import register_home, register_node
from backend.scripts.seed_fixtures import seed_fixtures

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
REST_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'rest_api.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_schema(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


def _assert_event_page(instance: dict[str, Any]) -> None:
    page_schema = {
        **SCHEMA,
        'type': 'object',
        'properties': {
            'items': {'type': 'array', 'items': {'$ref': '#/$defs/eventSummary'}},
            'next_cursor': {'anyOf': [{'type': 'string'}, {'type': 'null'}]},
        },
        'required': ['items', 'next_cursor'],
        'additionalProperties': False,
    }
    validator = Draft202012Validator(page_schema, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError('Page[eventSummary] errors: ' + '; '.join(e.message for e in errors))


class TestApiEventsReportsInternalAndSeed(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            llm_timeout_s=0.2,
            api_tokens={
                'tok-h01': TokenInfo('u1', 'user', frozenset({'H01'})),
                'tok-h02': TokenInfo('u2', 'user', frozenset({'H02'})),
                'tok-svc': TokenInfo('s1', 'service', frozenset({'*'})),
            },
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_home(self.db, 'H02', 'Home 2')
        register_node(self.db, 'N01', 'H01', 'R01')
        register_node(self.db, 'N02', 'H02', 'R01')

        self.llm_enabled = True

        def fake_reviewer(_anon: dict[str, Any]) -> dict[str, Any]:
            if not self.llm_enabled:
                raise RuntimeError('LLM offline')
            return copy.deepcopy(EVENT_FX['llm_review_response'])

        self.app = create_app(self.settings, self.db, llm_reviewer=fake_reviewer)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.h01_hdr = {'Authorization': 'Bearer tok-h01'}
        self.h02_hdr = {'Authorization': 'Bearer tok-h02'}
        self.svc_hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.client.close()
        self.db.close()
        self._tmp.cleanup()

    def test_scenario_4_http_internal_event_flow_and_rbac(self) -> None:
        # User token cannot access /internal/v1/* -> 403 FORBIDDEN.
        r_forbid = self.client.post('/internal/v1/events', json=EVENT_FX['event_create_request'], headers=self.h01_hdr)
        self.assertEqual(r_forbid.status_code, 403)
        _assert_schema(r_forbid.json(), 'error')

        # 1. Create event twice with same Idempotency-Key -> 201 then 200 with same event_id.
        r_e1 = self.client.post(
            '/internal/v1/events',
            json=EVENT_FX['event_create_request'],
            headers={**self.svc_hdr, 'Idempotency-Key': 'http-ev-1'},
        )
        self.assertEqual(r_e1.status_code, 201)
        _assert_schema(r_e1.json(), 'eventId')
        eid = r_e1.json()['event_id']

        r_e2 = self.client.post(
            '/internal/v1/events',
            json=EVENT_FX['event_create_request'],
            headers={**self.svc_hdr, 'Idempotency-Key': 'http-ev-1'},
        )
        self.assertEqual(r_e2.status_code, 200)
        self.assertEqual(r_e2.json()['event_id'], eid)

        # 2. Save ML prediction twice with same Idempotency-Key -> 201 then 200.
        r_p1 = self.client.post(
            f'/internal/v1/events/{eid}/predictions',
            json=EVENT_FX['prediction_create_request'],
            headers={**self.svc_hdr, 'Idempotency-Key': 'http-pred-1'},
        )
        self.assertEqual(r_p1.status_code, 201)
        _assert_schema(r_p1.json(), 'predictionId')
        pid1 = r_p1.json()['prediction_id']

        r_p1_retry = self.client.post(
            f'/internal/v1/events/{eid}/predictions',
            json=EVENT_FX['prediction_create_request'],
            headers={**self.svc_hdr, 'Idempotency-Key': 'http-pred-1'},
        )
        self.assertEqual(r_p1_retry.status_code, 200)
        self.assertEqual(r_p1_retry.json()['prediction_id'], pid1)

        # 3. Call /internal/v1/llm/review -> 200 OK; then simulate LLM failure -> 503.
        rev_body = {**EVENT_FX['llm_review_request'], 'event_id': eid, 'review_of_prediction_id': pid1}
        r_rev = self.client.post('/internal/v1/llm/review', json=rev_body, headers=self.svc_hdr)
        self.assertEqual(r_rev.status_code, 200)
        _assert_schema(r_rev.json(), 'llmReviewResponse')

        self.llm_enabled = False
        r_rev_fail = self.client.post('/internal/v1/llm/review', json=rev_body, headers=self.svc_hdr)
        self.assertEqual(r_rev_fail.status_code, 503)
        _assert_schema(r_rev_fail.json(), 'error')
        self.assertEqual(r_rev_fail.json()['error']['code'], 'SERVICE_UNAVAILABLE')

        # 4. Save LLM prediction + close event + save final ML prediction (confidence=null).
        llm_pred = {**EVENT_FX['llm_prediction_request'], 'review_of_prediction_id': pid1}
        r_p2 = self.client.post(f'/internal/v1/events/{eid}/predictions', json=llm_pred, headers=self.svc_hdr)
        self.assertEqual(r_p2.status_code, 201)

        r_patch = self.client.patch(
            f'/internal/v1/events/{eid}', json=EVENT_FX['event_patch_request'], headers=self.svc_hdr
        )
        self.assertEqual(r_patch.status_code, 200)
        _assert_schema(r_patch.json(), 'eventPatched')

        r_p3 = self.client.post(
            f'/internal/v1/events/{eid}/predictions',
            json=EVENT_FX['final_prediction_request'],
            headers=self.svc_hdr,
        )
        self.assertEqual(r_p3.status_code, 201)

        # 5. Public GET /api/v1/events & /events/{id} preserve both ML and LLM predictions.
        r_detail = self.client.get(f'/api/v1/events/{eid}', headers=self.h01_hdr)
        self.assertEqual(r_detail.status_code, 200)
        _assert_schema(r_detail.json(), 'event')
        self.assertEqual([p['method'] for p in r_detail.json()['predictions']], ['rf', 'llm', 'rf'])
        self.assertIsNone(r_detail.json()['predictions'][2]['confidence'])

        # Cross-home event detail -> 403.
        self.assertEqual(self.client.get(f'/api/v1/events/{eid}', headers=self.h02_hdr).status_code, 403)

        r_list = self.client.get('/api/v1/events', params={'source_label': 'unknown'}, headers=self.h01_hdr)
        self.assertEqual(r_list.status_code, 200)
        _assert_event_page(r_list.json())
        self.assertEqual(len(r_list.json()['items']), 1)

    def test_scenario_5_reports_cors_and_idempotent_seed_fixtures(self) -> None:
        # Missing weekly report -> 404 NO_REPORT.
        r_missing = self.client.get(
            '/api/v1/reports/weekly',
            params={'home_id': 'H01', 'week_start': '2026-11-23', 'room_id': 'R01'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_missing.status_code, 404)
        _assert_schema(r_missing.json(), 'error')
        self.assertEqual(r_missing.json()['error']['code'], 'NO_REPORT')

        # Run seed_fixtures TWICE to verify full idempotency.
        ids1 = seed_fixtures(self.db, self.settings)
        ids2 = seed_fixtures(self.db, self.settings)
        self.assertEqual(ids1, ids2)

        # Verify seeded weekly reports (room-level & home-wide with null coverage_ratio).
        r_room = self.client.get(
            '/api/v1/reports/weekly',
            params={'home_id': 'H01', 'week_start': '2026-11-23', 'room_id': 'R01'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_room.status_code, 200)
        _assert_schema(r_room.json(), 'weeklyReport')

        r_home = self.client.get(
            '/api/v1/reports/weekly',
            params={'home_id': 'H01', 'week_start': '2026-11-23'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_home.status_code, 200)
        _assert_schema(r_home.json(), 'weeklyReport')
        self.assertIsNone(r_home.json()['room_id'])
        self.assertIsNone(r_home.json()['coverage_ratio'])
        self.assertEqual(r_home.json()['recommendations'], [])

        # Verify seeded event has ground truth label linked and 3 predictions.
        r_ev = self.client.get(f"/api/v1/events/{ids1['event_id']}", headers=self.h01_hdr)
        self.assertEqual(r_ev.status_code, 200)
        _assert_schema(r_ev.json(), 'event')
        self.assertEqual(r_ev.json()['label_ids'], [ids1['label_completed_id']])
        self.assertEqual(len(r_ev.json()['predictions']), 3)

        # Verify CORS preflight allows local Vite frontend origin + Authorization header.
        r_cors = self.client.options(
            '/api/v1/nodes',
            headers={
                'Origin': 'http://localhost:5173',
                'Access-Control-Request-Method': 'GET',
                'Access-Control-Request-Headers': 'Authorization',
            },
        )
        self.assertEqual(r_cors.status_code, 200)
        self.assertEqual(r_cors.headers.get('access-control-allow-origin'), 'http://localhost:5173')


if __name__ == '__main__':
    unittest.main()

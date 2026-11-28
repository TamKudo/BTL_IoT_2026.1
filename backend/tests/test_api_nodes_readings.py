"""HTTP API tests for Week 1 Slice 3B: /health and /api/v1 nodes & readings."""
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
from backend.app.core.db import Database, parse_utc
from backend.app.services.ingest import (
    ingest_status,
    ingest_telemetry,
    register_home,
    register_node,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
TELEMETRY_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_schema(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


def _assert_page_schema(instance: dict[str, Any], item_def: str) -> None:
    self_schema = {
        **SCHEMA,
        'type': 'object',
        'properties': {
            'items': {'type': 'array', 'items': {'$ref': f'#/$defs/{item_def}'}},
            'next_cursor': {'anyOf': [{'type': 'string'}, {'type': 'null'}]},
        },
        'required': ['items', 'next_cursor'],
        'additionalProperties': False,
    }
    validator = Draft202012Validator(self_schema, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'Page[{item_def}] errors: ' + '; '.join(e.message for e in errors))


class TestApiNodesAndReadings(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.qlog = Path(self._tmp.name) / 'quarantine.jsonl'
        self.now_dt = parse_utc('2026-11-26T01:00:10.000Z')
        self.settings = Settings(
            quarantine_log_path=str(self.qlog),
            online_timeout_s=30,
            api_tokens={
                'tok-h01': TokenInfo('u1', 'user', frozenset({'H01'})),
                'tok-svc': TokenInfo('s1', 'service', frozenset({'*'})),
            },
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_home(self.db, 'H02', 'Home 2')
        register_node(self.db, 'N01', 'H01', 'R01')
        register_node(self.db, 'N02', 'H02', 'R01')

        self.app = create_app(self.settings, self.db, clock=lambda: self.now_dt)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.h01_hdr = {'Authorization': 'Bearer tok-h01'}
        self.svc_hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.client.close()
        self.db.close()
        self._tmp.cleanup()

    def test_health_auth_and_error_envelopes(self) -> None:
        res_health = self.client.get('/health')
        self.assertEqual(res_health.status_code, 200)
        self.assertEqual(res_health.json(), {'ok': True})

        res_unauth = self.client.get('/api/v1/nodes')
        self.assertEqual(res_unauth.status_code, 401)
        _assert_schema(res_unauth.json(), 'error')
        self.assertEqual(res_unauth.json()['error']['code'], 'UNAUTHENTICATED')

        res_forbid = self.client.get('/api/v1/nodes', params={'home_id': 'H02'}, headers=self.h01_hdr)
        self.assertEqual(res_forbid.status_code, 403)
        _assert_schema(res_forbid.json(), 'error')
        self.assertEqual(res_forbid.json()['error']['code'], 'FORBIDDEN')
        self.assertIn('Không có quyền truy cập', res_forbid.json()['error']['message'])

        res_not_found = self.client.get('/api/v1/unknown-route', headers=self.h01_hdr)
        self.assertEqual(res_not_found.status_code, 404)
        _assert_schema(res_not_found.json(), 'error')
        self.assertEqual(res_not_found.json()['error']['code'], 'NOT_FOUND')
        self.assertIn('Không tìm thấy', res_not_found.json()['error']['message'])

        # Invalid query parameter type converts FastAPI 422 -> Contract 400 VALIDATION_ERROR (Vietnamese).
        res_bad_limit = self.client.get('/api/v1/readings', params={'limit': 'abc'}, headers=self.h01_hdr)
        self.assertEqual(res_bad_limit.status_code, 400)
        _assert_schema(res_bad_limit.json(), 'error')
        self.assertEqual(res_bad_limit.json()['error']['code'], 'VALIDATION_ERROR')
        self.assertIn('số nguyên', res_bad_limit.json()['error']['message'])

    def test_nodes_listing_and_cursor_pagination(self) -> None:
        res_h01 = self.client.get('/api/v1/nodes', headers=self.h01_hdr)
        self.assertEqual(res_h01.status_code, 200)
        _assert_page_schema(res_h01.json(), 'node')
        self.assertEqual([n['node_id'] for n in res_h01.json()['items']], ['N01'])

        p1 = self.client.get('/api/v1/nodes', params={'limit': 1}, headers=self.svc_hdr)
        self.assertEqual(p1.status_code, 200)
        _assert_page_schema(p1.json(), 'node')
        cur = p1.json()['next_cursor']
        self.assertIsNotNone(cur)

        p2 = self.client.get('/api/v1/nodes', params={'limit': 1, 'cursor': cur}, headers=self.svc_hdr)
        self.assertEqual(p2.status_code, 200)
        self.assertEqual([n['node_id'] for n in p2.json()['items']], ['N02'])
        self.assertIsNone(p2.json()['next_cursor'])

        # Changing filter while reusing old cursor must return 400 VALIDATION_ERROR.
        bad_cur = self.client.get(
            '/api/v1/nodes', params={'home_id': 'H01', 'limit': 1, 'cursor': cur}, headers=self.svc_hdr
        )
        self.assertEqual(bad_cur.status_code, 400)
        _assert_schema(bad_cur.json(), 'error')

    def test_node_status_lifecycle_via_http(self) -> None:
        # Initially offline.
        st0 = self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr)
        self.assertEqual(st0.status_code, 200)
        _assert_schema(st0.json(), 'nodeStatus')
        self.assertFalse(st0.json()['online'])

        # Retained online waits for telemetry confirmation.
        ingest_status(
            self.db, self.settings, TELEMETRY_FX['status_online'],
            retained=True, received_at='2026-11-26T01:00:00.000Z',
        )
        self.assertFalse(self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr).json()['online'])

        # Telemetry confirms online; expires after >30s; LWT immediately sets offline.
        ingest_telemetry(self.db, self.settings, TELEMETRY_FX['valid'], received_at='2026-11-26T01:00:05.000Z')
        st1 = self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr)
        self.assertEqual(st1.status_code, 200)
        _assert_schema(st1.json(), 'nodeStatus')
        self.assertTrue(st1.json()['online'])
        self.assertEqual(st1.json()['sensor_flags']['pms5003'], 'ok')

        self.now_dt = parse_utc('2026-11-26T01:00:36.000Z')
        self.assertFalse(self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr).json()['online'])

        self.now_dt = parse_utc('2026-11-26T01:00:10.000Z')
        ingest_status(self.db, self.settings, TELEMETRY_FX['status_lwt'], received_at='2026-11-26T01:00:09.000Z')
        self.assertFalse(self.client.get('/api/v1/nodes/N01/status', headers=self.h01_hdr).json()['online'])

        # Cross-home node status returns 403; unknown node returns 404 NOT_FOUND.
        self.assertEqual(self.client.get('/api/v1/nodes/N02/status', headers=self.h01_hdr).status_code, 403)
        res_missing = self.client.get('/api/v1/nodes/N99/status', headers=self.h01_hdr)
        self.assertEqual(res_missing.status_code, 404)
        self.assertEqual(res_missing.json()['error']['code'], 'NOT_FOUND')

    def test_latest_and_readings_filters_pagination_and_unsynced_exclusion(self) -> None:
        # Before any synced reading -> 404 NO_READING.
        ingest_telemetry(self.db, self.settings, TELEMETRY_FX['unsynced'], received_at='2026-11-26T01:00:00.000Z')
        res_empty = self.client.get('/api/v1/nodes/N01/latest', headers=self.h01_hdr)
        self.assertEqual(res_empty.status_code, 404)
        _assert_schema(res_empty.json(), 'error')
        self.assertEqual(res_empty.json()['error']['code'], 'NO_READING')

        # Cross-home latest -> 403.
        self.assertEqual(self.client.get('/api/v1/nodes/N02/latest', headers=self.h01_hdr).status_code, 403)

        # Ingest 3 synced samples for N01 and 1 for N02.
        for i in range(3):
            pkt = copy.deepcopy(TELEMETRY_FX['valid'])
            pkt.update({
                'boot_id': 'B1',
                'seq': i,
                'timestamp': f'2026-11-26T01:00:0{i}.000Z',
                'scd40_sample_at': f'2026-11-26T01:00:0{i}.000Z',
            })
            ingest_telemetry(self.db, self.settings, pkt, received_at=f'2026-11-26T01:00:0{i}.100Z')
        pkt_h02 = copy.deepcopy(TELEMETRY_FX['valid'])
        pkt_h02.update({'home_id': 'H02', 'node_id': 'N02', 'boot_id': 'B2', 'seq': 0})
        ingest_telemetry(self.db, self.settings, pkt_h02, received_at='2026-11-26T01:00:05.000Z')

        res_latest = self.client.get('/api/v1/nodes/N01/latest', headers=self.h01_hdr)
        self.assertEqual(res_latest.status_code, 200)
        _assert_schema(res_latest.json(), 'reading')
        self.assertEqual(res_latest.json()['seq'], 2)

        # Readings endpoint supports limit/cursor & scopes to H01 only.
        r1 = self.client.get('/api/v1/readings', params={'limit': 2}, headers=self.h01_hdr)
        self.assertEqual(r1.status_code, 200)
        _assert_page_schema(r1.json(), 'reading')
        self.assertEqual([x['seq'] for x in r1.json()['items']], [2, 1])

        r2 = self.client.get(
            '/api/v1/readings', params={'limit': 2, 'cursor': r1.json()['next_cursor']}, headers=self.h01_hdr
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual([x['seq'] for x in r2.json()['items']], [0])
        self.assertIsNone(r2.json()['next_cursor'])

        # [from, to) window query using Contract aliases `from` and `to`.
        rw = self.client.get(
            '/api/v1/readings',
            params={'from': '2026-11-26T01:00:00Z', 'to': '2026-11-26T01:00:02Z'},
            headers=self.h01_hdr,
        )
        self.assertEqual(rw.status_code, 200)
        self.assertEqual([x['seq'] for x in rw.json()['items']], [1, 0])

        # Invalid time range from >= to -> 400 VALIDATION_ERROR.
        bad_range = self.client.get(
            '/api/v1/readings',
            params={'from': '2026-11-26T01:00:02Z', 'to': '2026-11-26T01:00:02Z'},
            headers=self.h01_hdr,
        )
        self.assertEqual(bad_range.status_code, 400)
        _assert_schema(bad_range.json(), 'error')


if __name__ == '__main__':
    unittest.main()

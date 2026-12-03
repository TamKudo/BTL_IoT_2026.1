"""HTTP & service tests for Week 1 Slice 4: Idempotency-Key and /api/v1/labels."""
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

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
REST_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'rest_api.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_schema(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


def _assert_label_page(instance: dict[str, Any]) -> None:
    page_schema = {
        **SCHEMA,
        'type': 'object',
        'properties': {
            'items': {'type': 'array', 'items': {'$ref': '#/$defs/label'}},
            'next_cursor': {'anyOf': [{'type': 'string'}, {'type': 'null'}]},
        },
        'required': ['items', 'next_cursor'],
        'additionalProperties': False,
    }
    validator = Draft202012Validator(page_schema, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError('Page[label] errors: ' + '; '.join(e.message for e in errors))


class TestLabelsApiAndIdempotency(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            api_tokens={
                'tok-h01': TokenInfo('u1', 'user', frozenset({'H01'})),
                'tok-h02': TokenInfo('u2', 'user', frozenset({'H02'})),
                'tok-bot': TokenInfo('b1', 'bot', frozenset({'H01', 'H02'})),
            },
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_home(self.db, 'H02', 'Home 2')
        register_node(self.db, 'N01', 'H01', 'R01')

        self.app = create_app(self.settings, self.db)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.h01_hdr = {'Authorization': 'Bearer tok-h01'}
        self.h02_hdr = {'Authorization': 'Bearer tok-h02'}
        self.bot_hdr = {'Authorization': 'Bearer tok-bot'}

    def tearDown(self) -> None:
        self.client.close()
        self.db.close()
        self._tmp.cleanup()

    def test_scenario_3_lifecycle_revision_conflict_history_and_context_replace(self) -> None:
        # 1. Create active label using official contract fixture.
        req = copy.deepcopy(REST_FX['label_create_request'])
        r_create = self.client.post('/api/v1/labels', json=req, headers=self.h01_hdr)
        self.assertEqual(r_create.status_code, 201)
        body1 = r_create.json()
        _assert_schema(body1, 'label')
        self.assertEqual(body1['state'], 'active')
        self.assertIsNone(body1['end_at'])
        self.assertEqual(body1['label_quality'], 'confirmed')
        self.assertEqual(body1['revision'], 1)
        self.assertEqual(body1['context'], {'window_open': True, 'occupancy': 3})
        label_id = body1['label_id']

        # 2. Complete session with PATCH revision=1 -> revision=2.
        r_done = self.client.patch(
            f'/api/v1/labels/{label_id}',
            json=REST_FX['label_patch_request'],
            headers=self.h01_hdr,
        )
        self.assertEqual(r_done.status_code, 200)
        body2 = r_done.json()
        _assert_schema(body2, 'label')
        self.assertEqual(body2['state'], 'completed')
        self.assertEqual(body2['end_at'], '2026-11-26T01:02:00.000Z')
        self.assertEqual(body2['revision'], 2)

        # 3. Stale revision=1 PATCH must return 409 CONFLICT.
        r_stale = self.client.patch(
            f'/api/v1/labels/{label_id}',
            json={'revision': 1, 'source_label': 'incense'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_stale.status_code, 409)
        _assert_schema(r_stale.json(), 'error')
        self.assertEqual(r_stale.json()['error']['code'], 'CONFLICT')

        # 4. Edit completed label with revision=2: context replaces whole object; omitted fields preserved.
        r_edit = self.client.patch(
            f'/api/v1/labels/{label_id}',
            json={'revision': 2, 'context': {'fan_on': True}, 'details': 'Closed window later'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_edit.status_code, 200)
        body3 = r_edit.json()
        _assert_schema(body3, 'label')
        self.assertEqual(body3['revision'], 3)
        self.assertEqual(body3['context'], {'fan_on': True})
        self.assertEqual(body3['details'], 'Closed window later')
        self.assertEqual(body3['source_label'], 'occupied_room')
        self.assertEqual(body3['end_at'], '2026-11-26T01:02:00.000Z')

        # 5. Clear nullable details explicitly to null with revision=3 -> revision=4.
        r_clear = self.client.patch(
            f'/api/v1/labels/{label_id}',
            json={'revision': 3, 'details': None},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_clear.status_code, 200)
        self.assertIsNone(r_clear.json()['details'])
        self.assertEqual(r_clear.json()['revision'], 4)

        # Verify history_json recorded revisions 1, 2, 3.
        with self.db.read() as conn:
            hist = json.loads(
                conn.execute('SELECT history_json FROM label_sessions WHERE label_id = ?', (label_id,)).fetchone()[0]
            )
        self.assertEqual([h['revision'] for h in hist], [1, 2, 3])

    def test_idempotency_key_replay_conflict_and_caller_isolation(self) -> None:
        req = copy.deepcopy(REST_FX['label_create_request'])
        hdr_k1 = {**self.h01_hdr, 'Idempotency-Key': 'key-uuid-001'}

        r1 = self.client.post('/api/v1/labels', json=req, headers=hdr_k1)
        self.assertEqual(r1.status_code, 201)

        # Exact retry returns HTTP 200 with identical label_id & payload.
        r2 = self.client.post('/api/v1/labels', json=req, headers=hdr_k1)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json(), r1.json())

        # Same key with different payload returns 409 CONFLICT.
        req_diff = copy.deepcopy(req)
        req_diff['source_label'] = 'incense'
        r_conf = self.client.post('/api/v1/labels', json=req_diff, headers=hdr_k1)
        self.assertEqual(r_conf.status_code, 409)
        _assert_schema(r_conf.json(), 'error')
        self.assertEqual(r_conf.json()['error']['code'], 'CONFLICT')

        # Different caller (bot token) can reuse the same key string independently -> 201 new label.
        r_bot = self.client.post('/api/v1/labels', json=req_diff, headers={**self.bot_hdr, 'Idempotency-Key': 'key-uuid-001'})
        self.assertEqual(r_bot.status_code, 201)
        self.assertNotEqual(r_bot.json()['label_id'], r1.json()['label_id'])

        # Blank Idempotency-Key header returns 400 VALIDATION_ERROR.
        r_blank = self.client.post('/api/v1/labels', json=req, headers={**self.h01_hdr, 'Idempotency-Key': '   '})
        self.assertEqual(r_blank.status_code, 400)
        _assert_schema(r_blank.json(), 'error')

    def test_state_transition_guards_and_cancellation(self) -> None:
        req = copy.deepcopy(REST_FX['label_create_request'])
        lbl = self.client.post('/api/v1/labels', json=req, headers=self.h01_hdr).json()
        lid = lbl['label_id']

        # Staying active with non-null end_at -> 400 VALIDATION_ERROR.
        r_bad_active = self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 1, 'end_at': '2026-11-26T01:02:00Z'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_bad_active.status_code, 400)

        # Completing with end_at <= start_at -> 400 VALIDATION_ERROR.
        r_bad_time = self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 1, 'state': 'completed', 'end_at': '2026-11-26T01:00:00Z'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_bad_time.status_code, 400)

        # Complete normally -> cannot reopen completed -> active (409 CONFLICT).
        self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 1, 'state': 'completed', 'end_at': '2026-11-26T01:05:00Z'},
            headers=self.h01_hdr,
        )
        r_reopen = self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 2, 'state': 'active', 'end_at': None},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_reopen.status_code, 409)

        # Cancel a completed label: preserves recorded end_at; further edits rejected with 409.
        r_cancel = self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 2, 'state': 'cancelled'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_cancel.status_code, 200)
        self.assertEqual(r_cancel.json()['state'], 'cancelled')
        self.assertEqual(r_cancel.json()['end_at'], '2026-11-26T01:05:00.000Z')

        r_after_cancel = self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 3, 'details': 'late edit'},
            headers=self.h01_hdr,
        )
        self.assertEqual(r_after_cancel.status_code, 409)

    def test_overlap_query_default_excludes_cancelled_pagination_and_home_auth(self) -> None:
        def _mk(home: str, room: str, src: str, start: str, hdr: dict[str, str]) -> str:
            res = self.client.post(
                '/api/v1/labels',
                json={'home_id': home, 'room_id': room, 'source_label': src, 'start_at': start, 'context': {}, 'details': None},
                headers=hdr,
            )
            self.assertEqual(res.status_code, 201)
            return res.json()['label_id']

        # Multiple concurrent sessions in same room (H01/R01).
        l_done = _mk('H01', 'R01', 'incense', '2026-11-26T01:00:00Z', self.h01_hdr)
        self.client.patch(
            f'/api/v1/labels/{l_done}',
            json={'revision': 1, 'state': 'completed', 'end_at': '2026-11-26T01:10:00Z'},
            headers=self.h01_hdr,
        )
        l_active = _mk('H01', 'R01', 'frying', '2026-11-26T01:05:00Z', self.h01_hdr)
        l_cancel = _mk('H01', 'R01', 'boiling', '2026-11-26T01:06:00Z', self.h01_hdr)
        self.client.patch(f'/api/v1/labels/{l_cancel}', json={'revision': 1, 'state': 'cancelled'}, headers=self.h01_hdr)
        l_h02 = _mk('H02', 'R01', 'cleaning', '2026-11-26T01:07:00Z', self.h02_hdr)

        # Cross-home create/patch/list blocked with 403 FORBIDDEN.
        self.assertEqual(
            self.client.post(
                '/api/v1/labels',
                json={'home_id': 'H02', 'room_id': 'R01', 'source_label': 'cleaning', 'start_at': '2026-11-26T01:00:00Z', 'context': {}, 'details': None},
                headers=self.h01_hdr,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.patch(f'/api/v1/labels/{l_h02}', json={'revision': 1, 'details': 'x'}, headers=self.h01_hdr).status_code,
            403,
        )
        self.assertEqual(self.client.get('/api/v1/labels', params={'home_id': 'H02'}, headers=self.h01_hdr).status_code, 403)

        # Default GET /labels hides cancelled and scopes to H01; sorted (start_at DESC, label_id DESC).
        r_all = self.client.get('/api/v1/labels', headers=self.h01_hdr)
        self.assertEqual(r_all.status_code, 200)
        _assert_label_page(r_all.json())
        self.assertEqual([x['label_id'] for x in r_all.json()['items']], [l_active, l_done])

        # Interval [01:10, 01:20): l_done ended at 01:10 (no overlap), l_active has end_at=null (overlaps!).
        r_after = self.client.get(
            '/api/v1/labels',
            params={'from': '2026-11-26T01:10:00Z', 'to': '2026-11-26T01:20:00Z'},
            headers=self.h01_hdr,
        )
        self.assertEqual([x['label_id'] for x in r_after.json()['items']], [l_active])

        # Interval [00:50, 01:05): l_done overlaps, l_active starts at 01:05 (exclusive to -> no overlap).
        r_before = self.client.get(
            '/api/v1/labels',
            params={'from': '2026-11-26T00:50:00Z', 'to': '2026-11-26T01:05:00Z'},
            headers=self.h01_hdr,
        )
        self.assertEqual([x['label_id'] for x in r_before.json()['items']], [l_done])

        # Cursor pagination with limit=1.
        p1 = self.client.get('/api/v1/labels', params={'limit': 1}, headers=self.h01_hdr)
        self.assertEqual([x['label_id'] for x in p1.json()['items']], [l_active])
        p2 = self.client.get('/api/v1/labels', params={'limit': 1, 'cursor': p1.json()['next_cursor']}, headers=self.h01_hdr)
        self.assertEqual([x['label_id'] for x in p2.json()['items']], [l_done])
        self.assertIsNone(p2.json()['next_cursor'])

    def test_ground_truth_sync_updates_detected_event_label_ids(self) -> None:
        # Insert an existing event in H01/R01 spanning [01:00, 01:05].
        with self.db.transaction() as conn:
            conn.execute(
                'INSERT INTO detected_events(event_id, home_id, room_id, node_id, start_at, detected_at, '
                "end_at, status, created_at, updated_at) VALUES('E001','H01','R01','N01',"
                "'2026-11-26T01:00:00.000Z','2026-11-26T01:00:03.000Z','2026-11-26T01:05:00.000Z','closed',"
                "'2026-11-26T01:00:03.000Z','2026-11-26T01:05:00.000Z')"
            )

        def _event_labels() -> list[str]:
            with self.db.read() as conn:
                raw = conn.execute("SELECT label_ids_json FROM detected_events WHERE event_id='E001'").fetchone()[0]
            return json.loads(raw)

        # Create active label -> not linked yet.
        lbl = self.client.post('/api/v1/labels', json=REST_FX['label_create_request'], headers=self.h01_hdr).json()
        lid = lbl['label_id']
        self.assertEqual(_event_labels(), [])

        # Complete label overlapping [01:00, 01:02] -> linked automatically!
        self.client.patch(f'/api/v1/labels/{lid}', json=REST_FX['label_patch_request'], headers=self.h01_hdr)
        self.assertEqual(_event_labels(), [lid])

        # Mark label_quality='uncertain' -> unlinked automatically!
        self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 2, 'label_quality': 'uncertain'},
            headers=self.h01_hdr,
        )
        self.assertEqual(_event_labels(), [])

        # Restore confirmed -> re-linked; cancel -> unlinked again.
        self.client.patch(
            f'/api/v1/labels/{lid}',
            json={'revision': 3, 'label_quality': 'confirmed'},
            headers=self.h01_hdr,
        )
        self.assertEqual(_event_labels(), [lid])
        self.client.patch(f'/api/v1/labels/{lid}', json={'revision': 4, 'state': 'cancelled'}, headers=self.h01_hdr)
        self.assertEqual(_event_labels(), [])


if __name__ == '__main__':
    unittest.main()

"""Tests for POST & GET /api/v1/predictions/{prediction_id}/confirmation (Chặng 7C)."""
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
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_schema(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


class TestPredictionConfirmationApi(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            api_tokens={
                'tok-bot': TokenInfo('bot1', 'bot', frozenset({'H01'})),
                'tok-h01': TokenInfo('u1', 'user', frozenset({'H01'})),
                'tok-h02': TokenInfo('u2', 'user', frozenset({'H02'})),
                'tok-svc': TokenInfo('s1', 'service', frozenset({'*'})),
            },
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        self.seed_ids = seed_fixtures(self.db, self.settings)
        register_home(self.db, 'H02', 'Home 2')
        register_node(self.db, 'N02', 'H02', 'R01')

        self.app = create_app(self.settings, self.db)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.bot_hdr = {'Authorization': 'Bearer tok-bot'}
        self.h01_hdr = {'Authorization': 'Bearer tok-h01'}
        self.h02_hdr = {'Authorization': 'Bearer tok-h02'}
        self.svc_hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.client.close()
        self.db.close()
        self._tmp.cleanup()

    def _create_llm_prediction(self, *, follow_up_question: str | None) -> tuple[str, str]:
        ev_res = self.client.post(
            '/internal/v1/events',
            headers=self.svc_hdr,
            json=EVENT_FX['event_create_request'],
        )
        self.assertEqual(ev_res.status_code, 201)
        event_id = ev_res.json()['event_id']

        ml_res = self.client.post(
            f'/internal/v1/events/{event_id}/predictions',
            headers=self.svc_hdr,
            json=EVENT_FX['prediction_create_request'],
        )
        self.assertEqual(ml_res.status_code, 201)
        ml_pred_id = ml_res.json()['prediction_id']

        llm_body = copy.deepcopy(EVENT_FX['llm_prediction_request'])
        llm_body['review_of_prediction_id'] = ml_pred_id
        llm_body['follow_up_question'] = follow_up_question
        llm_res = self.client.post(
            f'/internal/v1/events/{event_id}/predictions',
            headers=self.svc_hdr,
            json=llm_body,
        )
        self.assertEqual(llm_res.status_code, 201)
        return event_id, llm_res.json()['prediction_id']

    def test_range_answer_get_roundtrip_and_v1_contract_isolation(self) -> None:
        event_id = self.seed_ids['event_id']
        llm_id = self.seed_ids['prediction_llm_id']

        with self.db.read() as conn:
            labels_before = conn.execute('SELECT COUNT(*) FROM label_sessions').fetchone()[0]
            pred_before = conn.execute(
                'SELECT source_label, decision_status FROM predictions WHERE prediction_id = ?',
                (llm_id,),
            ).fetchone()

        # Before confirmation: GET returns confirmation=null.
        pre = self.client.get(f'/api/v1/predictions/{llm_id}/confirmation', headers=self.h01_hdr)
        self.assertEqual(pre.status_code, 200)
        self.assertEqual(pre.json(), {'prediction_id': llm_id, 'event_id': event_id, 'confirmation': None})

        # Bot submits range button answer with surrounding spaces trimmed cleanly.
        post_res = self.client.post(
            f'/api/v1/predictions/{llm_id}/confirmation',
            headers={**self.bot_hdr, 'Idempotency-Key': 'tg-cb-range-1'},
            json={'answer': ' 4-6 '},
        )
        self.assertEqual(post_res.status_code, 201)
        body = post_res.json()
        self.assertEqual(body['prediction_id'], llm_id)
        self.assertEqual(body['event_id'], event_id)
        conf = body['confirmation']
        self.assertEqual(conf['answer'], '4-6')
        self.assertIsNone(conf['confirmed_source_label'])
        self.assertIsNone(conf['context_patch'])
        self.assertEqual(len(conf['answered_at']), 24)
        self.assertTrue(conf['answered_at'].endswith('Z'))
        self.assertEqual(conf['recorded_at'], conf['answered_at'])

        # GET returns the exact same confirmation record.
        get_res = self.client.get(f'/api/v1/predictions/{llm_id}/confirmation', headers=self.h01_hdr)
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json(), body)

        # GET /api/v1/events/{event_id} must STILL strictly match v1.schema.json (no extra fields).
        ev_detail = self.client.get(f'/api/v1/events/{event_id}', headers=self.h01_hdr)
        self.assertEqual(ev_detail.status_code, 200)
        _assert_schema(ev_detail.json(), 'event')

        # Ground truth label_sessions and prediction source_label remain untouched.
        with self.db.read() as conn:
            labels_after = conn.execute('SELECT COUNT(*) FROM label_sessions').fetchone()[0]
            pred_after = conn.execute(
                'SELECT source_label, decision_status FROM predictions WHERE prediction_id = ?',
                (llm_id,),
            ).fetchone()
        self.assertEqual(labels_after, labels_before)
        self.assertEqual(tuple(pred_after), tuple(pred_before))

    def test_exact_integer_boolean_and_structured_context_types_preserved(self) -> None:
        # 1. Exact integer answer (4) + confirmed_source_label + context_patch + explicit answered_at.
        _, pred_int = self._create_llm_prediction(follow_up_question='Lúc đó có bao nhiêu người?')
        res_int = self.client.post(
            f'/api/v1/predictions/{pred_int}/confirmation',
            headers=self.bot_hdr,
            json={
                'answer': 4,
                'confirmed_source_label': 'occupied_room',
                'context_patch': {'occupancy': 4, 'window_open': False},
                'answered_at': '2026-11-26T01:02:15Z',
            },
        )
        self.assertEqual(res_int.status_code, 201)
        conf_int = res_int.json()['confirmation']
        self.assertIs(type(conf_int['answer']), int)
        self.assertEqual(conf_int['answer'], 4)
        self.assertEqual(conf_int['confirmed_source_label'], 'occupied_room')
        self.assertEqual(conf_int['context_patch'], {'occupancy': 4, 'window_open': False})
        self.assertEqual(conf_int['answered_at'], '2026-11-26T01:02:15.000Z')

        # 2. Integer zero (0) must stay int, never coerced to False.
        _, pred_zero = self._create_llm_prediction(follow_up_question='Lúc đó có bao nhiêu người?')
        res_zero = self.client.post(
            f'/api/v1/predictions/{pred_zero}/confirmation',
            headers=self.bot_hdr,
            json={'answer': 0, 'context_patch': {'occupancy': 0}},
        )
        self.assertEqual(res_zero.status_code, 201)
        self.assertIs(type(res_zero.json()['confirmation']['answer']), int)
        self.assertEqual(res_zero.json()['confirmation']['answer'], 0)

        # 3. Boolean answer (True) must stay bool, never coerced to 1.
        _, pred_bool = self._create_llm_prediction(follow_up_question='Lúc đó cửa sổ có mở không?')
        res_bool = self.client.post(
            f'/api/v1/predictions/{pred_bool}/confirmation',
            headers=self.bot_hdr,
            json={'answer': True, 'context_patch': {'window_open': True}},
        )
        self.assertEqual(res_bool.status_code, 201)
        self.assertIs(type(res_bool.json()['confirmation']['answer']), bool)
        self.assertIs(res_bool.json()['confirmation']['answer'], True)

        # Verify GET roundtrip also keeps exact bool vs int JSON types.
        got_bool = self.client.get(f'/api/v1/predictions/{pred_bool}/confirmation', headers=self.h01_hdr).json()
        self.assertIs(type(got_bool['confirmation']['answer']), bool)
        got_zero = self.client.get(f'/api/v1/predictions/{pred_zero}/confirmation', headers=self.h01_hdr).json()
        self.assertIs(type(got_zero['confirmation']['answer']), int)

    def test_idempotency_replay_conflict_and_duplicate_confirmation_guard(self) -> None:
        llm_id = self.seed_ids['prediction_llm_id']

        first = self.client.post(
            f'/api/v1/predictions/{llm_id}/confirmation',
            headers={**self.bot_hdr, 'Idempotency-Key': 'cb-dup-1'},
            json={'answer': '>10'},
        )
        self.assertEqual(first.status_code, 201)

        # Same Idempotency-Key + same payload (even without answered_at) -> 200 replay with same timestamps.
        replay = self.client.post(
            f'/api/v1/predictions/{llm_id}/confirmation',
            headers={**self.bot_hdr, 'Idempotency-Key': 'cb-dup-1'},
            json={'answer': '>10'},
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json(), first.json())

        # Same Idempotency-Key + different payload -> 409 CONFLICT.
        mismatch = self.client.post(
            f'/api/v1/predictions/{llm_id}/confirmation',
            headers={**self.bot_hdr, 'Idempotency-Key': 'cb-dup-1'},
            json={'answer': '1-3'},
        )
        self.assertEqual(mismatch.status_code, 409)
        self.assertEqual(mismatch.json()['error']['code'], 'CONFLICT')
        _assert_schema(mismatch.json(), 'error')

        # New request (no key or new key) on already-confirmed prediction -> 409 CONFLICT.
        second = self.client.post(
            f'/api/v1/predictions/{llm_id}/confirmation',
            headers={**self.bot_hdr, 'Idempotency-Key': 'cb-dup-2'},
            json={'answer': '1-3'},
        )
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()['error']['code'], 'CONFLICT')

        # Original stored confirmation remains unchanged.
        stored = self.client.get(f'/api/v1/predictions/{llm_id}/confirmation', headers=self.h01_hdr).json()
        self.assertEqual(stored['confirmation']['answer'], '>10')

    def test_auth_rbac_not_found_and_non_llm_or_no_question_rejected(self) -> None:
        llm_id = self.seed_ids['prediction_llm_id']
        ml_id = self.seed_ids['prediction_ml_id']

        # 401 without token.
        r401 = self.client.post(f'/api/v1/predictions/{llm_id}/confirmation', json={'answer': '4-6'})
        self.assertEqual(r401.status_code, 401)
        _assert_schema(r401.json(), 'error')

        # 403 cross-home access on POST and GET.
        r403_post = self.client.post(
            f'/api/v1/predictions/{llm_id}/confirmation', headers=self.h02_hdr, json={'answer': '4-6'}
        )
        self.assertEqual(r403_post.status_code, 403)
        self.assertEqual(r403_post.json()['error']['code'], 'FORBIDDEN')

        r403_get = self.client.get(f'/api/v1/predictions/{llm_id}/confirmation', headers=self.h02_hdr)
        self.assertEqual(r403_get.status_code, 403)

        # 404 nonexistent prediction on POST and GET.
        self.assertEqual(
            self.client.post(
                '/api/v1/predictions/P_UNKNOWN/confirmation', headers=self.bot_hdr, json={'answer': '4-6'}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get('/api/v1/predictions/P_UNKNOWN/confirmation', headers=self.h01_hdr).status_code,
            404,
        )

        # 400 when confirming a non-LLM (ML) prediction.
        r_ml = self.client.post(
            f'/api/v1/predictions/{ml_id}/confirmation', headers=self.bot_hdr, json={'answer': '4-6'}
        )
        self.assertEqual(r_ml.status_code, 400)
        self.assertEqual(r_ml.json()['error']['code'], 'VALIDATION_ERROR')
        _assert_schema(r_ml.json(), 'error')

        # 400 when confirming an LLM prediction with follow_up_question=null.
        _, llm_no_q = self._create_llm_prediction(follow_up_question=None)
        r_no_q = self.client.post(
            f'/api/v1/predictions/{llm_no_q}/confirmation', headers=self.bot_hdr, json={'answer': '4-6'}
        )
        self.assertEqual(r_no_q.status_code, 400)
        self.assertEqual(r_no_q.json()['error']['code'], 'VALIDATION_ERROR')

    def test_strict_validation_rejects_bad_payloads_and_pii_extras(self) -> None:
        llm_id = self.seed_ids['prediction_llm_id']
        bad_bodies: list[tuple[str, dict[str, Any]]] = [
            ('missing_answer', {}),
            ('null_answer', {'answer': None}),
            ('empty_str', {'answer': ''}),
            ('blank_str', {'answer': '   '}),
            ('too_long_str', {'answer': 'x' * 201}),
            ('negative_int', {'answer': -1}),
            ('overflow_int', {'answer': 2**63}),
            ('float_answer', {'answer': 3.5}),
            ('list_answer', {'answer': [4, 6]}),
            ('dict_answer', {'answer': {'min': 4, 'max': 6}}),
            ('bad_source_label', {'answer': '4-6', 'confirmed_source_label': 'cooking'}),
            ('bad_context_neg', {'answer': 4, 'context_patch': {'occupancy': -2}}),
            ('bad_context_bool_as_int', {'answer': 4, 'context_patch': {'occupancy': True}}),
            ('non_utc_ts', {'answer': '4-6', 'answered_at': '2026-11-26T08:02:15+07:00'}),
            ('extra_pii_chat_id', {'answer': '4-6', 'chat_id': 123456789}),
        ]
        for case, payload in bad_bodies:
            with self.subTest(case=case):
                res = self.client.post(
                    f'/api/v1/predictions/{llm_id}/confirmation',
                    headers=self.bot_hdr,
                    json=payload,
                )
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json()['error']['code'], 'VALIDATION_ERROR')
                _assert_schema(res.json(), 'error')

        # Blank or overlong Idempotency-Key -> 400 VALIDATION_ERROR.
        res_bad_key = self.client.post(
            f'/api/v1/predictions/{llm_id}/confirmation',
            headers={**self.bot_hdr, 'Idempotency-Key': '   '},
            json={'answer': '4-6'},
        )
        self.assertEqual(res_bad_key.status_code, 400)
        self.assertEqual(res_bad_key.json()['error']['code'], 'VALIDATION_ERROR')


if __name__ == '__main__':
    unittest.main()

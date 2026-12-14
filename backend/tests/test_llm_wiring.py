"""Unit and HTTP integration tests for LLM_REVIEW_MODE config & create_app wiring (Chặng 9A)."""
from __future__ import annotations

import json
import os
import tempfile
import time
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo, load_settings
from backend.app.core.db import Database
from backend.app.services.llm_review import resolve_llm_reviewer
from backend.scripts.seed_fixtures import seed_fixtures
from llm.mock_reviewer import MODEL_VERSION as MOCK_MODEL_VERSION
from llm.mock_reviewer import mock_review

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_def(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


class TestLlmWiringAndConfig(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(':memory:')
        self.db.init_schema()
        self.base_tokens = {'tok-svc': TokenInfo('s1', 'service', frozenset({'*'}))}
        self.seed_ids = seed_fixtures(self.db, Settings(api_tokens=self.base_tokens))
        self.svc_hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _review_request(self) -> dict[str, Any]:
        return {
            **EVENT_FX['llm_review_request'],
            'event_id': self.seed_ids['event_id'],
            'review_of_prediction_id': self.seed_ids['prediction_ml_id'],
        }

    def test_load_settings_parses_and_validates_llm_review_mode(self) -> None:
        self.assertEqual(load_settings(env={}).llm_review_mode, 'off')
        self.assertEqual(load_settings(env={'LLM_REVIEW_MODE': ' MOCK '}).llm_review_mode, 'mock')
        self.assertEqual(load_settings(env={'LLM_REVIEW_MODE': 'Real'}).llm_review_mode, 'real')
        with self.assertRaises(ValueError):
            load_settings(env={'LLM_REVIEW_MODE': 'gemini'})

    def test_resolve_llm_reviewer_modes_and_graceful_real_fallback(self) -> None:
        self.assertIsNone(resolve_llm_reviewer('off'))
        self.assertIs(resolve_llm_reviewer('mock'), mock_review)
        # llm/reviewer.py (L3) now exists, so 'real' resolves to llm.reviewer.review.
        from llm.reviewer import review as real_review

        self.assertIs(resolve_llm_reviewer('real'), real_review)

        # If the module is missing, 'real' must still degrade safely to None (no crash).
        with patch(
            'backend.app.services.llm_review.importlib.import_module',
            side_effect=ModuleNotFoundError('llm.reviewer'),
        ):
            self.assertIsNone(resolve_llm_reviewer('real'))

        # When llm.reviewer.review exists and is callable, 'real' resolves to it.
        def fake_fn(_payload: dict[str, Any]) -> dict[str, Any]:
            return {}

        fake_mod = types.SimpleNamespace(review=fake_fn)
        with patch('backend.app.services.llm_review.importlib.import_module', return_value=fake_mod):
            self.assertIs(resolve_llm_reviewer('real'), fake_fn)

        # When llm.reviewer lacks a callable review, 'real' degrades safely to None.
        bad_mod = types.SimpleNamespace(review='not-callable')
        with patch('backend.app.services.llm_review.importlib.import_module', return_value=bad_mod):
            self.assertIsNone(resolve_llm_reviewer('real'))

        with self.assertRaises(ValueError):
            resolve_llm_reviewer('invalid')

    def test_create_app_auto_wires_mock_off_real_and_explicit_override(self) -> None:
        # 1. mode='off' -> 503 SERVICE_UNAVAILABLE.
        s_off = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'q.jsonl'),
            llm_review_mode='off',
            api_tokens=self.base_tokens,
        )
        with TestClient(create_app(s_off, self.db), raise_server_exceptions=False) as client:
            res = client.post('/internal/v1/llm/review', headers=self.svc_hdr, json=self._review_request())
            self.assertEqual(res.status_code, 503)
            self.assertEqual(res.json()['error']['code'], 'SERVICE_UNAVAILABLE')
            _assert_def(res.json(), 'error')

        # 2. mode='mock' -> auto-wires Phúc's mock_review and returns valid 200 LlmReviewResponse.
        s_mock = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'q.jsonl'),
            llm_review_mode='mock',
            llm_timeout_s=2.0,
            api_tokens=self.base_tokens,
        )
        app_mock = create_app(s_mock, self.db)
        self.assertIs(app_mock.state.llm_reviewer, mock_review)
        with TestClient(app_mock, raise_server_exceptions=False) as client:
            res = client.post('/internal/v1/llm/review', headers=self.svc_hdr, json=self._review_request())
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            _assert_def(body, 'llmReviewResponse')
            self.assertEqual(body['model_version'], MOCK_MODEL_VERSION)
            self.assertEqual(body['source_label'], 'unknown')
            self.assertEqual(body['follow_up_question'], 'Lúc đó có bao nhiêu người trong phòng?')

        # 3. mode='real' (without OPENAI_API_KEY) -> app still boots and returns 503 cleanly.
        s_real = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'q.jsonl'),
            llm_review_mode='real',
            api_tokens=self.base_tokens,
        )
        with (
            patch.dict(os.environ, {'OPENAI_API_KEY': ''}),
            TestClient(create_app(s_real, self.db), raise_server_exceptions=False) as client,
        ):
            res = client.post('/internal/v1/llm/review', headers=self.svc_hdr, json=self._review_request())
            self.assertEqual(res.status_code, 503)

        # 4. Explicit llm_reviewer parameter overrides mode='mock' and enforces timeout + anonymization.
        seen_payloads: list[dict[str, Any]] = []

        def slow_reviewer(anon: dict[str, Any]) -> dict[str, Any]:
            seen_payloads.append(anon)
            time.sleep(0.2)
            return dict(EVENT_FX['llm_review_response'])

        s_timeout = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'q.jsonl'),
            llm_review_mode='mock',
            llm_timeout_s=0.05,
            api_tokens=self.base_tokens,
        )
        with TestClient(
            create_app(s_timeout, self.db, llm_reviewer=slow_reviewer), raise_server_exceptions=False
        ) as client:
            res = client.post('/internal/v1/llm/review', headers=self.svc_hdr, json=self._review_request())
            self.assertEqual(res.status_code, 503)
            self.assertEqual(res.json()['error']['code'], 'SERVICE_UNAVAILABLE')

        self.assertEqual(len(seen_payloads), 1)
        for forbidden in ('event_id', 'review_of_prediction_id', 'home_id', 'room_id', 'node_id', 'chat_id'):
            self.assertNotIn(forbidden, seen_payloads[0])


if __name__ == '__main__':
    unittest.main()

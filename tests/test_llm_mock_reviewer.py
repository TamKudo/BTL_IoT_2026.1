"""Kiểm thử L1: reviewer giả lập trong llm/mock_reviewer.py."""
from __future__ import annotations

import copy
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database
from backend.app.schemas import LlmReviewRequest, LlmReviewResponse
from backend.app.services.ingest import register_home, register_node
from backend.app.services.llm_review import build_anonymized_review_payload
from llm.mock_reviewer import (
    FOLLOW_UP_QUESTIONS,
    GENERIC_QUESTION,
    MODEL_VERSION,
    main,
    mock_review,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
MAIN_LABELS = ['incense', 'frying', 'boiling', 'mosquito_incense', 'cleaning', 'occupied_room', 'outdoor_inflow']


def anonymized(**changes: Any) -> dict[str, Any]:
    """Payload giống hệt thứ backend chuyển cho reviewer, tạo từ fixture chung."""
    request = copy.deepcopy(EVENT_FX['llm_review_request'])
    request.update(changes)
    return build_anonymized_review_payload(LlmReviewRequest.model_validate(request))


def candidates(top: str, second: str = 'boiling') -> list[dict[str, Any]]:
    return [{'source_label': top, 'confidence': 0.6}, {'source_label': second, 'confidence': 0.3}]


class MockReviewerRulesTest(unittest.TestCase):
    def assertValidResponse(self, result: dict[str, Any]) -> None:
        LlmReviewResponse.model_validate(result)
        self.assertEqual(result['model_version'], MODEL_VERSION)
        # Reviewer không được tự thêm con số vào lời giải thích hay câu hỏi.
        self.assertIsNone(re.search(r'\d', result['explanation']))
        self.assertIsNone(re.search(r'\d', result['follow_up_question'] or ''))

    def test_matches_shared_fixture(self) -> None:
        result = mock_review(anonymized())
        expected = EVENT_FX['llm_review_response']
        for key in ('source_label', 'decision_status', 'explanation', 'follow_up_question'):
            self.assertEqual(result[key], expected[key], key)
        self.assertValidResponse(result)

    def test_payload_has_no_internal_ids(self) -> None:
        payload = anonymized()
        for key in ('event_id', 'review_of_prediction_id', 'home_id', 'node_id'):
            self.assertNotIn(key, payload)

    def test_missing_context_asks_question_for_each_main_label(self) -> None:
        for label in MAIN_LABELS:
            with self.subTest(label=label):
                result = mock_review(anonymized(top_candidates=candidates(label, 'unknown')))
                self.assertEqual(result['source_label'], 'unknown')
                self.assertEqual(result['decision_status'], 'uncertain')
                self.assertEqual(result['follow_up_question'], FOLLOW_UP_QUESTIONS[label])
                self.assertValidResponse(result)

    def test_occupancy_supports_or_contradicts_occupied_room(self) -> None:
        accepted = mock_review(anonymized(context={'occupancy': 4}))
        self.assertEqual(accepted['source_label'], 'occupied_room')
        self.assertEqual(accepted['decision_status'], 'accepted')
        self.assertIsNone(accepted['follow_up_question'])
        self.assertValidResponse(accepted)

        rejected = mock_review(anonymized(context={'occupancy': 1}))
        self.assertEqual(rejected['source_label'], 'unknown')
        self.assertIn('không khớp', rejected['explanation'])
        self.assertEqual(rejected['follow_up_question'], FOLLOW_UP_QUESTIONS['occupied_room'])

    def test_outdoor_inflow_needs_an_opening(self) -> None:
        top = candidates('outdoor_inflow')
        self.assertEqual(mock_review(anonymized(top_candidates=top, context={'window_open': True}))['decision_status'], 'accepted')
        closed = mock_review(anonymized(top_candidates=top, context={'window_open': False, 'door_open': False}))
        self.assertEqual(closed['source_label'], 'unknown')
        half = mock_review(anonymized(top_candidates=top, context={'window_open': False}))
        self.assertEqual(half['follow_up_question'], FOLLOW_UP_QUESTIONS['outdoor_inflow'])

    def test_low_valid_sample_ratio_refuses_to_conclude(self) -> None:
        payload = anonymized(context={'occupancy': 5})
        payload['features']['values']['valid_sample_ratio'] = 0.5
        result = mock_review(payload)
        self.assertEqual((result['source_label'], result['decision_status']), ('unknown', 'uncertain'))
        self.assertIsNone(result['follow_up_question'])
        self.assertValidResponse(result)

    def test_no_usable_candidates_falls_back_to_generic_question(self) -> None:
        for top in ([], [{'source_label': 'background', 'confidence': 0.9}], candidates('unknown')):
            with self.subTest(top=top):
                result = mock_review(anonymized(top_candidates=top))
                self.assertEqual(result['source_label'], 'unknown')
                self.assertEqual(result['follow_up_question'], GENERIC_QUESTION)
                self.assertValidResponse(result)

    def test_null_confidence_ranks_last(self) -> None:
        top = [{'source_label': 'frying', 'confidence': None}, {'source_label': 'incense', 'confidence': 0.4}]
        self.assertEqual(mock_review(anonymized(top_candidates=top))['follow_up_question'], FOLLOW_UP_QUESTIONS['incense'])

    def test_does_not_mutate_input(self) -> None:
        payload = anonymized(context={'occupancy': 3})
        before = copy.deepcopy(payload)
        mock_review(payload)
        self.assertEqual(payload, before)

    def test_cli_prints_fixture_review(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main([]), 0)
        self.assertEqual(json.loads(out.getvalue())['follow_up_question'], EVENT_FX['llm_review_response']['follow_up_question'])


class MockReviewerBackendIntegrationTest(unittest.TestCase):
    """Cắm mock_review vào create_app và gọi /internal/v1/llm/review qua HTTP."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            llm_timeout_s=2.0,
            api_tokens={'tok-svc': TokenInfo('s1', 'service', frozenset({'*'}))},
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_node(self.db, 'N01', 'H01', 'R01')
        self.client = TestClient(create_app(settings, self.db, llm_reviewer=mock_review), raise_server_exceptions=False)
        self.hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.client.close()
        self.db.close()
        self._tmp.cleanup()

    def test_review_round_trip(self) -> None:
        event = self.client.post('/internal/v1/events', json=EVENT_FX['event_create_request'], headers=self.hdr)
        self.assertEqual(event.status_code, 201, event.text)
        event_id = event.json()['event_id']
        pred = self.client.post(
            f'/internal/v1/events/{event_id}/predictions', json=EVENT_FX['prediction_create_request'], headers=self.hdr
        )
        self.assertEqual(pred.status_code, 201, pred.text)

        request = {
            **EVENT_FX['llm_review_request'],
            'event_id': event_id,
            'review_of_prediction_id': pred.json()['prediction_id'],
        }
        review = self.client.post('/internal/v1/llm/review', json=request, headers=self.hdr)

        self.assertEqual(review.status_code, 200, review.text)
        body = review.json()
        self.assertEqual(body['source_label'], 'unknown')
        self.assertEqual(body['follow_up_question'], FOLLOW_UP_QUESTIONS['occupied_room'])
        self.assertEqual(body['model_version'], MODEL_VERSION)


if __name__ == '__main__':
    unittest.main()

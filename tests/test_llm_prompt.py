"""Kiểm thử L2: prompt tiếng Việt và schema đầu ra trong llm/prompt.py."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from backend.app.schemas import LlmReviewRequest
from backend.app.schemas.common import ContextModel
from backend.app.schemas.events import FeatureValues
from backend.app.services.llm_review import build_anonymized_review_payload
from llm.labels import LABEL_NAMES, REVIEW_LABELS
from llm.mock_reviewer import mock_review
from llm.prompt import (
    CONTEXT_GUIDE,
    FEATURE_GUIDE,
    LABEL_GUIDE,
    MAX_EXPLANATION_CHARS,
    RESPONSE_JSON_SCHEMA,
    build_messages,
    build_system_prompt,
    build_user_message,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
CONTRACT_SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
VALIDATOR = Draft202012Validator(RESPONSE_JSON_SCHEMA)


def anonymized(**changes: Any) -> dict[str, Any]:
    request = copy.deepcopy(EVENT_FX['llm_review_request'])
    request.update(changes)
    return build_anonymized_review_payload(LlmReviewRequest.model_validate(request))


def llm_part(response: dict[str, Any]) -> dict[str, Any]:
    """Phần LLM tự trả: bỏ model_version vì code gắn sau."""
    return {k: v for k, v in response.items() if k != 'model_version'}


class PromptContentTest(unittest.TestCase):
    def test_guides_stay_in_sync_with_backend_and_contract(self) -> None:
        self.assertEqual(set(FEATURE_GUIDE), set(FeatureValues.model_fields))
        self.assertEqual(set(CONTEXT_GUIDE), set(ContextModel.model_fields))
        self.assertEqual(tuple(LABEL_GUIDE), REVIEW_LABELS)
        contract_labels = set(CONTRACT_SCHEMA['$defs']['sourceLabel']['enum'])
        self.assertEqual(set(REVIEW_LABELS), contract_labels - {'background'})

    def test_system_prompt_lists_every_label_and_feature(self) -> None:
        prompt = build_system_prompt()
        for code in REVIEW_LABELS:
            self.assertIn(f'- {code} ({LABEL_NAMES[code]})', prompt)
        for feature in FEATURE_GUIDE:
            self.assertIn(f'- {feature}:', prompt)
        self.assertIn('Không dùng background', prompt)
        self.assertIn('sức khỏe', prompt)

    def test_system_prompt_explains_delta_baselines_and_voc_direction(self) -> None:
        prompt = build_system_prompt()
        for key in ('voc_raw_delta', 'co2_delta', 'temperature_delta', 'humidity_delta'):
            with self.subTest(feature=key):
                line = next(line for line in prompt.splitlines() if line.startswith(f'- {key}:'))
                self.assertIn('min ' if key == 'voc_raw_delta' else 'max ', line)
                self.assertIn('hợp lệ trong cửa sổ trừ trung vị nền 300 giây trước start_at', line)
        self.assertIn('raw giảm khi VOC tăng, nên delta âm là VOC tăng', prompt)
        self.assertIn('-380 ticks', prompt)
        self.assertIn('không phải ppb', prompt)

    def test_prompt_is_short_enough_to_keep_cost_low(self) -> None:
        self.assertLess(len(build_system_prompt()), 6000)
        self.assertLess(len(build_user_message(anonymized())), 2000)

    def test_messages_are_deterministic(self) -> None:
        self.assertEqual(build_messages(anonymized()), build_messages(anonymized()))
        roles = [m['role'] for m in build_messages(anonymized())]
        self.assertEqual(roles, ['system', 'user'])


class UserMessageTest(unittest.TestCase):
    def test_contains_payload_values_but_no_internal_ids(self) -> None:
        message = build_user_message(anonymized(context={'occupancy': 3}))
        self.assertIn('"co2_delta": 180', message)
        self.assertIn('"occupied_room"', message)
        self.assertIn('"occupancy": 3', message)
        for key in ('event_id', 'review_of_prediction_id', 'E001', 'P001'):
            self.assertNotIn(key, message)

    def test_rejects_payload_that_still_has_identifiers(self) -> None:
        for key in ('event_id', 'home_id', 'node_id', 'chat_id'):
            with self.subTest(key=key):
                payload = {**anonymized(), key: 'X1'}
                with self.assertRaises(ValueError):
                    build_user_message(payload)

    def test_keeps_vietnamese_text_readable(self) -> None:
        self.assertIn('đã ẩn danh', build_user_message(anonymized()))
        self.assertNotIn('\\u', build_user_message(anonymized()))


class ResponseSchemaTest(unittest.TestCase):
    def test_fixture_response_is_valid(self) -> None:
        self.assertEqual(list(VALIDATOR.iter_errors(llm_part(EVENT_FX['llm_review_response']))), [])

    def test_mock_outputs_are_valid(self) -> None:
        cases = [
            anonymized(),
            anonymized(context={'occupancy': 4}),
            anonymized(top_candidates=[]),
            anonymized(top_candidates=[{'source_label': 'frying', 'confidence': 0.6}]),
        ]
        for payload in cases:
            with self.subTest(payload=payload.get('top_candidates')):
                self.assertEqual(list(VALIDATOR.iter_errors(llm_part(mock_review(payload)))), [])

    def test_rejects_bad_outputs(self) -> None:
        good = llm_part(EVENT_FX['llm_review_response'])
        bad_cases = {
            'background': {**good, 'source_label': 'background'},
            'nhãn lạ': {**good, 'source_label': 'smoking'},
            'trạng thái lạ': {**good, 'decision_status': 'maybe'},
            'thừa trường': {**good, 'confidence': 0.9},
            'thiếu trường': {k: v for k, v in good.items() if k != 'follow_up_question'},
            'giải thích dài': {**good, 'explanation': 'a' * (MAX_EXPLANATION_CHARS + 1)},
            'giải thích rỗng': {**good, 'explanation': ''},
        }
        for name, case in bad_cases.items():
            with self.subTest(name=name):
                self.assertTrue(list(VALIDATOR.iter_errors(case)))


if __name__ == '__main__':
    unittest.main()

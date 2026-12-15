"""Kiểm thử L3: llm/reviewer.py gọi OpenAI. Không gọi mạng thật: dùng httpx.MockTransport."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database
from backend.app.schemas import LlmReviewResponse
from backend.app.services.ingest import register_home, register_node
from backend.app.services.llm_review import resolve_llm_reviewer
from llm import reviewer as reviewer_module
from llm.prompt import MAX_EXPLANATION_CHARS, MAX_QUESTION_CHARS
from llm.reviewer import (
    OpenAIConfig,
    ReviewerError,
    build_request_body,
    load_config,
    main,
    parse_response,
    review,
)

ROOT = Path(__file__).resolve().parents[1]
EVENT_FX = json.loads((ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
PAYLOAD = {k: v for k, v in EVENT_FX['llm_review_request'].items() if k not in ('event_id', 'review_of_prediction_id')}
CONFIG = OpenAIConfig(api_key='sk-test-not-real', model='gpt-4o-mini', base_url='https://llm.test/v1', timeout_s=2)
GOOD = {
    'source_label': 'occupied_room',
    'decision_status': 'uncertain',
    'explanation': 'CO₂ tăng 180 ppm cùng PM2.5 tăng nhẹ, hợp với phòng đông người nhưng chưa chắc.',
    'follow_up_question': 'Lúc đó có bao nhiêu người trong phòng?',
}


def completion(content: Any, finish_reason: str = 'stop', refusal: str | None = None) -> dict[str, Any]:
    text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
    return {'choices': [{'finish_reason': finish_reason, 'message': {'role': 'assistant', 'content': text, 'refusal': refusal}}]}


def mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def replying(body: Any, status: int = 200, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body) if not isinstance(body, str) else httpx.Response(status, text=body)

    return handler


class LoadConfigTest(unittest.TestCase):
    def test_missing_key_is_a_clean_error(self) -> None:
        with self.assertRaisesRegex(ReviewerError, 'OPENAI_API_KEY'):
            load_config(env={})
        with self.assertRaisesRegex(ReviewerError, 'OPENAI_API_KEY'):
            load_config(env={'OPENAI_API_KEY': '   '})

    def test_defaults_and_overrides(self) -> None:
        cfg = load_config(env={'OPENAI_API_KEY': 'k'})
        self.assertEqual((cfg.model, cfg.base_url, cfg.timeout_s), ('gpt-4o-mini', 'https://api.openai.com/v1', 8.0))
        cfg = load_config(env={'OPENAI_API_KEY': 'k', 'OPENAI_MODEL': 'gpt-4.1-mini', 'OPENAI_BASE_URL': 'http://x/v1/', 'OPENAI_TIMEOUT_S': '5'})
        self.assertEqual((cfg.model, cfg.base_url, cfg.timeout_s), ('gpt-4.1-mini', 'http://x/v1', 5.0))

    def test_bad_timeout(self) -> None:
        for value in ('abc', '0', '-1', '120'):
            with self.assertRaises(ReviewerError, msg=value):
                load_config(env={'OPENAI_API_KEY': 'k', 'OPENAI_TIMEOUT_S': value})

    def test_reads_dotenv_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / '.env'
            env_file.write_text('OPENAI_API_KEY=from-file\nOPENAI_MODEL=gpt-4o\n', encoding='utf-8')
            cfg = load_config(env_file=env_file)
        self.assertEqual(cfg.model, 'gpt-4o')

    def test_model_version_matches_contract_id_pattern(self) -> None:
        self.assertEqual(OpenAIConfig('k', model='gpt-4.1-mini').model_version, 'openai-gpt-4-1-mini')
        self.assertEqual(len(OpenAIConfig('k', model='x' * 100).model_version), 64)


class RequestBodyTest(unittest.TestCase):
    def test_uses_l2_prompt_and_strict_schema(self) -> None:
        body = build_request_body(PAYLOAD, 'gpt-4o-mini')
        self.assertEqual([m['role'] for m in body['messages']], ['system', 'user'])
        fmt = body['response_format']
        self.assertEqual(fmt['type'], 'json_schema')
        self.assertTrue(fmt['json_schema']['strict'])
        schema_text = json.dumps(fmt['json_schema']['schema'])
        self.assertNotIn('maxLength', schema_text)
        self.assertNotIn('minLength', schema_text)
        self.assertIn('occupied_room', schema_text)
        self.assertFalse(fmt['json_schema']['schema']['additionalProperties'])

    def test_refuses_payload_with_internal_ids(self) -> None:
        with self.assertRaises(ValueError):
            build_request_body({**PAYLOAD, 'home_id': 'H01'}, 'gpt-4o-mini')


class ReviewTest(unittest.TestCase):
    def test_success_returns_contract_response(self) -> None:
        seen: list[httpx.Request] = []
        result = review(PAYLOAD, config=CONFIG, client=mock_client(replying(completion(GOOD), seen=seen)))
        LlmReviewResponse.model_validate(result)
        self.assertEqual(result, {**GOOD, 'model_version': 'openai-gpt-4o-mini'})
        request = seen[0]
        self.assertEqual(str(request.url), 'https://llm.test/v1/chat/completions')
        self.assertEqual(request.headers['authorization'], 'Bearer sk-test-not-real')
        sent = json.loads(request.content)
        self.assertEqual(sent['model'], 'gpt-4o-mini')
        self.assertNotIn('H01', request.content.decode())

    def test_long_text_is_shortened_and_blank_question_becomes_null(self) -> None:
        data = {**GOOD, 'explanation': 'a ' * 400, 'follow_up_question': 'b' * 300}
        result = parse_response(completion(data), 'm')
        self.assertLessEqual(len(result['explanation']), MAX_EXPLANATION_CHARS)
        self.assertLessEqual(len(result['follow_up_question']), MAX_QUESTION_CHARS)
        self.assertTrue(result['follow_up_question'].endswith('…'))
        self.assertIsNone(parse_response(completion({**GOOD, 'follow_up_question': '  '}), 'm')['follow_up_question'])

    def test_http_errors_do_not_leak_body(self) -> None:
        for status in (401, 429, 500):
            handler = replying({'error': {'message': 'Incorrect API key sk-test-not-real'}}, status=status)
            with self.assertRaises(ReviewerError) as ctx:
                review(PAYLOAD, config=CONFIG, client=mock_client(handler))
            self.assertEqual(str(ctx.exception), f'OpenAI trả HTTP {status}')

    def test_timeout_and_connection_errors(self) -> None:
        def timeout(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout('slow', request=request)

        def refused(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError('down', request=request)

        with self.assertRaisesRegex(ReviewerError, 'quá 2 giây'):
            review(PAYLOAD, config=CONFIG, client=mock_client(timeout))
        with self.assertRaisesRegex(ReviewerError, 'ConnectError'):
            review(PAYLOAD, config=CONFIG, client=mock_client(refused))

    def test_bad_model_outputs_are_rejected(self) -> None:
        cases = {
            'không phải JSON': completion('xin chào'),
            '4 trường': completion({**GOOD, 'extra': 1}),
            'Nhãn': completion({**GOOD, 'source_label': 'cooking'}),
            'decision_status': completion({**GOOD, 'decision_status': 'sure'}),
            'explanation rỗng': completion({**GOOD, 'explanation': ' '}),
            'từ chối': completion('', refusal='Không thể hỗ trợ'),
            'dừng giữa chừng': completion(GOOD, finish_reason='length'),
            'choices': {'choices': []},
        }
        for message, body in cases.items():
            with self.assertRaisesRegex(ReviewerError, message):
                parse_response(body, 'm')
        with self.assertRaisesRegex(ReviewerError, 'không phải JSON'):
            review(PAYLOAD, config=CONFIG, client=mock_client(replying('<html>', status=200)))


class BackendWiringTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            llm_timeout_s=2.0,
            api_tokens={'tok-svc': TokenInfo('s1', 'service', frozenset({'*'}))},
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_node(self.db, 'N01', 'H01', 'R01')
        self.hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _post_review(self, handler) -> httpx.Response:
        seen: list[dict] = []

        def fn(payload: dict) -> dict:
            seen.append(payload)
            return review(payload, config=CONFIG, client=mock_client(handler))

        with TestClient(create_app(self.settings, self.db, llm_reviewer=fn), raise_server_exceptions=False) as client:
            event = client.post('/internal/v1/events', json=EVENT_FX['event_create_request'], headers=self.hdr).json()
            pred = client.post(
                f'/internal/v1/events/{event["event_id"]}/predictions',
                json=EVENT_FX['prediction_create_request'],
                headers=self.hdr,
            ).json()
            request = {**EVENT_FX['llm_review_request'], 'event_id': event['event_id'], 'review_of_prediction_id': pred['prediction_id']}
            response = client.post('/internal/v1/llm/review', json=request, headers=self.hdr)
        for payload in seen:
            self.assertFalse({'event_id', 'review_of_prediction_id', 'home_id'} & set(payload))
        return response

    def test_round_trip_through_internal_api(self) -> None:
        response = self._post_review(replying(completion(GOOD)))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['model_version'], 'openai-gpt-4o-mini')

    def test_compound_provider_question_is_normalized_before_returning_to_backend(self) -> None:
        raw = {**GOOD, 'follow_up_question': 'Người trong phòng có đông không? Có bật quạt không?'}
        response = self._post_review(replying(completion(raw)))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['follow_up_question'], 'Lúc đó có bao nhiêu người trong phòng?')

    def test_provider_failure_becomes_503(self) -> None:
        response = self._post_review(replying({'error': {}}, status=429))
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(response.json()['error']['code'], 'SERVICE_UNAVAILABLE')

    def test_real_mode_resolves_this_module(self) -> None:
        self.assertIs(resolve_llm_reviewer('real'), reviewer_module.review)


class CliTest(unittest.TestCase):
    def test_cli_without_key_prints_clean_error(self) -> None:
        original = reviewer_module.load_config
        reviewer_module.load_config = lambda: load_config(env={})
        try:
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(main([]), 1)
            self.assertIn('OPENAI_API_KEY', err.getvalue())
        finally:
            reviewer_module.load_config = original


if __name__ == '__main__':
    unittest.main()

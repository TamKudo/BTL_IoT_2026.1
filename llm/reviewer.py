"""Reviewer gọi OpenAI thật (L3) cho `LLM_REVIEW_MODE=real`.

Hàm `review(payload) -> dict` cùng chữ ký với `llm.mock_reviewer.mock_review`: nhận payload
đã ẩn danh từ backend, dùng prompt L2 (`llm.prompt`), gọi Chat Completions với Structured
Outputs, kiểm tra lại kết quả rồi trả đúng `LlmReviewResponse` của contract v1.

Mọi lỗi (thiếu API key, mạng, HTTP, JSON sai, nhãn lạ) đều ném `ReviewerError`; backend
bắt lỗi đó, trả 503 và giữ nguyên dự đoán ML. Không thử lại vì backend chỉ chờ
`LLM_TIMEOUT_S` giây. Chỉ dùng `httpx` và `python-dotenv` đã có trong backend/requirements.txt.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

from llm.labels import ALLOWED_LABELS, DECISION_STATUSES
from llm.prompt import (
    FORBIDDEN_KEYS,
    MAX_EXPLANATION_CHARS,
    MAX_QUESTION_CHARS,
    PROMPT_VERSION,
    RESPONSE_JSON_SCHEMA,
    build_messages,
)
from llm.questions import normalize_followup

DEFAULT_BASE_URL = 'https://api.openai.com/v1'
DEFAULT_MODEL = 'gpt-4o-mini'
DEFAULT_TIMEOUT_S = 8.0
MAX_OUTPUT_TOKENS = 400
SCHEMA_NAME = 'llm_review'
# Giữ biên trong Structured Outputs: chỉ bỏ ràng buộc độ dài, phần còn lại (enum, required) vẫn giữ.
_STRIP_KEYWORDS = frozenset({'minLength', 'maxLength'})


class ReviewerError(RuntimeError):
    """LLM thật không trả được kết quả hợp lệ; backend sẽ trả 503 và giữ kết quả ML."""


@dataclass(frozen=True)
class OpenAIConfig:
    api_key: str
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    timeout_s: float = DEFAULT_TIMEOUT_S

    @property
    def model_version(self) -> str:
        # model_version phải khớp ^[A-Za-z0-9_-]+$ (tối đa 64 ký tự), nên đổi dấu chấm, gạch chéo thành '-'.
        return re.sub(r'[^A-Za-z0-9_-]', '-', f'openai-{self.model}')[:64]


def load_config(env: Mapping[str, str] | None = None, env_file: str | Path | None = '.env') -> OpenAIConfig:
    """Đọc cấu hình giống backend: file .env trước, biến môi trường hệ thống ghi đè."""
    merged: dict[str, str] = {}
    if env is None:
        if env_file and Path(env_file).is_file():
            merged.update({k: v for k, v in dotenv_values(env_file).items() if v is not None})
        merged.update(os.environ)
    else:
        merged.update(env)

    api_key = merged.get('OPENAI_API_KEY', '').strip()
    if not api_key:
        raise ReviewerError('Chưa cấu hình OPENAI_API_KEY trong .env')
    try:
        timeout_s = float(merged.get('OPENAI_TIMEOUT_S') or DEFAULT_TIMEOUT_S)
    except ValueError as exc:
        raise ReviewerError('OPENAI_TIMEOUT_S phải là số giây') from exc
    if not 0 < timeout_s <= 60:
        raise ReviewerError('OPENAI_TIMEOUT_S phải trong khoảng (0, 60] giây')
    return OpenAIConfig(
        api_key=api_key,
        model=(merged.get('OPENAI_MODEL') or DEFAULT_MODEL).strip(),
        base_url=(merged.get('OPENAI_BASE_URL') or DEFAULT_BASE_URL).strip().rstrip('/'),
        timeout_s=timeout_s,
    )


def _strict_schema(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strict_schema(v) for k, v in node.items() if k not in _STRIP_KEYWORDS}
    if isinstance(node, list):
        return [_strict_schema(v) for v in node]
    return node


def build_request_body(payload: Mapping[str, Any], model: str) -> dict[str, Any]:
    return {
        'model': model,
        'messages': build_messages(payload),
        'max_completion_tokens': MAX_OUTPUT_TOKENS,
        'response_format': {
            'type': 'json_schema',
            'json_schema': {'name': SCHEMA_NAME, 'strict': True, 'schema': _strict_schema(copy.deepcopy(RESPONSE_JSON_SCHEMA))},
        },
    }


def _shorten(text: str, limit: int) -> str:
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + '…'


def parse_response(body: Mapping[str, Any], model_version: str) -> dict[str, Any]:
    """Lấy JSON trong choices[0].message.content và kiểm tra lại theo contract v1."""
    try:
        choice = body['choices'][0]
        message = choice['message']
    except (KeyError, IndexError, TypeError) as exc:
        raise ReviewerError('Phản hồi OpenAI thiếu choices[0].message') from exc
    if message.get('refusal'):
        raise ReviewerError('Mô hình từ chối trả lời')
    if choice.get('finish_reason') not in (None, 'stop'):
        raise ReviewerError(f'Mô hình dừng giữa chừng: {choice.get("finish_reason")}')
    try:
        data = json.loads(message.get('content') or '')
    except json.JSONDecodeError as exc:
        raise ReviewerError('Nội dung trả về không phải JSON') from exc
    if not isinstance(data, dict) or set(data) != set(RESPONSE_JSON_SCHEMA['required']):
        raise ReviewerError('JSON trả về không đúng 4 trường của schema')

    label, status = data['source_label'], data['decision_status']
    explanation, question = data['explanation'], data['follow_up_question']
    if label not in ALLOWED_LABELS:
        raise ReviewerError(f'Nhãn không hợp lệ: {label!r}')
    if status not in DECISION_STATUSES:
        raise ReviewerError(f'decision_status không hợp lệ: {status!r}')
    if not isinstance(explanation, str) or not explanation.strip():
        raise ReviewerError('explanation rỗng')
    if question is not None and (not isinstance(question, str) or not question.strip()):
        question = None
    return {
        'source_label': label,
        'decision_status': status,
        'model_version': model_version,
        'explanation': _shorten(explanation, MAX_EXPLANATION_CHARS),
        'follow_up_question': None if question is None else _shorten(question, MAX_QUESTION_CHARS),
    }


def review(
    payload: Mapping[str, Any],
    *,
    config: OpenAIConfig | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Gọi OpenAI cho một payload đã ẩn danh; trả dict đúng `LlmReviewResponse`."""
    cfg = config or load_config()
    body = build_request_body(payload, cfg.model)  # ném ValueError nếu payload còn ID nội bộ
    owns_client = client is None
    http = client or httpx.Client(timeout=cfg.timeout_s)
    try:
        resp = http.post(
            f'{cfg.base_url}/chat/completions',
            headers={'Authorization': f'Bearer {cfg.api_key}', 'Content-Type': 'application/json'},
            json=body,
        )
    except httpx.TimeoutException as exc:
        raise ReviewerError(f'OpenAI quá {cfg.timeout_s:g} giây không trả lời') from exc
    except httpx.HTTPError as exc:
        raise ReviewerError(f'Lỗi kết nối OpenAI: {type(exc).__name__}') from exc
    finally:
        if owns_client:
            http.close()
    if resp.status_code != 200:
        # Không ghi nội dung lỗi đầy đủ để tránh lộ thông tin tài khoản trong log.
        raise ReviewerError(f'OpenAI trả HTTP {resp.status_code}')
    try:
        data = resp.json()
    except ValueError as exc:
        raise ReviewerError('OpenAI trả về không phải JSON') from exc
    return normalize_followup(parse_response(data, cfg.model_version), payload)


def _fixture_payload() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[1]
    flow = json.loads((root / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
    return {k: v for k, v in flow['llm_review_request'].items() if k not in FORBIDDEN_KEYS}


def main(argv: list[str] | None = None) -> int:
    """Gọi thử một lần để kiểm tra API key: `python -m llm.reviewer` (mặc định dùng fixture)."""
    parser = argparse.ArgumentParser(description='Gọi thử LLM review thật (OpenAI) với một payload.')
    parser.add_argument('--input', help='File JSON payload đã ẩn danh; bỏ trống thì dùng fixture contract')
    args = parser.parse_args(argv)
    try:
        payload = json.loads(Path(args.input).read_text(encoding='utf-8')) if args.input else _fixture_payload()
        payload = {k: v for k, v in payload.items() if k not in FORBIDDEN_KEYS}
        started = time.monotonic()
        result = review(payload)
    except ReviewerError as exc:
        print(f'Lỗi: {exc}', file=sys.stderr)
        return 1
    elapsed = time.monotonic() - started
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f'({elapsed:.1f} giây, prompt {PROMPT_VERSION})', file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

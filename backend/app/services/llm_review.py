"""LLM review orchestration service (F6): anonymization, timeout, and 503 fallback."""
from __future__ import annotations

import importlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import Any

from pydantic import ValidationError

from backend.app.core.auth import require_home_access
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database, normalize_utc
from backend.app.core.errors import AppError
from backend.app.core.logging_utils import get_logger
from backend.app.schemas import LlmReviewRequest, LlmReviewResponse

logger = get_logger('llm_review')

LlmReviewerFn = Callable[[dict[str, Any]], dict[str, Any]]


def resolve_llm_reviewer(mode: str) -> LlmReviewerFn | None:
    """Resolve the configured LLM reviewer callback ('off' | 'mock' | 'real').

    Returns None when disabled or when the real provider module (llm.reviewer.review)
    is not yet installed/ready, allowing /internal/v1/llm/review to fail cleanly with 503.
    """
    norm = mode.strip().lower()
    if norm == 'off':
        return None
    if norm == 'mock':
        from llm.mock_reviewer import mock_review

        return mock_review
    if norm == 'real':
        try:
            module = importlib.import_module('llm.reviewer')
        except ModuleNotFoundError:
            logger.warning('LLM_REVIEW_MODE=real nhưng chưa có module llm.reviewer; tạm trả 503 cho review')
            return None
        fn = getattr(module, 'review', None)
        if not callable(fn):
            logger.warning('Module llm.reviewer thiếu hàm review(payload) hợp lệ; tạm trả 503 cho review')
            return None
        return fn
    raise ValueError(f'Chế độ LLM_REVIEW_MODE không hợp lệ: {mode!r}')


def build_anonymized_review_payload(payload: LlmReviewRequest) -> dict[str, Any]:
    """Strip internal/household IDs before forwarding structured features to an LLM provider."""
    anonymized: dict[str, Any] = {
        'as_of': normalize_utc(payload.as_of),
        'window_s': payload.window_s,
        'feature_version': payload.feature_version,
        'features': {
            'as_of': normalize_utc(payload.features.as_of),
            'values': payload.features.values.model_dump(mode='json'),
        },
        'top_candidates': [c.model_dump(mode='json') for c in payload.top_candidates],
    }
    if payload.context is not None:
        anonymized['context'] = payload.context.model_dump(mode='json')
    return anonymized


def run_llm_review(
    db: Database,
    settings: Settings,
    token: TokenInfo,
    payload: LlmReviewRequest,
    *,
    reviewer: LlmReviewerFn | None = None,
) -> LlmReviewResponse:
    with db.read() as conn:
        event = conn.execute(
            'SELECT home_id FROM detected_events WHERE event_id = ?', (payload.event_id,)
        ).fetchone()
        if event is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy sự kiện {payload.event_id}')
        require_home_access(token, event['home_id'])

        pred = conn.execute(
            'SELECT event_id, method FROM predictions WHERE prediction_id = ?',
            (payload.review_of_prediction_id,),
        ).fetchone()
        if pred is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy dự đoán gốc {payload.review_of_prediction_id}')
        if pred['event_id'] != payload.event_id or pred['method'] == 'llm':
            raise AppError('VALIDATION_ERROR', 'review_of_prediction_id phải là dự đoán ML/rule thuộc cùng sự kiện')

    if reviewer is None:
        raise AppError('SERVICE_UNAVAILABLE', 'Dịch vụ LLM review hiện chưa sẵn sàng')

    anonymized = build_anonymized_review_payload(payload)
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(reviewer, anonymized)
        raw_result = future.result(timeout=settings.llm_timeout_s)
    except FuturesTimeoutError as exc:
        logger.warning('LLM review timeout after %.1fs event=%s', settings.llm_timeout_s, payload.event_id)
        raise AppError('SERVICE_UNAVAILABLE', 'Dịch vụ LLM review quá thời gian chờ, giữ nguyên kết quả ML') from exc
    except Exception as exc:
        logger.error('LLM review error event=%s err=%s', payload.event_id, exc)
        raise AppError('SERVICE_UNAVAILABLE', 'Dịch vụ LLM review gặp lỗi, giữ nguyên kết quả ML') from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    try:
        return LlmReviewResponse.model_validate(raw_result)
    except ValidationError as exc:
        logger.warning('LLM review invalid schema event=%s err=%s', payload.event_id, exc.errors()[0]['msg'])
        raise AppError('SERVICE_UNAVAILABLE', 'Kết quả từ LLM không đúng schema v1, giữ nguyên kết quả ML') from exc

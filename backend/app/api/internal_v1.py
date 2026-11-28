"""Internal /internal/v1 endpoints for Backend <-> ML <-> LLM integration (Contract 2.3)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.app.api.deps import DbDep, IdempotencyKeyDep, InternalTokenDep, SettingsDep
from backend.app.core.responses import created, ok
from backend.app.schemas import (
    EventCreateIn,
    EventPatchIn,
    LlmReviewRequest,
    PredictionCreateIn,
)
from backend.app.services.events import create_event, create_prediction, patch_event
from backend.app.services.llm_review import run_llm_review

router = APIRouter(prefix='/internal/v1', tags=['internal'])


@router.post('/events')
def internal_create_event(
    payload: EventCreateIn,
    token: InternalTokenDep,
    db: DbDep,
    idempotency_key: IdempotencyKeyDep,
) -> JSONResponse:
    event_id_out, replayed = create_event(db, token, payload, idempotency_key=idempotency_key)
    return created(event_id_out, replayed=replayed)


@router.patch('/events/{event_id}')
def internal_patch_event(
    event_id: str,
    payload: EventPatchIn,
    token: InternalTokenDep,
    db: DbDep,
) -> JSONResponse:
    patched = patch_event(db, token, event_id, payload)
    return ok(patched)


@router.post('/events/{event_id}/predictions')
def internal_create_prediction(
    event_id: str,
    payload: PredictionCreateIn,
    token: InternalTokenDep,
    db: DbDep,
    idempotency_key: IdempotencyKeyDep,
) -> JSONResponse:
    pred_id_out, replayed = create_prediction(
        db, token, event_id, payload, idempotency_key=idempotency_key
    )
    return created(pred_id_out, replayed=replayed)


@router.post('/llm/review')
def internal_llm_review(
    payload: LlmReviewRequest,
    request: Request,
    token: InternalTokenDep,
    db: DbDep,
    settings: SettingsDep,
) -> JSONResponse:
    reviewer = getattr(request.app.state, 'llm_reviewer', None)
    review_res = run_llm_review(db, settings, token, payload, reviewer=reviewer)
    return ok(review_res)

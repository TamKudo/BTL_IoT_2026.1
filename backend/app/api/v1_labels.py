"""Public /api/v1/labels endpoints for ground truth session management (F3)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from backend.app.api.deps import DbDep, IdempotencyKeyDep, TokenDep
from backend.app.core.responses import created, ok, page
from backend.app.schemas import LabelCreateIn, LabelPatchIn
from backend.app.services.labels import create_label, list_labels, patch_label

router = APIRouter(prefix='/api/v1', tags=['labels'])


@router.post('/labels')
def api_create_label(
    payload: LabelCreateIn,
    token: TokenDep,
    db: DbDep,
    idempotency_key: IdempotencyKeyDep,
) -> JSONResponse:
    label, replayed = create_label(db, token, payload, idempotency_key=idempotency_key)
    return created(label, replayed=replayed)


@router.patch('/labels/{label_id}')
def api_patch_label(
    label_id: str,
    payload: LabelPatchIn,
    token: TokenDep,
    db: DbDep,
) -> JSONResponse:
    label = patch_label(db, token, label_id, payload)
    return ok(label)


@router.get('/labels')
def api_list_labels(
    token: TokenDep,
    db: DbDep,
    home_id: str | None = None,
    room_id: str | None = None,
    from_ts: Annotated[str | None, Query(alias='from')] = None,
    to_ts: Annotated[str | None, Query(alias='to')] = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> JSONResponse:
    items, next_cursor = list_labels(
        db,
        token,
        home_id=home_id,
        room_id=room_id,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        cursor=cursor,
    )
    return page(items, next_cursor)

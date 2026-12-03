"""Public /api/v1 endpoints for detected events and weekly reports (F4–F8)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from backend.app.api.deps import DbDep, IdempotencyKeyDep, TokenDep
from backend.app.core.responses import created, ok, page
from backend.app.schemas import PredictionConfirmationIn
from backend.app.services.events import (
    get_event_detail,
    get_prediction_confirmation,
    list_events,
    save_prediction_confirmation,
)
from backend.app.services.reports import get_weekly_report

router = APIRouter(prefix='/api/v1', tags=['events-reports'])


@router.get('/events')
def api_list_events(
    token: TokenDep,
    db: DbDep,
    home_id: str | None = None,
    room_id: str | None = None,
    from_ts: Annotated[str | None, Query(alias='from')] = None,
    to_ts: Annotated[str | None, Query(alias='to')] = None,
    source_label: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> JSONResponse:
    items, next_cursor = list_events(
        db,
        token,
        home_id=home_id,
        room_id=room_id,
        from_ts=from_ts,
        to_ts=to_ts,
        source_label=source_label,
        limit=limit,
        cursor=cursor,
    )
    return page(items, next_cursor)


@router.get('/events/{event_id}')
def api_get_event_detail(
    event_id: str,
    token: TokenDep,
    db: DbDep,
) -> JSONResponse:
    event = get_event_detail(db, token, event_id)
    return ok(event)


@router.post('/predictions/{prediction_id}/confirmation')
def api_create_prediction_confirmation(
    prediction_id: str,
    payload: PredictionConfirmationIn,
    token: TokenDep,
    db: DbDep,
    idempotency_key: IdempotencyKeyDep,
) -> JSONResponse:
    result, replayed = save_prediction_confirmation(
        db, token, prediction_id, payload, idempotency_key=idempotency_key
    )
    return created(result, replayed=replayed)


@router.get('/predictions/{prediction_id}/confirmation')
def api_get_prediction_confirmation(
    prediction_id: str,
    token: TokenDep,
    db: DbDep,
) -> JSONResponse:
    result = get_prediction_confirmation(db, token, prediction_id)
    return ok(result)


@router.get('/reports/weekly')
def api_get_weekly_report(
    home_id: str,
    week_start: str,
    token: TokenDep,
    db: DbDep,
    room_id: str | None = None,
) -> JSONResponse:
    report = get_weekly_report(db, token, home_id=home_id, week_start=week_start, room_id=room_id)
    return ok(report)

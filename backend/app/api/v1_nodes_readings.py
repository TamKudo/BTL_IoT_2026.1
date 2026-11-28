"""Public /api/v1 endpoints for nodes, node status, latest reading, and readings."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from backend.app.api.deps import DbDep, NowDep, SettingsDep, TokenDep
from backend.app.core.responses import ok, page
from backend.app.services.nodes_readings import (
    get_latest_reading,
    get_node_status,
    list_nodes,
    list_readings,
)

router = APIRouter(prefix='/api/v1', tags=['nodes-readings'])


@router.get('/nodes')
def api_list_nodes(
    token: TokenDep,
    db: DbDep,
    home_id: str | None = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> JSONResponse:
    items, next_cursor = list_nodes(db, token, home_id=home_id, limit=limit, cursor=cursor)
    return page(items, next_cursor)


@router.get('/nodes/{node_id}/status')
def api_get_node_status(
    node_id: str,
    token: TokenDep,
    db: DbDep,
    settings: SettingsDep,
    now: NowDep,
) -> JSONResponse:
    status = get_node_status(db, settings, token, node_id, now=now)
    return ok(status)


@router.get('/nodes/{node_id}/latest')
def api_get_latest_reading(
    node_id: str,
    token: TokenDep,
    db: DbDep,
) -> JSONResponse:
    reading = get_latest_reading(db, token, node_id)
    return ok(reading)


@router.get('/readings')
def api_list_readings(
    token: TokenDep,
    db: DbDep,
    home_id: str | None = None,
    room_id: str | None = None,
    node_id: str | None = None,
    from_ts: Annotated[str | None, Query(alias='from')] = None,
    to_ts: Annotated[str | None, Query(alias='to')] = None,
    limit: int | None = None,
    cursor: str | None = None,
) -> JSONResponse:
    items, next_cursor = list_readings(
        db,
        token,
        home_id=home_id,
        room_id=room_id,
        node_id=node_id,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        cursor=cursor,
    )
    return page(items, next_cursor)

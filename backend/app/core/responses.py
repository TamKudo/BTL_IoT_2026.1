"""Contract-v1-compliant HTTP JSONResponse helpers (no extra wrapper envelope)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.app.core.errors import AppError


def _dump(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode='json')
    if isinstance(value, list):
        return [_dump(item) for item in value]
    return value


def ok(data: BaseModel | dict[str, Any]) -> JSONResponse:
    return JSONResponse(status_code=200, content=_dump(data))


def created(data: BaseModel | dict[str, Any], *, replayed: bool = False) -> JSONResponse:
    return JSONResponse(status_code=200 if replayed else 201, content=_dump(data))


def page(items: Sequence[BaseModel | dict[str, Any]], next_cursor: str | None) -> JSONResponse:
    return JSONResponse(status_code=200, content={'items': [_dump(i) for i in items], 'next_cursor': next_cursor})


def error_response(err: AppError) -> JSONResponse:
    return JSONResponse(status_code=err.status_code, content=err.to_payload())

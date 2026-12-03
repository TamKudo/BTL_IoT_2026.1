"""Shared Contract v1 primitive types, base model, context, error and page envelopes."""
from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_serializer

from backend.app.core.db import parse_utc
from backend.app.core.errors import ErrorCode

DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
T = TypeVar('T')


def _validate_utc(value: str) -> str:
    parse_utc(value)
    return value


def _validate_iso_date(value: str) -> str:
    if not DATE_RE.match(value):
        raise ValueError('Ngày phải đúng định dạng YYYY-MM-DD')
    date.fromisoformat(value)
    return value


SQLITE_MAX_INT = 2**63 - 1
IdStr = Annotated[str, Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')]
UtcTimestamp = Annotated[str, AfterValidator(_validate_utc)]
IsoDate = Annotated[str, AfterValidator(_validate_iso_date)]
NonNegInt = Annotated[int, Field(ge=0, le=SQLITE_MAX_INT)]
NonNegNum = Annotated[int | float, Field(ge=0)]
UnitFloat = Annotated[int | float, Field(ge=0, le=1)]
HumidityNum = Annotated[int | float, Field(ge=0, le=100)]
FiniteNum = int | float

SourceLabel = Literal[
    'incense', 'frying', 'boiling', 'mosquito_incense', 'cleaning',
    'occupied_room', 'outdoor_inflow', 'background', 'unknown', 'mixed',
]


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid', allow_inf_nan=False)


class ContextModel(StrictModel):
    door_open: bool | None = None
    window_open: bool | None = None
    fan_on: bool | None = None
    hood_on: bool | None = None
    occupancy: NonNegInt | None = None

    @model_serializer(mode='wrap')
    def _serialize(self, handler: Any) -> dict[str, Any]:
        return {k: v for k, v in handler(self).items() if k in self.model_fields_set}


class ErrorDetail(StrictModel):
    code: ErrorCode
    message: str


class ErrorEnvelope(StrictModel):
    error: ErrorDetail


class PageOut(StrictModel, Generic[T]):
    items: list[T]
    next_cursor: str | None

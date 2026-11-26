"""Label session schemas for F3 (Contract v1)."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from backend.app.core.db import parse_utc
from backend.app.schemas.common import (
    ContextModel,
    IdStr,
    SourceLabel,
    StrictModel,
    UtcTimestamp,
)

LabelState = Literal['active', 'completed', 'cancelled']
LabelQuality = Literal['confirmed', 'uncertain']


class LabelCreateIn(StrictModel):
    home_id: IdStr
    room_id: IdStr
    source_label: SourceLabel
    start_at: UtcTimestamp
    context: ContextModel
    details: str | None
    label_quality: LabelQuality = 'confirmed'


class LabelPatchIn(StrictModel):
    revision: Annotated[int, Field(ge=1)]
    source_label: SourceLabel | None = None
    start_at: UtcTimestamp | None = None
    end_at: UtcTimestamp | None = None
    state: LabelState | None = None
    context: ContextModel | None = None
    details: str | None = None
    label_quality: LabelQuality | None = None

    @model_validator(mode='after')
    def _check_patch_fields(self) -> LabelPatchIn:
        if len(self.model_fields_set) < 2:
            raise ValueError('PATCH must include revision and at least one field to update')
        for key in ('source_label', 'start_at', 'state', 'context', 'label_quality'):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f'{key} cannot be null')
        return self


class LabelOut(LabelCreateIn):
    label_id: IdStr
    end_at: UtcTimestamp | None
    state: LabelState
    revision: Annotated[int, Field(ge=1)]

    @model_validator(mode='after')
    def _check_label_state(self) -> LabelOut:
        if self.state == 'active' and self.end_at is not None:
            raise ValueError('active label must have end_at=null')
        if self.state == 'completed' and (self.end_at is None or parse_utc(self.end_at) <= parse_utc(self.start_at)):
            raise ValueError('completed label requires end_at > start_at')
        if self.state == 'cancelled' and self.end_at is not None and parse_utc(self.end_at) <= parse_utc(self.start_at):
            raise ValueError('cancelled label end_at must follow start_at')
        return self

"""Event, feature snapshot, prediction, LLM review, and weekly report schemas."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, model_serializer, model_validator

from backend.app.core.db import parse_utc
from backend.app.schemas.common import (
    SQLITE_MAX_INT,
    ContextModel,
    FiniteNum,
    IdStr,
    IsoDate,
    NonNegInt,
    NonNegNum,
    SourceLabel,
    StrictModel,
    UnitFloat,
    UtcTimestamp,
)

EventStatus = Literal['ongoing', 'closed']
PredictionWindow = Literal[30, 60, 120]
PredictionMethod = Literal['rule', 'rf', 'xgb', 'llm']
DecisionStatus = Literal['accepted', 'uncertain', 'mixed']


class FeatureValues(StrictModel):
    pm25_peak: FiniteNum | None
    pm25_delta: FiniteNum | None
    pm25_slope: FiniteNum | None
    pm10_peak: FiniteNum | None
    pm25_pm10_ratio: FiniteNum | None
    voc_raw_delta: FiniteNum | None
    co2_delta: FiniteNum | None
    temperature_delta: FiniteNum | None
    humidity_delta: FiniteNum | None
    duration_s: NonNegNum | None
    valid_sample_ratio: UnitFloat | None


class FeatureSnapshot(StrictModel):
    as_of: UtcTimestamp
    values: FeatureValues


class EventCreateIn(StrictModel):
    home_id: IdStr
    room_id: IdStr
    node_id: IdStr
    start_at: UtcTimestamp
    detected_at: UtcTimestamp
    feature_version: Literal['features_v1']

    @model_validator(mode='after')
    def _check_times(self) -> EventCreateIn:
        if parse_utc(self.detected_at) < parse_utc(self.start_at):
            raise ValueError('detected_at không được sớm hơn start_at')
        return self


class EventPatchIn(StrictModel):
    status: EventStatus
    end_at: UtcTimestamp | None
    features: FeatureSnapshot | None

    @model_validator(mode='after')
    def _check_status_end(self) -> EventPatchIn:
        if (self.status == 'ongoing') != (self.end_at is None):
            raise ValueError('Sự kiện ongoing phải có end_at=null và closed phải có end_at')
        return self


class EventIdOut(StrictModel):
    event_id: IdStr


class EventPatchedOut(StrictModel):
    event_id: IdStr
    status: EventStatus


class PredictionCreateIn(StrictModel):
    window_s: PredictionWindow | None
    as_of: UtcTimestamp
    feature_version: Literal['features_v1']
    features: FeatureSnapshot
    source_label: SourceLabel
    confidence: UnitFloat | None
    model_version: IdStr
    method: PredictionMethod
    decision_status: DecisionStatus
    review_of_prediction_id: IdStr | None
    explanation: str | None = None
    follow_up_question: str | None = None

    @model_validator(mode='after')
    def _check_method_rules(self) -> PredictionCreateIn:
        if parse_utc(self.features.as_of) != parse_utc(self.as_of):
            raise ValueError('features.as_of phải khớp với as_of của dự đoán')
        if 'explanation' in self.model_fields_set and self.explanation is None:
            raise ValueError('Trường explanation không được phép là null')
        if self.method == 'llm':
            if self.review_of_prediction_id is None or self.confidence is not None:
                raise ValueError('Dự đoán llm bắt buộc có review_of_prediction_id và confidence=null')
            if self.explanation is None or 'follow_up_question' not in self.model_fields_set:
                raise ValueError('Dự đoán llm bắt buộc có explanation và follow_up_question')
        elif self.review_of_prediction_id is not None:
            raise ValueError('Dự đoán không phải llm phải có review_of_prediction_id=null')
        return self

    @model_serializer(mode='wrap')
    def _serialize(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if self.method != 'llm':
            if self.explanation is None:
                data.pop('explanation', None)
            if self.follow_up_question is None:
                data.pop('follow_up_question', None)
        return data


class PredictionOut(PredictionCreateIn):
    event_id: IdStr
    prediction_id: IdStr


class PredictionIdOut(StrictModel):
    prediction_id: IdStr


def _validate_confirmation_answer(value: Any) -> bool | int | str:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value < 0 or value > SQLITE_MAX_INT:
            raise ValueError('Giá trị số câu trả lời phải là số nguyên không âm hợp lệ')
        return value
    if isinstance(value, str):
        trimmed = value.strip()
        if not trimmed:
            raise ValueError('Câu trả lời không được để trống')
        if len(trimmed) > 200:
            raise ValueError('Câu trả lời không được vượt quá 200 ký tự')
        return trimmed
    raise ValueError('Câu trả lời phải là số nguyên không âm, boolean hoặc chuỗi ký tự ngắn (1–200 ký tự)')


ConfirmationAnswer = Annotated[bool | int | str, BeforeValidator(_validate_confirmation_answer)]


class PredictionConfirmationIn(StrictModel):
    answer: ConfirmationAnswer
    confirmed_source_label: SourceLabel | None = None
    context_patch: ContextModel | None = None
    answered_at: UtcTimestamp | None = None


class PredictionConfirmationRecord(StrictModel):
    answer: ConfirmationAnswer
    confirmed_source_label: SourceLabel | None = None
    context_patch: ContextModel | None = None
    answered_at: UtcTimestamp
    recorded_at: UtcTimestamp


class PredictionConfirmationOut(StrictModel):
    prediction_id: IdStr
    event_id: IdStr
    confirmation: PredictionConfirmationRecord | None


class _EventBase(EventCreateIn):
    event_id: IdStr
    status: EventStatus
    end_at: UtcTimestamp | None
    label_ids: list[IdStr]

    @model_validator(mode='after')
    def _check_event_end(self) -> _EventBase:
        if (self.status == 'ongoing') != (self.end_at is None):
            raise ValueError('Sự kiện ongoing phải có end_at=null và closed phải có end_at')
        if self.end_at is not None and parse_utc(self.end_at) < parse_utc(self.detected_at):
            raise ValueError('Sự kiện closed phải có end_at >= detected_at')
        return self


class EventOut(_EventBase):
    features: FeatureSnapshot | None
    predictions: list[PredictionOut]


class EventSummaryOut(_EventBase):
    latest_prediction: PredictionOut | None


class TopCandidate(StrictModel):
    source_label: SourceLabel
    confidence: UnitFloat | None


class LlmReviewRequest(StrictModel):
    event_id: IdStr
    review_of_prediction_id: IdStr
    as_of: UtcTimestamp
    window_s: PredictionWindow | None
    feature_version: Literal['features_v1']
    features: FeatureSnapshot
    top_candidates: list[TopCandidate]
    context: ContextModel | None = None

    @model_validator(mode='after')
    def _check_optional_context(self) -> LlmReviewRequest:
        if parse_utc(self.features.as_of) != parse_utc(self.as_of):
            raise ValueError('features.as_of phải khớp với as_of của yêu cầu rà soát')
        if 'context' in self.model_fields_set and self.context is None:
            raise ValueError('Trường context phải là một object JSON khi được gửi')
        return self

    @model_serializer(mode='wrap')
    def _serialize(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if self.context is None:
            data.pop('context', None)
        return data


class LlmReviewResponse(StrictModel):
    source_label: SourceLabel
    decision_status: DecisionStatus
    model_version: IdStr
    explanation: str
    follow_up_question: str | None


class WeeklySourceStat(StrictModel):
    source_label: SourceLabel
    event_count: NonNegInt
    duration_s: NonNegNum
    pm25_integral_ug_min_m3: NonNegNum


class WeeklyReportOut(StrictModel):
    home_id: IdStr
    room_id: IdStr | None
    week_start: IsoDate
    week_end: IsoDate
    generated_at: UtcTimestamp
    coverage_ratio: UnitFloat | None
    by_source: list[WeeklySourceStat]
    unclassified_duration_s: NonNegNum
    recommendations: list[str]

    @model_validator(mode='after')
    def _check_week_bounds(self) -> WeeklyReportOut:
        if date.fromisoformat(self.week_end) <= date.fromisoformat(self.week_start):
            raise ValueError('week_end phải lớn hơn week_start')
        return self

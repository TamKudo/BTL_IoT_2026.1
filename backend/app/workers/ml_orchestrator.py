"""Realtime ML & LLM event orchestrator bridged to MQTT ingest (Contract 2.3, Chặng 10A)."""
from __future__ import annotations

import importlib
import json
import math
import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

from pydantic import ValidationError

from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database, format_utc, normalize_utc, parse_utc
from backend.app.core.errors import AppError
from backend.app.core.logging_utils import get_logger
from backend.app.schemas import (
    EventCreateIn,
    EventPatchIn,
    LlmReviewRequest,
    PredictionCreateIn,
    ReadingOut,
)
from backend.app.services.events import create_event, create_prediction, patch_event
from backend.app.services.llm_review import LlmReviewerFn, run_llm_review

logger = get_logger('ml_orchestrator')

EARLY_WINDOWS: tuple[int, ...] = (30, 60, 120)
# 300s feature baseline, 60s SCD40 recovery context, and up to 60s for
# three trigger samples arriving just under the detector's 30s gap limit.
_IDLE_BUFFER_WINDOW = timedelta(seconds=420)
_BASELINE_LOOKBACK_MARGIN = timedelta(seconds=360)
_MAX_ACTIVE_EVENT_READINGS = 14_400
_DEFAULT_QUEUE_MAXSIZE = 2048

INTERNAL_ORCHESTRATOR_TOKEN = TokenInfo(
    token_id='internal-ml-orchestrator',
    role='service',
    homes=frozenset({'*'}),
)


@dataclass(frozen=True)
class MlEventOpen:
    home_id: str
    room_id: str
    node_id: str
    start_at: str
    detected_at: str
    feature_version: Literal['features_v1'] = 'features_v1'


@dataclass(frozen=True)
class MlEventUpdate:
    status: Literal['ongoing', 'closed']
    end_at: str | None
    features: dict[str, Any] | None


@dataclass(frozen=True)
class MlPredictionItem:
    prediction: dict[str, Any]
    top_candidates: list[dict[str, Any]] | None = None
    context: dict[str, Any] | None = None


@dataclass(frozen=True)
class MlStepResult:
    opened: MlEventOpen | None = None
    updated: MlEventUpdate | None = None
    predictions: list[MlPredictionItem] = field(default_factory=list)


class MlPipeline(Protocol):
    """Stateful per-stream ML pipeline interface consumed by RealtimeMlOrchestrator."""

    def process_reading(self, reading: dict[str, Any]) -> MlStepResult | None: ...


def _has_valid_pm25(reading: Mapping[str, Any]) -> bool:
    flags = reading.get('sensor_flags')
    pm25 = reading.get('pm25')
    return (
        isinstance(flags, Mapping)
        and flags.get('sds011') == 'ok'
        and type(pm25) in (int, float)
        and math.isfinite(pm25)
        and pm25 >= 0
    )


def _normalize_prediction_result(raw: Any) -> MlPredictionItem:
    """Accept plain dict, (dict, top_candidates) tuple, or MlPredictionItem."""
    if isinstance(raw, MlPredictionItem):
        return raw
    if isinstance(raw, tuple) and len(raw) == 2 and isinstance(raw[0], Mapping):
        pred_dict = dict(raw[0])
        cands = [dict(c) for c in raw[1]] if raw[1] is not None else None
        return MlPredictionItem(prediction=pred_dict, top_candidates=cands)
    if isinstance(raw, Mapping):
        return MlPredictionItem(prediction=dict(raw))
    raise TypeError(f'Unsupported ML prediction output type: {type(raw).__name__}')


@dataclass
class _ActiveNodeEvent:
    event: Any
    start_at: datetime
    detected_at: datetime
    available_at: datetime
    emitted_windows: set[int] = field(default_factory=set)


class ThanhMlPipelineAdapter:
    """Adapter bridging Thành's ml.detector + ml.features + ml.baseline into MlPipeline.

    Maintains a causal per-node rolling buffer (300s baseline plus recovery context)
    and schedules early predictions at detected_at + 30/60/120s plus final on close.
    """

    def __init__(
        self,
        detector: Any,
        extract_features_fn: Callable[..., dict[str, Any]],
        predict_fn: Callable[..., Any],
        *,
        early_windows: Sequence[int] = EARLY_WINDOWS,
    ) -> None:
        from ml.readings import Scd40Guard

        self._detector = detector
        self._extract_features = extract_features_fn
        self._predict = predict_fn
        self._early_windows = tuple(sorted(early_windows))
        self._last_ts: dict[str, datetime] = {}
        self._buffers: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
        self._active: dict[str, _ActiveNodeEvent] = {}
        self._guard = Scd40Guard()

    def _prune_idle(self, node_id: str, now_ts: datetime) -> None:
        cutoff = now_ts - _IDLE_BUFFER_WINDOW
        buf = self._buffers.get(node_id)
        if buf:
            self._buffers[node_id] = [(t, r) for t, r in buf if t >= cutoff]

    def _prune_active(self, node_id: str, start_at: datetime) -> None:
        baseline_floor = start_at - _BASELINE_LOOKBACK_MARGIN
        buf = self._buffers.get(node_id)
        if not buf:
            return
        trimmed = [(t, r) for t, r in buf if t >= baseline_floor]
        if len(trimmed) > _MAX_ACTIVE_EVENT_READINGS:
            pre = [(t, r) for t, r in trimmed if t < start_at]
            in_evt = [(t, r) for t, r in trimmed if t >= start_at]
            keep_n = max(1, _MAX_ACTIVE_EVENT_READINGS - len(pre))
            trimmed = pre + in_evt[-keep_n:]
        self._buffers[node_id] = trimmed

    def process_reading(self, reading: dict[str, Any]) -> MlStepResult | None:
        raw_ts = reading.get('timestamp')
        if not isinstance(raw_ts, str) or reading.get('time_synced') is not True:
            return None
        node_id = str(reading['node_id'])
        ts = parse_utc(raw_ts)
        prev_ts = self._last_ts.get(node_id)
        if prev_ts is not None and ts <= prev_ts:
            return None
        self._last_ts[node_id] = ts

        buf = self._buffers.setdefault(node_id, [])
        buf.append((ts, reading))
        guarded = self._guard.apply(reading)

        evt = self._detector.process(reading)

        if evt is not None and getattr(evt, 'end_at', None) is None:
            start_dt = parse_utc(evt.start_at)
            detected_dt = parse_utc(evt.detected_at)
            available_at = max(ts, parse_utc(reading.get('received_at') or raw_ts))
            self._active[node_id] = _ActiveNodeEvent(
                event=evt, start_at=start_dt, detected_at=detected_dt, available_at=available_at)
            self._prune_active(node_id, start_dt)
            return MlStepResult(
                opened=MlEventOpen(
                    home_id=evt.home_id,
                    room_id=evt.room_id,
                    node_id=evt.node_id,
                    start_at=evt.start_at,
                    detected_at=evt.detected_at,
                    feature_version='features_v1',
                )
            )

        if evt is not None and getattr(evt, 'end_at', None) is not None:
            active = self._active.pop(node_id, None)
            emitted = active.emitted_windows if active is not None else set()
            detected_dt = parse_utc(evt.detected_at)
            end_dt = parse_utc(evt.end_at)
            buf_readings = [r for _, r in buf]

            preds: list[MlPredictionItem] = []
            for window_s in self._early_windows:
                if window_s in emitted:
                    continue
                milestone_dt = detected_dt + timedelta(seconds=window_s)
                if milestone_dt >= end_dt:
                    break
                if active is not None and milestone_dt < active.available_at:
                    continue
                as_of = format_utc(milestone_dt)
                snap = self._extract_features(evt, buf_readings, as_of=as_of)
                preds.append(_normalize_prediction_result(self._predict(evt, snap, window_s=window_s)))

            final_snap = self._extract_features(evt, buf_readings, as_of=evt.end_at)
            preds.append(_normalize_prediction_result(self._predict(evt, final_snap, window_s=None)))
            self._prune_idle(node_id, ts)
            return MlStepResult(
                updated=MlEventUpdate(status='closed', end_at=evt.end_at, features=final_snap),
                predictions=preds,
            )

        active = self._active.get(node_id)
        if active is None:
            self._prune_idle(node_id, ts)
            return None

        self._prune_active(node_id, active.start_at)
        trigger = getattr(active.event, 'trigger', 'pm25')
        if trigger == 'pm25':
            if not _has_valid_pm25(reading):
                return None
        else:
            from ml.readings import usable_measurement

            if usable_measurement(guarded, trigger) is None:
                return None

        buf_readings = [r for _, r in self._buffers[node_id]]
        preds = []
        latest_snap: dict[str, Any] | None = None
        for window_s in self._early_windows:
            if window_s in active.emitted_windows:
                continue
            milestone_dt = active.detected_at + timedelta(seconds=window_s)
            if milestone_dt < active.available_at:
                active.emitted_windows.add(window_s)
                continue
            if ts < milestone_dt:
                break
            as_of = format_utc(milestone_dt)
            snap = self._extract_features(active.event, buf_readings, as_of=as_of)
            preds.append(_normalize_prediction_result(self._predict(active.event, snap, window_s=window_s)))
            active.emitted_windows.add(window_s)
            latest_snap = snap

        if preds:
            return MlStepResult(
                updated=MlEventUpdate(status='ongoing', end_at=None, features=latest_snap),
                predictions=preds,
            )
        return None


def resolve_ml_pipeline(mode: str, *, model_path: str | None = None) -> MlPipeline | None:
    """Resolve the configured realtime ML pipeline ('off' | 'rule' | 'model').

    Returns None when disabled or when Thành's ml/ modules are not yet merged onto main,
    allowing the backend to boot cleanly without breaking MQTT ingest.
    """
    norm = mode.strip().lower()
    if norm == 'off':
        return None
    if norm == 'rule':
        try:
            det_mod = importlib.import_module('ml.detector')
            feat_mod = importlib.import_module('ml.features')
            base_mod = importlib.import_module('ml.baseline')
        except ModuleNotFoundError as exc:
            logger.warning('ML_PIPELINE_MODE=rule nhưng thiếu module %s; tạm tắt điều phối ML', exc.name)
            return None
        detector_cls = getattr(det_mod, 'PM25Detector', None)
        extract_fn = getattr(feat_mod, 'extract_features', None)
        predict_fn = getattr(base_mod, 'build_rule_prediction', None)
        if not (callable(detector_cls) and callable(extract_fn) and callable(predict_fn)):
            logger.warning('Thiếu PM25Detector/extract_features/build_rule_prediction hợp lệ; tạm tắt điều phối ML')
            return None
        return ThanhMlPipelineAdapter(detector_cls(), extract_fn, predict_fn)
    if norm == 'model':
        try:
            pipe_mod = importlib.import_module('ml.pipeline')
        except ModuleNotFoundError:
            logger.warning('ML_PIPELINE_MODE=model nhưng chưa có module ml.pipeline; tạm tắt điều phối ML')
            return None
        factory = getattr(pipe_mod, 'create_pipeline', None)
        if not callable(factory):
            logger.warning('Module ml.pipeline thiếu hàm create_pipeline() hợp lệ; tạm tắt điều phối ML')
            return None
        pipeline = factory(model_path=model_path) if model_path is not None else factory()
        if not hasattr(pipeline, 'process_reading') or not callable(pipeline.process_reading):
            logger.warning('ml.pipeline.create_pipeline() không trả về đối tượng có process_reading()')
            return None
        return pipeline
    raise ValueError(f'Chế độ ML_PIPELINE_MODE không hợp lệ: {mode!r}')


def _load_causal_event_context(db: Database, event_id: str, as_of: str) -> dict[str, Any]:
    """Merge structured context_patch from earlier confirmed predictions on the same event."""
    cutoff = parse_utc(as_of)
    merged: dict[str, Any] = {}
    with db.read() as conn:
        rows = conn.execute(
            'SELECT user_confirmation_json FROM predictions '
            'WHERE event_id = ? AND user_confirmation_json IS NOT NULL '
            'ORDER BY as_of ASC, seq_order ASC',
            (event_id,),
        ).fetchall()
    for row in rows:
        try:
            record = json.loads(row['user_confirmation_json'])
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(record, Mapping):
            continue
        patch = record.get('context_patch')
        answered_at = record.get('answered_at')
        if not isinstance(patch, Mapping) or not patch or not isinstance(answered_at, str):
            continue
        try:
            if parse_utc(answered_at) <= cutoff:
                merged.update(patch)
        except ValueError:
            continue
    return merged


class RealtimeMlOrchestrator:
    """Non-blocking background orchestrator: ReadingOut -> ML -> Events/Predictions -> LLM."""

    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        pipeline: MlPipeline,
        llm_reviewer: LlmReviewerFn | None = None,
        queue_maxsize: int = _DEFAULT_QUEUE_MAXSIZE,
    ) -> None:
        self._db = db
        self._settings = settings
        self._pipeline = pipeline
        self._llm_reviewer = llm_reviewer
        self._active_events: dict[str, str] = {}
        self._process_lock = threading.Lock()
        self._queue: queue.Queue[ReadingOut | None] = queue.Queue(maxsize=max(1, queue_maxsize))
        self._state_cond = threading.Condition()
        self._pending = 0
        self._started = False
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        return self._started

    def start(self) -> None:
        with self._state_cond:
            if self._started:
                return
            self._started = True
            self._thread = threading.Thread(target=self._worker_loop, name='ml-orchestrator', daemon=True)
            self._thread.start()
        logger.info('Realtime ML orchestrator started llm_ready=%s', self._llm_reviewer is not None)

    def stop(self, *, drain_timeout_s: float = 5.0) -> None:
        with self._state_cond:
            if not self._started:
                return
            self._started = False
            thread = self._thread
            self._thread = None
        while True:
            try:
                self._queue.put(None, timeout=0.5)
                break
            except queue.Full:
                try:
                    self._queue.get_nowait()
                    self._decrement_pending()
                except queue.Empty:
                    break
        if thread is not None and thread.is_alive():
            thread.join(timeout=drain_timeout_s)
        logger.info('Realtime ML orchestrator stopped')

    def _decrement_pending(self) -> None:
        with self._state_cond:
            self._pending = max(0, self._pending - 1)
            if self._pending == 0:
                self._state_cond.notify_all()

    def wait_idle(self, timeout: float = 5.0) -> bool:
        """Block until all currently enqueued readings finish processing."""
        with self._state_cond:
            return self._state_cond.wait_for(lambda: self._pending == 0, timeout=timeout)

    def enqueue_reading(self, reading: ReadingOut) -> bool:
        """Non-blocking callback suitable for MqttWorker(on_reading=...)."""
        with self._state_cond:
            if not self._started:
                logger.warning('ML orchestrator is not running; skipping reading node=%s', reading.node_id)
                return False
            try:
                self._queue.put_nowait(reading)
            except queue.Full:
                logger.warning(
                    'ML orchestrator queue full (max=%d); dropping reading node=%s ts=%s',
                    self._queue.maxsize,
                    reading.node_id,
                    reading.timestamp,
                )
                return False
            self._pending += 1
            return True

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            try:
                self.process_reading(item)
            except Exception:
                logger.exception('Unexpected ML worker error node=%s', item.node_id)
            finally:
                self._decrement_pending()

    def process_reading(self, reading: ReadingOut) -> None:
        """Process one validated ReadingOut synchronously (causal telemetry order)."""
        if reading.timestamp is None or reading.time_synced is not True:
            return
        telemetry = reading.model_dump(mode='json')
        with self._process_lock:
            try:
                step = self._pipeline.process_reading(telemetry)
            except Exception:
                logger.exception('ML pipeline error node=%s ts=%s', reading.node_id, reading.timestamp)
                return
            if step is None:
                return
            try:
                self._apply_step(reading.node_id, step)
            except Exception:
                logger.exception('Failed persisting ML step node=%s ts=%s', reading.node_id, reading.timestamp)

    def _apply_step(self, node_id: str, step: MlStepResult) -> None:
        if step.opened is not None:
            open_in = EventCreateIn(
                home_id=step.opened.home_id,
                room_id=step.opened.room_id,
                node_id=step.opened.node_id,
                start_at=step.opened.start_at,
                detected_at=step.opened.detected_at,
                feature_version=step.opened.feature_version,
            )
            key = f'ml-evt:{open_in.node_id}:{normalize_utc(open_in.start_at)}:{normalize_utc(open_in.detected_at)}'
            created, _ = create_event(self._db, INTERNAL_ORCHESTRATOR_TOKEN, open_in, idempotency_key=key)
            self._active_events[node_id] = created.event_id

        event_id = self._active_events.get(node_id)
        if event_id is None:
            if step.updated is not None or step.predictions:
                logger.warning('Ignoring ML update/prediction with no active event node=%s', node_id)
            return

        early_preds = [item for item in step.predictions if item.prediction.get('window_s') is not None]
        final_preds = [item for item in step.predictions if item.prediction.get('window_s') is None]

        closing = step.updated is not None and step.updated.status == 'closed'
        try:
            for item in early_preds:
                self._persist_prediction_and_review(event_id, item)

            if step.updated is not None:
                patch_in = EventPatchIn.model_validate({
                    'status': step.updated.status,
                    'end_at': step.updated.end_at,
                    'features': step.updated.features,
                })
                patch_event(self._db, INTERNAL_ORCHESTRATOR_TOKEN, event_id, patch_in)

            for item in final_preds:
                self._persist_prediction_and_review(event_id, item)
        finally:
            if closing:
                self._active_events.pop(node_id, None)

    def _persist_prediction_and_review(self, event_id: str, item: MlPredictionItem) -> str | None:
        try:
            pred_in = PredictionCreateIn.model_validate(item.prediction)
        except ValidationError as exc:
            logger.warning('Invalid ML prediction schema event=%s err=%s', event_id, exc.errors()[0]['msg'])
            return None

        norm_as_of = normalize_utc(pred_in.as_of)
        win_tag = str(pred_in.window_s) if pred_in.window_s is not None else 'final'
        ml_key = f'ml-pred:{event_id}:{win_tag}:{norm_as_of}:{pred_in.method}:{pred_in.model_version}'
        ml_out, _ = create_prediction(
            self._db, INTERNAL_ORCHESTRATOR_TOKEN, event_id, pred_in, idempotency_key=ml_key
        )
        ml_pred_id = ml_out.prediction_id

        if self._llm_reviewer is None or pred_in.method == 'llm' or pred_in.decision_status != 'uncertain':
            return ml_pred_id

        candidates = (
            item.top_candidates
            if item.top_candidates
            else [{'source_label': pred_in.source_label, 'confidence': pred_in.confidence}]
        )
        context = _load_causal_event_context(self._db, event_id, norm_as_of)
        if item.context:
            context.update(item.context)

        req_body: dict[str, Any] = {
            'event_id': event_id,
            'review_of_prediction_id': ml_pred_id,
            'as_of': norm_as_of,
            'window_s': pred_in.window_s,
            'feature_version': pred_in.feature_version,
            'features': pred_in.features.model_dump(mode='json'),
            'top_candidates': candidates,
        }
        if context:
            req_body['context'] = context

        try:
            review_req = LlmReviewRequest.model_validate(req_body)
            review_res = run_llm_review(
                self._db,
                self._settings,
                INTERNAL_ORCHESTRATOR_TOKEN,
                review_req,
                reviewer=self._llm_reviewer,
            )
        except (AppError, ValidationError) as exc:
            logger.warning('LLM review skipped/fallback event=%s pred=%s reason=%s', event_id, ml_pred_id, exc)
            return ml_pred_id
        except Exception:
            logger.exception('Unexpected LLM review error event=%s pred=%s', event_id, ml_pred_id)
            return ml_pred_id

        llm_pred_in = PredictionCreateIn(
            window_s=pred_in.window_s,
            as_of=norm_as_of,
            feature_version=pred_in.feature_version,
            features=pred_in.features,
            source_label=review_res.source_label,
            confidence=None,
            model_version=review_res.model_version,
            method='llm',
            decision_status=review_res.decision_status,
            review_of_prediction_id=ml_pred_id,
            explanation=review_res.explanation,
            follow_up_question=review_res.follow_up_question,
        )
        llm_key = f'llm-pred:{event_id}:{ml_pred_id}:{norm_as_of}'
        create_prediction(self._db, INTERNAL_ORCHESTRATOR_TOKEN, event_id, llm_pred_in, idempotency_key=llm_key)
        return ml_pred_id

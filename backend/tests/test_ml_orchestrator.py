"""Unit and end-to-end integration tests for RealtimeMlOrchestrator (Chặng 10A)."""
from __future__ import annotations

import json
import tempfile
import threading
import time
import types
import unittest
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from backend.app.api.main import create_app
from backend.app.core.config import (
    Settings,
    TelegramChatTarget,
    TokenInfo,
    load_settings,
)
from backend.app.core.db import Database, format_utc, parse_utc
from backend.app.schemas import ReadingOut
from backend.app.services.ingest import register_home, register_node
from backend.app.workers.ml_orchestrator import (
    MlEventOpen,
    MlEventUpdate,
    MlPredictionItem,
    MlStepResult,
    RealtimeMlOrchestrator,
    ThanhMlPipelineAdapter,
    resolve_ml_pipeline,
)
from backend.app.workers.mqtt_client import MqttIngestBridge
from backend.bot.api_client import BackendApiClient
from backend.bot.confirmations import FollowUpTracker
from backend.reports.weekly_calculator import (
    calculate_weekly_reports,
    resolve_weekly_recommender,
)
from backend.scripts.replay_demo import build_builtin_scenario
from llm.mock_reviewer import MODEL_VERSION as MOCK_LLM_MODEL
from llm.mock_reviewer import mock_review

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)

T0 = datetime(2026, 11, 26, 1, 0, 0, tzinfo=UTC)


def _ts(offset_s: int) -> str:
    return format_utc(T0 + timedelta(seconds=offset_s))


def _assert_def(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} schema errors: ' + '; '.join(e.message for e in errors))


def _make_telemetry(
    seq: int,
    offset_s: int,
    *,
    pm25: float | None = 10.0,
    pm10: float | None = 16.0,
    voc_raw: int | None = 25000,
    co2: float | None = 600.0,
    temperature: float | None = 25.0,
    humidity: float | None = 55.0,
    sds011: str = 'ok',
    sgp40: str = 'ok',
    scd40: str = 'ok',
) -> dict[str, Any]:
    ts = _ts(offset_s)
    return {
        'schema_version': '1.0',
        'home_id': 'H01',
        'room_id': 'R01',
        'node_id': 'N01',
        'boot_id': 'B001',
        'seq': seq,
        'uptime_ms': seq * 1000,
        'timestamp': ts,
        'pm25': pm25 if sds011 == 'ok' else None,
        'pm10': pm10 if sds011 == 'ok' else None,
        'voc_raw': voc_raw if sgp40 == 'ok' else None,
        'co2': co2 if scd40 == 'ok' else None,
        'temperature': temperature if scd40 == 'ok' else None,
        'humidity': humidity if scd40 == 'ok' else None,
        'scd40_sample_at': ts if scd40 == 'ok' else None,
        'time_synced': True,
        'sensor_flags': {'sds011': sds011, 'sgp40': sgp40, 'scd40': scd40},
    }


def _make_features(as_of: str, duration_s: float, *, valid_ratio: float = 0.96, co2_delta: float = 200.0) -> dict[str, Any]:
    return {
        'as_of': as_of,
        'values': {
            'pm25_peak': 42.0,
            'pm25_delta': 28.0,
            'pm25_slope': 0.35,
            'pm10_peak': 50.0,
            'pm25_pm10_ratio': 0.84,
            'voc_raw_delta': 60.0,
            'co2_delta': co2_delta,
            'temperature_delta': 0.6,
            'humidity_delta': 1.2,
            'duration_s': duration_s,
            'valid_sample_ratio': valid_ratio,
        },
    }


@dataclass(frozen=True)
class _FakeDetectedEvent:
    home_id: str
    room_id: str
    node_id: str
    start_at: str
    detected_at: str
    baseline_pm25: float
    end_at: str | None = None


class _FakeThanhDetector:
    """Mimics Thành's PM25Detector (START_SAMPLES=3, END_SAMPLES=3 for compact tests, MAX_VALID_GAP=30s)."""

    def __init__(self, *, end_samples: int = 3) -> None:
        self._end_samples = end_samples
        self._baseline: float | None = None
        self._last_valid_at: datetime | None = None
        self._pending_high: list[datetime] = []
        self._low_count = 0
        self._active: _FakeDetectedEvent | None = None

    def process(self, reading: Mapping[str, Any]) -> _FakeDetectedEvent | None:
        if reading.get('time_synced') is not True or reading.get('timestamp') is None:
            return None
        flags = reading.get('sensor_flags') or {}
        pm25 = reading.get('pm25')
        if flags.get('sds011') != 'ok' or pm25 is None:
            return None
        ts = parse_utc(reading['timestamp'])
        if self._last_valid_at is None or ts - self._last_valid_at > timedelta(seconds=30):
            closed = (
                replace(self._active, end_at=format_utc(self._last_valid_at))
                if self._active is not None and self._last_valid_at is not None
                else None
            )
            self._active = None
            self._low_count = 0
            self._pending_high.clear()
            self._baseline = float(pm25)
            self._last_valid_at = ts
            return closed

        self._last_valid_at = ts
        assert self._baseline is not None
        if self._active is not None:
            self._low_count = self._low_count + 1 if pm25 < self._baseline + 5.0 else 0
            if self._low_count >= self._end_samples:
                closed = replace(self._active, end_at=format_utc(ts))
                self._active = None
                self._low_count = 0
                return closed
            return None

        if pm25 <= self._baseline + 15.0:
            self._pending_high.clear()
            self._baseline = 0.98 * self._baseline + 0.02 * float(pm25)
            return None

        self._pending_high.append(ts)
        if len(self._pending_high) < 3:
            return None
        self._active = _FakeDetectedEvent(
            home_id=reading['home_id'],
            room_id=reading['room_id'],
            node_id=reading['node_id'],
            start_at=format_utc(self._pending_high[0]),
            detected_at=format_utc(ts),
            baseline_pm25=self._baseline,
        )
        self._pending_high.clear()
        return self._active


def _fake_extract_features(
    event: _FakeDetectedEvent,
    readings: Iterable[Mapping[str, Any]],
    *,
    as_of: str,
) -> dict[str, Any]:
    start_dt = parse_utc(event.start_at)
    cutoff_dt = parse_utc(as_of)
    baseline_voc: float | None = None
    latest_voc: float | None = None
    pm25_vals: list[float] = []
    for r in readings:
        r_ts = parse_utc(r['timestamp'])
        available_at = max(r_ts, parse_utc(r.get('received_at') or r['timestamp']))
        if available_at > cutoff_dt:
            continue
        if r_ts > cutoff_dt or start_dt - r_ts > timedelta(seconds=30):
            continue
        if r_ts < start_dt and r.get('voc_raw') is not None:
            baseline_voc = float(r['voc_raw'])
        if r_ts >= start_dt:
            if r.get('pm25') is not None:
                pm25_vals.append(float(r['pm25']))
            if r.get('voc_raw') is not None:
                latest_voc = float(r['voc_raw'])
    voc_delta = (latest_voc - baseline_voc) if (latest_voc is not None and baseline_voc is not None) else None
    pm25_peak = max(pm25_vals) if pm25_vals else None
    return {
        'as_of': as_of,
        'values': {
            'pm25_peak': pm25_peak,
            'pm25_delta': (pm25_vals[-1] - event.baseline_pm25) if pm25_vals else None,
            'pm25_slope': 0.25 if len(pm25_vals) >= 2 else None,
            'pm10_peak': (pm25_peak + 8.0) if pm25_peak is not None else None,
            'pm25_pm10_ratio': (pm25_peak / (pm25_peak + 8.0)) if pm25_peak else None,
            'voc_raw_delta': voc_delta,
            'co2_delta': 180.0,
            'temperature_delta': 0.5,
            'humidity_delta': 1.0,
            'duration_s': (cutoff_dt - start_dt).total_seconds(),
            'valid_sample_ratio': 0.95 if pm25_vals else 0.0,
        },
    }


def _fake_predict(
    event: _FakeDetectedEvent,
    snapshot: dict[str, Any],
    *,
    window_s: int | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    assert event.node_id == 'N01'
    # Keep 30s and 60s uncertain so LLM review triggers; 120s accepted (no LLM); final uncertain.
    status = 'accepted' if window_s == 120 else 'uncertain'
    pred = {
        'window_s': window_s,
        'as_of': snapshot['as_of'],
        'feature_version': 'features_v1',
        'features': snapshot,
        'source_label': 'occupied_room',
        'confidence': 0.88 if status == 'accepted' else 0.68,
        'model_version': 'rf-v1',
        'method': 'rf',
        'decision_status': status,
        'review_of_prediction_id': None,
    }
    candidates = [
        {'source_label': 'occupied_room', 'confidence': pred['confidence']},
        {'source_label': 'boiling', 'confidence': 0.12},
    ]
    return pred, candidates


class _ScriptedPipeline:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def process_reading(self, reading: dict[str, Any]) -> MlStepResult | None:
        return self._handler(reading)


class TestMlOrchestrator(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_node(self.db, 'N01', 'H01', 'R01')
        self.tokens = {
            'tok-u': TokenInfo('u1', 'user', frozenset({'H01'})),
            'tok-bot': TokenInfo('b1', 'bot', frozenset({'H01'})),
            'tok-svc': TokenInfo('s1', 'service', frozenset({'*'})),
        }
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'q.jsonl'),
            llm_review_mode='mock',
            llm_timeout_s=2.0,
            api_tokens=self.tokens,
            telegram_chat_homes={'chat-1': TelegramChatTarget(home_id='H01', room_id='R01')},
        )
        self.user_hdr = {'Authorization': 'Bearer tok-u'}
        self.bot_hdr = {'Authorization': 'Bearer tok-bot'}

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_config_and_resolve_ml_pipeline_modes(self) -> None:
        self.assertEqual(load_settings(env={}).ml_pipeline_mode, 'off')
        self.assertEqual(load_settings(env={'ML_PIPELINE_MODE': ' RULE '}).ml_pipeline_mode, 'rule')
        self.assertEqual(load_settings(env={'ML_PIPELINE_MODE': 'Model'}).ml_pipeline_mode, 'model')
        with self.assertRaises(ValueError):
            load_settings(env={'ML_PIPELINE_MODE': 'xgb'})

        self.assertIsNone(resolve_ml_pipeline('off'))
        # Thành's ML-03..ML-05 modules are now merged on main -> 'rule' resolves cleanly to ThanhMlPipelineAdapter.
        self.assertIsInstance(resolve_ml_pipeline('rule'), ThanhMlPipelineAdapter)
        with patch('backend.app.workers.ml_orchestrator.importlib.import_module', side_effect=ModuleNotFoundError):
            self.assertIsNone(resolve_ml_pipeline('model'))
        with self.assertRaises(ValueError):
            resolve_ml_pipeline('invalid')

        with patch(
            'backend.app.workers.ml_orchestrator.importlib.import_module',
            side_effect=ModuleNotFoundError('ml.detector'),
        ):
            self.assertIsNone(resolve_ml_pipeline('rule'))

        fake_mods = {
            'ml.detector': types.SimpleNamespace(PM25Detector=_FakeThanhDetector),
            'ml.features': types.SimpleNamespace(extract_features=_fake_extract_features),
            'ml.baseline': types.SimpleNamespace(build_rule_prediction=_fake_predict),
        }
        with patch('backend.app.workers.ml_orchestrator.importlib.import_module', side_effect=fake_mods.__getitem__):
            resolved = resolve_ml_pipeline('rule')
            self.assertIsInstance(resolved, ThanhMlPipelineAdapter)

        fake_pipe = _ScriptedPipeline(lambda _r: None)
        model_mod = types.SimpleNamespace(create_pipeline=lambda: fake_pipe)
        with patch('backend.app.workers.ml_orchestrator.importlib.import_module', return_value=model_mod):
            self.assertIs(resolve_ml_pipeline('model'), fake_pipe)

        bad_model_mod = types.SimpleNamespace(create_pipeline=lambda: object())
        with patch('backend.app.workers.ml_orchestrator.importlib.import_module', return_value=bad_model_mod):
            self.assertIsNone(resolve_ml_pipeline('model'))

    def test_end_to_end_mqtt_ml_llm_bot_confirmation_causal_context_and_v1_schema(self) -> None:
        adapter = ThanhMlPipelineAdapter(_FakeThanhDetector(end_samples=3), _fake_extract_features, _fake_predict)
        orch = RealtimeMlOrchestrator(self.db, self.settings, pipeline=adapter, llm_reviewer=mock_review)
        bridge = MqttIngestBridge(self.db, self.settings, on_reading=orch.process_reading)
        app = create_app(self.settings, self.db, llm_reviewer=mock_review)

        seq = 1

        def send(offset_s: int, pm25: float = 10.0, voc_raw: int = 25000) -> None:
            nonlocal seq
            payload = _make_telemetry(seq, offset_s, pm25=pm25, voc_raw=voc_raw)
            seq += 1
            # Replay tests explicitly simulate arrival on the same logical clock.
            res = bridge.handle_message(
                'iot/v1/H01/N01/telemetry',
                json.dumps(payload),
                received_at=payload['timestamp'],
            )
            self.assertEqual(res.status, 'inserted')

        with TestClient(app) as client:
            # Create a real label session (with occupancy=9) overlapping the upcoming event:
            # proves (1) label_sessions ground truth is NEVER leaked to LLM at t=32, and
            # (2) completed+confirmed labels are auto-linked into label_ids when event closes.
            lbl_res = client.post(
                '/api/v1/labels',
                headers=self.bot_hdr,
                json={
                    'home_id': 'H01',
                    'room_id': 'R01',
                    'source_label': 'occupied_room',
                    'start_at': _ts(-5),
                    'context': {'window_open': False, 'occupancy': 9},
                    'details': None,
                },
            )
            self.assertEqual(lbl_res.status_code, 201)
            label_id = lbl_res.json()['label_id']
            lbl_done = client.patch(
                f'/api/v1/labels/{label_id}',
                headers=self.bot_hdr,
                json={'revision': 1, 'state': 'completed', 'end_at': _ts(140)},
            )
            self.assertEqual(lbl_done.status_code, 200)

            # Pre-event baseline readings (including t=-25s to verify 30s baseline lookback preservation).
            send(-25, pm25=10.0, voc_raw=24000)
            send(-5, pm25=10.0, voc_raw=24500)

            # 3 high PM2.5 readings -> event opens at t=2 (start_at=t=0, detected_at=t=2).
            send(0, pm25=40.0, voc_raw=24560)
            send(1, pm25=42.0, voc_raw=24570)
            send(2, pm25=45.0, voc_raw=24580)

            ev_list = client.get('/api/v1/events?home_id=H01', headers=self.user_hdr).json()
            self.assertEqual(set(ev_list.keys()), {'items', 'next_cursor'})
            self.assertEqual(len(ev_list['items']), 1)
            _assert_def(ev_list['items'][0], 'eventSummary')
            event_id = ev_list['items'][0]['event_id']
            self.assertEqual(ev_list['items'][0]['status'], 'ongoing')
            self.assertIsNone(ev_list['items'][0]['latest_prediction'])

            # Reach 30s milestone (t=32 = detected_at + 30s): ML uncertain -> mock LLM review + follow-up question.
            send(15, pm25=44.0, voc_raw=24590)
            send(32, pm25=43.0, voc_raw=24600)

            detail_30 = client.get(f'/api/v1/events/{event_id}', headers=self.user_hdr).json()
            _assert_def(detail_30, 'event')
            self.assertEqual(detail_30['status'], 'ongoing')
            self.assertEqual(detail_30['features']['as_of'], _ts(32))
            self.assertEqual(detail_30['features']['values']['voc_raw_delta'], 100.0)
            self.assertEqual(len(detail_30['predictions']), 2)
            ml_30, llm_30 = detail_30['predictions']
            self.assertEqual((ml_30['window_s'], ml_30['method'], ml_30['decision_status']), (30, 'rf', 'uncertain'))
            self.assertEqual((llm_30['window_s'], llm_30['method'], llm_30['model_version']), (30, 'llm', MOCK_LLM_MODEL))
            self.assertEqual(llm_30['review_of_prediction_id'], ml_30['prediction_id'])
            self.assertIsNone(llm_30['confidence'])
            self.assertEqual(llm_30['follow_up_question'], 'Lúc đó có bao nhiêu người trong phòng?')

            # Verify Telegram Bot FollowUpTracker immediately finds and dispatches the follow-up question.
            api = BackendApiClient('http://testserver', 'tok-bot', client=client)
            tracker = FollowUpTracker(self.settings, api)
            sent_messages: list[tuple[str, str]] = []
            dispatched = tracker.dispatch_all(lambda cid, txt, **_kw: sent_messages.append((cid, txt)))
            self.assertEqual(dispatched, 1)
            self.assertEqual(sent_messages[0][0], 'chat-1')
            self.assertIn('bao nhiêu người', sent_messages[0][1])

            # User confirms occupancy=4 via Bot API at t=45 (before 60s milestone).
            conf_res = client.post(
                f"/api/v1/predictions/{llm_30['prediction_id']}/confirmation",
                headers=self.bot_hdr,
                json={'answer': 4, 'context_patch': {'occupancy': 4}, 'answered_at': _ts(45)},
            )
            self.assertEqual(conf_res.status_code, 201)

            # Reach 60s milestone (t=62): ML still uncertain, orchestrator loads causal occupancy=4 -> LLM accepts!
            send(50, pm25=42.0, voc_raw=24600)
            send(62, pm25=41.0, voc_raw=24600)
            detail_60 = client.get(f'/api/v1/events/{event_id}', headers=self.user_hdr).json()
            _assert_def(detail_60, 'event')
            self.assertEqual(len(detail_60['predictions']), 4)
            ml_60, llm_60 = detail_60['predictions'][2], detail_60['predictions'][3]
            self.assertEqual((ml_60['window_s'], ml_60['decision_status']), (60, 'uncertain'))
            self.assertEqual((llm_60['window_s'], llm_60['method']), (60, 'llm'))
            self.assertEqual(llm_60['source_label'], 'occupied_room')
            self.assertEqual(llm_60['decision_status'], 'accepted')
            self.assertIsNone(llm_60['follow_up_question'])

            # Reach 120s milestone (t=122): ML returns accepted -> LLM must NOT be called.
            send(85, pm25=40.0)
            send(105, pm25=39.0)
            send(122, pm25=38.0)
            detail_120 = client.get(f'/api/v1/events/{event_id}', headers=self.user_hdr).json()
            self.assertEqual(len(detail_120['predictions']), 5)
            self.assertEqual(detail_120['predictions'][4]['window_s'], 120)
            self.assertEqual(detail_120['predictions'][4]['decision_status'], 'accepted')

            # 3 low readings -> event closes at t=132 -> closed patch + final prediction + LLM review + label_ids linked.
            send(130, pm25=11.0)
            send(131, pm25=11.0)
            send(132, pm25=10.5)

            detail_final = client.get(f'/api/v1/events/{event_id}', headers=self.user_hdr).json()
            _assert_def(detail_final, 'event')
            self.assertEqual(detail_final['status'], 'closed')
            self.assertEqual(detail_final['end_at'], _ts(132))
            self.assertEqual(detail_final['label_ids'], [label_id])
            self.assertEqual(len(detail_final['predictions']), 7)
            ml_final, llm_final = detail_final['predictions'][5], detail_final['predictions'][6]
            self.assertIsNone(ml_final['window_s'])
            self.assertEqual(ml_final['as_of'], _ts(132))
            self.assertIsNone(llm_final['window_s'])
            self.assertEqual(llm_final['method'], 'llm')
            self.assertEqual(llm_final['decision_status'], 'accepted')

    def test_adapter_edge_cases_exact_milestone_close_gap_close_and_late_samples(self) -> None:
        # 1. Event closing at exact detected_at + 30s must NOT emit early window_s=30.
        adapter1 = ThanhMlPipelineAdapter(_FakeThanhDetector(end_samples=3), _fake_extract_features, _fake_predict)
        orch1 = RealtimeMlOrchestrator(self.db, self.settings, pipeline=adapter1, llm_reviewer=None)

        def feed(orch: RealtimeMlOrchestrator, seq: int, offset_s: int, pm25: float | None, sds011: str = 'ok') -> None:
            raw = _make_telemetry(seq, offset_s, pm25=pm25, sds011=sds011)
            reading = ReadingOut.model_validate({**raw, 'received_at': _ts(offset_s)})
            orch.process_reading(reading)

        feed(orch1, 1, -5, 10.0)
        feed(orch1, 2, 0, 40.0)
        feed(orch1, 3, 1, 42.0)
        feed(orch1, 4, 2, 44.0)  # detected_at = t=2
        # Duplicate/late reading passed directly must be ignored safely.
        feed(orch1, 5, 2, 10.0)
        feed(orch1, 6, 30, 10.5)
        feed(orch1, 7, 31, 10.5)
        feed(orch1, 8, 32, 10.5)  # closes at t=32 == detected_at + 30s!

        with self.db.read() as conn:
            ev1 = conn.execute('SELECT event_id, status, end_at FROM detected_events').fetchone()
            preds1 = conn.execute('SELECT window_s, as_of FROM predictions WHERE event_id = ?', (ev1['event_id'],)).fetchall()
        self.assertEqual((ev1['status'], ev1['end_at']), ('closed', _ts(32)))
        self.assertEqual([(p['window_s'], p['as_of']) for p in preds1], [(None, _ts(32))])

        # 2. Invalid PM2.5 crossing t=32 followed by MAX_VALID_GAP (>30s) closes cleanly at t=25 without CONFLICT.
        adapter2 = ThanhMlPipelineAdapter(_FakeThanhDetector(end_samples=3), _fake_extract_features, _fake_predict)
        orch2 = RealtimeMlOrchestrator(self.db, self.settings, pipeline=adapter2, llm_reviewer=None)
        feed(orch2, 10, 100, 10.0)
        feed(orch2, 11, 105, 40.0)
        feed(orch2, 12, 106, 42.0)
        feed(orch2, 13, 107, 44.0)  # detected_at = t=107
        feed(orch2, 14, 130, 43.0)  # last_valid_at = t=130 (< 107 + 30 = 137)
        feed(orch2, 15, 140, None, sds011='error')  # crosses 137 but pm25 invalid -> MUST NOT emit 30s!
        feed(orch2, 16, 170, 10.0)  # gap 40s > 30s -> closes at end_at=130 cleanly!

        with self.db.read() as conn:
            ev2 = conn.execute('SELECT event_id, status, end_at FROM detected_events ORDER BY start_at DESC LIMIT 1').fetchone()
            preds2 = conn.execute('SELECT window_s, as_of FROM predictions WHERE event_id = ?', (ev2['event_id'],)).fetchall()
        self.assertEqual((ev2['status'], ev2['end_at']), ('closed', _ts(130)))
        self.assertEqual([(p['window_s'], p['as_of']) for p in preds2], [(None, _ts(130))])

    def test_non_blocking_queue_llm_timeout_fallback_and_pipeline_error_isolation(self) -> None:
        release_llm = threading.Event()

        def slow_or_failing_llm(_anon: dict[str, Any]) -> dict[str, Any]:
            release_llm.wait(timeout=0.3)
            return {'source_label': 'unknown', 'decision_status': 'uncertain', 'explanation': 'ok', 'follow_up_question': None, 'model_version': 'slow-v1'}

        calls = {'count': 0}

        def scripted(reading: dict[str, Any]) -> MlStepResult | None:
            calls['count'] += 1
            seq = reading['seq']
            if seq == 1:
                return MlStepResult(
                    opened=MlEventOpen('H01', 'R01', 'N01', _ts(0), _ts(2)),
                    predictions=[
                        MlPredictionItem(
                            prediction={
                                'window_s': 30,
                                'as_of': _ts(32),
                                'feature_version': 'features_v1',
                                'features': _make_features(_ts(32), 32.0),
                                'source_label': 'occupied_room',
                                'confidence': 0.65,
                                'model_version': 'rf-v1',
                                'method': 'rf',
                                'decision_status': 'uncertain',
                                'review_of_prediction_id': None,
                            }
                        )
                    ],
                )
            if seq == 2:
                raise RuntimeError('Simulated ML crash')
            if seq == 3:
                return MlStepResult(
                    updated=MlEventUpdate('closed', _ts(60), _make_features(_ts(60), 60.0)),
                    predictions=[
                        MlPredictionItem(
                            prediction={
                                'window_s': None,
                                'as_of': _ts(60),
                                'feature_version': 'features_v1',
                                'features': _make_features(_ts(60), 60.0),
                                'source_label': 'frying',
                                'confidence': 0.91,
                                'model_version': 'rf-v1',
                                'method': 'rf',
                                'decision_status': 'accepted',
                                'review_of_prediction_id': None,
                            }
                        )
                    ],
                )
            return None

        fast_timeout_settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'q.jsonl'),
            llm_timeout_s=0.05,
            api_tokens=self.tokens,
        )
        orch = RealtimeMlOrchestrator(
            self.db,
            fast_timeout_settings,
            pipeline=_ScriptedPipeline(scripted),
            llm_reviewer=slow_or_failing_llm,
        )
        # Before start(), enqueue returns False cleanly.
        r1 = ReadingOut.model_validate({**_make_telemetry(1, 2), 'received_at': _ts(2)})
        self.assertFalse(orch.enqueue_reading(r1))

        orch.start()
        try:
            t_start = time.perf_counter()
            self.assertTrue(orch.enqueue_reading(r1))
            self.assertTrue(orch.enqueue_reading(ReadingOut.model_validate({**_make_telemetry(2, 10), 'received_at': _ts(10)})))
            self.assertTrue(orch.enqueue_reading(ReadingOut.model_validate({**_make_telemetry(3, 60), 'received_at': _ts(60)})))
            enqueue_elapsed = time.perf_counter() - t_start
            # Must be non-blocking for MQTT thread despite 50ms LLM timeout on item 1.
            self.assertLess(enqueue_elapsed, 0.04)
            self.assertTrue(orch.wait_idle(timeout=3.0))
        finally:
            release_llm.set()
            orch.stop()

        self.assertEqual(calls['count'], 3)
        with self.db.read() as conn:
            ev = conn.execute('SELECT event_id, status FROM detected_events').fetchone()
            preds = conn.execute(
                'SELECT window_s, method, source_label FROM predictions WHERE event_id = ? ORDER BY seq_order ASC',
                (ev['event_id'],),
            ).fetchall()
        # LLM timed out (503) on pred 1 -> ML prediction preserved, NO llm row written; crash on seq=2 isolated; seq=3 closed!
        self.assertEqual(ev['status'], 'closed')
        self.assertEqual([(p['window_s'], p['method'], p['source_label']) for p in preds], [(30, 'rf', 'occupied_room'), (None, 'rf', 'frying')])

    def test_queue_full_drops_without_blocking(self) -> None:
        gate = threading.Event()
        entered = threading.Event()

        def blocking_pipe(_reading: dict[str, Any]) -> MlStepResult | None:
            entered.set()
            gate.wait(timeout=2.0)
            return None

        orch = RealtimeMlOrchestrator(
            self.db,
            self.settings,
            pipeline=_ScriptedPipeline(blocking_pipe),
            llm_reviewer=None,
            queue_maxsize=1,
        )
        orch.start()
        try:
            self.assertTrue(orch.enqueue_reading(ReadingOut.model_validate({**_make_telemetry(1, 0), 'received_at': _ts(0)})))
            self.assertTrue(entered.wait(timeout=1.0))
            self.assertTrue(orch.enqueue_reading(ReadingOut.model_validate({**_make_telemetry(2, 1), 'received_at': _ts(1)})))
            # Queue of size 1 is now full while worker is busy -> must return False immediately without blocking.
            self.assertFalse(orch.enqueue_reading(ReadingOut.model_validate({**_make_telemetry(3, 2), 'received_at': _ts(2)})))
        finally:
            gate.set()
            self.assertTrue(orch.wait_idle(timeout=2.0))
            orch.stop()

    def test_create_app_lifespan_wires_ml_orchestrator_and_chains_on_reading(self) -> None:
        seen_by_custom_hook: list[int] = []
        opened_pipe = _ScriptedPipeline(
            lambda r: MlStepResult(opened=MlEventOpen('H01', 'R01', 'N01', r['timestamp'], r['timestamp']))
            if r['seq'] == 1
            else None
        )
        app_settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'q.jsonl'),
            mqtt_enabled=True,
            llm_review_mode='mock',
            api_tokens=self.tokens,
        )
        fake_paho_mod = types.SimpleNamespace(
            start=lambda: None,
            stop=lambda: None,
        )
        with patch.object(
            create_app.__globals__['MqttWorker'], 'start', side_effect=fake_paho_mod.start
        ), patch.object(create_app.__globals__['MqttWorker'], 'stop', side_effect=fake_paho_mod.stop):
            app = create_app(
                app_settings,
                self.db,
                ml_pipeline=opened_pipe,
                on_reading=lambda r: seen_by_custom_hook.append(r.seq),
            )
            self.assertIsNotNone(app.state.ml_orchestrator)
            self.assertIsNotNone(app.state.mqtt_worker)
            self.assertFalse(app.state.ml_orchestrator.is_running)

            with TestClient(app) as client:
                self.assertTrue(app.state.ml_orchestrator.is_running)
                res = app.state.mqtt_worker.bridge.handle_message(
                    'iot/v1/H01/N01/telemetry',
                    json.dumps(_make_telemetry(1, 0, pm25=40.0)),
                    received_at=_ts(0),
                )
                self.assertEqual(res.status, 'inserted')
                self.assertTrue(app.state.ml_orchestrator.wait_idle(timeout=2.0))
                ev_list = client.get('/api/v1/events?home_id=H01', headers=self.user_hdr).json()
                self.assertEqual(len(ev_list['items']), 1)

            self.assertFalse(app.state.ml_orchestrator.is_running)
            self.assertEqual(seen_by_custom_hook, [1])

    def test_real_adapter_preserves_300_second_feature_baseline(self) -> None:
        from ml.features import extract_features

        pipeline = resolve_ml_pipeline('rule')
        readings = []
        opened = None
        prediction = None
        for second in range(433):
            voc = 26000 if 350 <= second < 400 else 25000
            packet = _make_telemetry(second, second, pm25=80 if second >= 400 else 10,
                                     voc_raw=24600 if second >= 400 else voc,
                                     temperature=27 if second >= 400 else 25)
            readings.append(packet)
            step = pipeline.process_reading(packet)
            if step is not None and step.opened is not None:
                opened = pipeline._active['N01'].event
            if step is not None and step.predictions:
                prediction = step.predictions[0].prediction
        self.assertEqual(opened.start_at, _ts(400))
        self.assertEqual(prediction['as_of'], _ts(432))
        self.assertEqual(prediction['features']['values']['voc_raw_delta'], -400)
        self.assertEqual(prediction['features'], extract_features(opened, readings, as_of=_ts(432)))

    def test_co2_event_predictions_follow_trigger_availability(self) -> None:
        for scd_fails in (False, True):
            with self.subTest(scd_fails=scd_fails):
                pipeline = resolve_ml_pipeline('rule')
                predictions = []
                closed = None
                for second in range(151):
                    sample_second = second // 5 * 5
                    packet = _make_telemetry(
                        second, second, co2=800 if second >= 60 else 600,
                        sds011='ok' if second < 75 else 'error',
                        scd40='error' if scd_fails and second >= 90 else 'ok',
                    )
                    if packet['scd40_sample_at'] is not None:
                        packet['scd40_sample_at'] = _ts(sample_second)
                    step = pipeline.process_reading(packet)
                    if step is not None:
                        predictions.extend(item.prediction for item in step.predictions)
                        if step.updated is not None and step.updated.status == 'closed':
                            closed = step.updated
                if scd_fails:
                    self.assertEqual(closed.end_at, _ts(85))
                    self.assertEqual([p['window_s'] for p in predictions], [None])
                else:
                    self.assertEqual([p['window_s'] for p in predictions], [30, 60])
                    self.assertTrue(all(p['source_label'] == 'unknown' for p in predictions))

    def test_real_thanh_rule_pipeline_end_to_end_with_replay_frying(self) -> None:
        real_pipeline = resolve_ml_pipeline('rule')
        self.assertIsNotNone(real_pipeline)
        assert real_pipeline is not None

        orch = RealtimeMlOrchestrator(self.db, self.settings, pipeline=real_pipeline, llm_reviewer=mock_review)
        bridge = MqttIngestBridge(self.db, self.settings, on_reading=orch.process_reading)
        for pkt in build_builtin_scenario('frying', home_id='H01', room_id='R01', node_id='N01'):
            res = bridge.handle_message(
                'iot/v1/H01/N01/telemetry',
                json.dumps(pkt),
                received_at=pkt['timestamp'],
            )
            self.assertEqual(res.status, 'inserted')

        app = create_app(self.settings, self.db, llm_reviewer=mock_review)
        with TestClient(app) as client:
            ev_list = client.get('/api/v1/events?home_id=H01', headers=self.user_hdr).json()
            self.assertEqual(len(ev_list['items']), 1)
            event_id = ev_list['items'][0]['event_id']
            detail = client.get(f'/api/v1/events/{event_id}', headers=self.user_hdr).json()
            _assert_def(detail, 'event')
            self.assertEqual(detail['status'], 'closed')
            ml_preds = [p for p in detail['predictions'] if p['method'] == 'rule']
            llm_preds = [p for p in detail['predictions'] if p['method'] == 'llm']
            self.assertEqual([p['window_s'] for p in ml_preds], [30, 60, 120, None])
            self.assertEqual([p['source_label'] for p in ml_preds], ['frying', 'frying', 'frying', 'frying'])
            self.assertEqual(len(llm_preds), 4)
            self.assertEqual(
                [p['follow_up_question'] for p in llm_preds],
                ['Lúc đó có ai đang chiên xào không?'] * 4,
            )

            # Weekly calculator + R1 recommender picks up 'frying' cleanly from the replayed event.
            reports = calculate_weekly_reports(
                self.db,
                home_id='H01',
                week_start='2026-11-23',
                room_id='R01',
                recommender=resolve_weekly_recommender(),
            )
            self.assertEqual(reports[0].by_source[0].source_label, 'frying')
            self.assertTrue(any('chiên xào' in line for line in reports[0].recommendations))

    def test_received_after_as_of_is_excluded_from_real_snapshot(self) -> None:
        from ml.features import extract_features

        pipeline = resolve_ml_pipeline('rule')
        orch = RealtimeMlOrchestrator(self.db, self.settings, pipeline=pipeline)
        readings = []
        for second in range(73):
            packet = _make_telemetry(second, second, pm25=5 if second < 40 else 999 if second == 72 else 80)
            packet['received_at'] = _ts(second if second < 72 else 75)
            readings.append(packet)
            orch.process_reading(ReadingOut.model_validate(packet))
        event = pipeline._active['N01'].event
        with self.db.read() as conn:
            row = conn.execute('SELECT features_json FROM predictions WHERE window_s=30').fetchone()
        saved = json.loads(row['features_json'])
        self.assertEqual(saved['values']['pm25_peak'], 80)
        self.assertEqual(saved, extract_features(event, readings, as_of=_ts(72)))

    def test_never_backfills_prediction_before_detection_was_available(self) -> None:
        pipeline = resolve_ml_pipeline('rule')
        orch = RealtimeMlOrchestrator(self.db, self.settings, pipeline=pipeline)
        for second in range(80):
            packet = _make_telemetry(second, second, pm25=5 if second < 40 else 80)
            packet['received_at'] = _ts(second if second < 40 else second + 100)
            orch.process_reading(ReadingOut.model_validate(packet))
        with self.db.read() as conn:
            count = conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
        self.assertEqual(count, 0)


if __name__ == '__main__':
    unittest.main()

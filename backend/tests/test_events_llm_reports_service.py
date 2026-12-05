"""Unit tests for Week 1 Slice 5A: events, predictions, LLM review, and weekly reports."""
from __future__ import annotations

import copy
import json
import time
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database
from backend.app.core.errors import AppError
from backend.app.schemas import (
    EventCreateIn,
    EventPatchIn,
    LabelCreateIn,
    LabelPatchIn,
    LlmReviewRequest,
    PredictionCreateIn,
    WeeklyReportOut,
)
from backend.app.services.events import (
    create_event,
    create_prediction,
    get_event_detail,
    list_events,
    patch_event,
)
from backend.app.services.ingest import register_home, register_node
from backend.app.services.labels import create_label, patch_label
from backend.app.services.llm_review import run_llm_review
from backend.app.services.reports import get_weekly_report, upsert_weekly_report

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
REST_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'rest_api.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_schema(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


class TestEventsLlmAndReportsServices(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings(llm_timeout_s=0.1)
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_home(self.db, 'H02', 'Home 2')
        register_node(self.db, 'N01', 'H01', 'R01')
        register_node(self.db, 'N02', 'H02', 'R01')
        self.tok_h01 = TokenInfo('u1', 'user', frozenset({'H01'}))
        self.tok_svc = TokenInfo('svc', 'service', frozenset({'*'}))

    def tearDown(self) -> None:
        self.db.close()

    def test_scenario_4_full_event_flow_idempotency_llm_and_ground_truth(self) -> None:
        # Prepare a completed+confirmed overlapping label in H01/R01.
        lbl, _ = create_label(self.db, self.tok_h01, LabelCreateIn.model_validate(REST_FX['label_create_request']))
        lbl = patch_label(self.db, self.tok_h01, lbl.label_id, LabelPatchIn.model_validate(REST_FX['label_patch_request']))

        # 1. Create event twice with same Idempotency-Key -> same event_id, second is replayed=True.
        ev_req = EventCreateIn.model_validate(EVENT_FX['event_create_request'])
        e1, rep1 = create_event(self.db, self.tok_svc, ev_req, idempotency_key='ev-key-1')
        e2, rep2 = create_event(self.db, self.tok_svc, ev_req, idempotency_key='ev-key-1')
        self.assertFalse(rep1)
        self.assertTrue(rep2)
        self.assertEqual(e1.event_id, e2.event_id)
        eid = e1.event_id

        # Same key with different payload -> 409 CONFLICT.
        diff_req = EventCreateIn.model_validate({**EVENT_FX['event_create_request'], 'detected_at': '2026-11-26T01:00:05Z'})
        with self.assertRaises(AppError) as ctx:
            create_event(self.db, self.tok_svc, diff_req, idempotency_key='ev-key-1')
        self.assertEqual(ctx.exception.code, 'CONFLICT')

        # 2. Save ML prediction P1 with Idempotency-Key retry.
        p1_req = PredictionCreateIn.model_validate(EVENT_FX['prediction_create_request'])
        p1, p1_rep1 = create_prediction(self.db, self.tok_svc, eid, p1_req, idempotency_key='pred-1')
        p1_again, p1_rep2 = create_prediction(self.db, self.tok_svc, eid, p1_req, idempotency_key='pred-1')
        self.assertFalse(p1_rep1)
        self.assertTrue(p1_rep2)
        self.assertEqual(p1.prediction_id, p1_again.prediction_id)

        # 3. Call LLM review and verify strict anonymization (no IDs leaked).
        seen_inputs: list[dict[str, Any]] = []

        def fake_reviewer(anon_payload: dict[str, Any]) -> dict[str, Any]:
            seen_inputs.append(anon_payload)
            return copy.deepcopy(EVENT_FX['llm_review_response'])

        rev_req = LlmReviewRequest.model_validate({
            **EVENT_FX['llm_review_request'],
            'event_id': eid,
            'review_of_prediction_id': p1.prediction_id,
        })
        rev_res = run_llm_review(self.db, self.settings, self.tok_svc, rev_req, reviewer=fake_reviewer)
        _assert_schema(rev_res.model_dump(mode='json'), 'llmReviewResponse')
        for forbidden_key in ('event_id', 'review_of_prediction_id', 'home_id', 'room_id', 'node_id'):
            self.assertNotIn(forbidden_key, seen_inputs[0])

        # 4. Save LLM prediction P2 pointing to P1 (same as_of -> becomes latest by seq_order).
        p2_req = PredictionCreateIn.model_validate({
            **EVENT_FX['llm_prediction_request'],
            'review_of_prediction_id': p1.prediction_id,
        })
        p2, _ = create_prediction(self.db, self.tok_svc, eid, p2_req, idempotency_key='pred-2')

        mid_summary, _ = list_events(self.db, self.tok_h01)
        self.assertEqual(mid_summary[0].latest_prediction.prediction_id, p2.prediction_id)
        self.assertEqual(mid_summary[0].latest_prediction.method, 'llm')

        # 5. Update ongoing snapshot -> reject older snapshot (409) -> close event -> idempotent re-close.
        early_patch = EventPatchIn.model_validate({
            'status': 'ongoing',
            'end_at': None,
            'features': EVENT_FX['prediction_create_request']['features'],
        })
        patch_event(self.db, self.tok_svc, eid, early_patch)

        stale_snap = copy.deepcopy(EVENT_FX['prediction_create_request']['features'])
        stale_snap['as_of'] = '2026-11-26T01:01:00Z'
        with self.assertRaises(AppError) as ctx:
            patch_event(self.db, self.tok_svc, eid, EventPatchIn.model_validate({
                'status': 'ongoing', 'end_at': None, 'features': stale_snap,
            }))
        self.assertEqual(ctx.exception.code, 'CONFLICT')

        close_patch = EventPatchIn.model_validate(EVENT_FX['event_patch_request'])
        patched = patch_event(self.db, self.tok_svc, eid, close_patch)
        self.assertEqual(patched.status, 'closed')
        # Re-applying identical closed patch is idempotent.
        self.assertEqual(patch_event(self.db, self.tok_svc, eid, close_patch).status, 'closed')
        # Reopening closed event rejected with 409 CONFLICT.
        with self.assertRaises(AppError) as ctx:
            patch_event(self.db, self.tok_svc, eid, early_patch)
        self.assertEqual(ctx.exception.code, 'CONFLICT')

        # 6. Save final prediction P3 and validate detail + summary against v1.schema.json.
        p3_req = PredictionCreateIn.model_validate(EVENT_FX['final_prediction_request'])
        p3, _ = create_prediction(self.db, self.tok_svc, eid, p3_req, idempotency_key='pred-3')

        detail = get_event_detail(self.db, self.tok_h01, eid)
        _assert_schema(detail.model_dump(mode='json'), 'event')
        self.assertEqual(detail.label_ids, [lbl.label_id])
        self.assertEqual([p.prediction_id for p in detail.predictions], [p1.prediction_id, p2.prediction_id, p3.prediction_id])

        summaries, next_cur = list_events(self.db, self.tok_h01, source_label='unknown')
        self.assertIsNone(next_cur)
        self.assertEqual(len(summaries), 1)
        _assert_schema(summaries[0].model_dump(mode='json'), 'eventSummary')
        self.assertEqual(summaries[0].latest_prediction.prediction_id, p3.prediction_id)

    def test_stored_event_and_prediction_snapshots_with_nox_remain_readable(self) -> None:
        event, _ = create_event(self.db, self.tok_svc, EventCreateIn.model_validate(EVENT_FX['event_create_request']))
        close_patch = EventPatchIn.model_validate(EVENT_FX['event_patch_request'])
        patch_event(self.db, self.tok_svc, event.event_id, close_patch)
        prediction, _ = create_prediction(
            self.db, self.tok_svc, event.event_id,
            PredictionCreateIn.model_validate(EVENT_FX['final_prediction_request']),
        )
        legacy_event = close_patch.features.model_dump()
        legacy_event['values']['nox_raw_delta'] = 42
        legacy_prediction = copy.deepcopy(EVENT_FX['final_prediction_request']['features'])
        legacy_prediction['values']['nox_raw_delta'] = 42
        with self.db.transaction() as conn:
            conn.execute('UPDATE detected_events SET features_json = ? WHERE event_id = ?',
                         (json.dumps(legacy_event), event.event_id))
            conn.execute('UPDATE predictions SET features_json = ? WHERE prediction_id = ?',
                         (json.dumps(legacy_prediction), prediction.prediction_id))

        detail = get_event_detail(self.db, self.tok_h01, event.event_id).model_dump()
        _assert_schema(detail, 'event')
        self.assertEqual(detail['features'], close_patch.features.model_dump())
        self.assertEqual(detail['predictions'][0]['features'], EVENT_FX['final_prediction_request']['features'])
        self.assertEqual(patch_event(self.db, self.tok_svc, event.event_id, close_patch).status, 'closed')
        with self.db.read() as conn:
            stored = conn.execute('SELECT features_json FROM detected_events').fetchone()[0]
        self.assertEqual(json.loads(stored)['values']['nox_raw_delta'], 42)

    def test_llm_review_failure_modes_return_503_and_keep_ml_prediction(self) -> None:
        e1, _ = create_event(self.db, self.tok_svc, EventCreateIn.model_validate(EVENT_FX['event_create_request']))
        p1, _ = create_prediction(
            self.db, self.tok_svc, e1.event_id, PredictionCreateIn.model_validate(EVENT_FX['prediction_create_request'])
        )
        rev_req = LlmReviewRequest.model_validate({
            **EVENT_FX['llm_review_request'],
            'event_id': e1.event_id,
            'review_of_prediction_id': p1.prediction_id,
        })

        def slow_reviewer(_: dict[str, Any]) -> dict[str, Any]:
            time.sleep(0.35)
            return EVENT_FX['llm_review_response']

        def crashing_reviewer(_: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError('Upstream 502')

        def bad_schema_reviewer(_: dict[str, Any]) -> dict[str, Any]:
            return {'source_label': 'not_a_real_label'}

        for reviewer in (None, slow_reviewer, crashing_reviewer, bad_schema_reviewer):
            with self.assertRaises(AppError) as ctx:
                run_llm_review(self.db, self.settings, self.tok_svc, rev_req, reviewer=reviewer)
            self.assertEqual(ctx.exception.status_code, 503)
            self.assertEqual(ctx.exception.code, 'SERVICE_UNAVAILABLE')

        # Original ML prediction remains intact.
        detail = get_event_detail(self.db, self.tok_h01, e1.event_id)
        self.assertEqual(len(detail.predictions), 1)
        self.assertEqual(detail.predictions[0].prediction_id, p1.prediction_id)

    def test_weekly_report_upsert_fetch_no_report_monday_check_and_auth(self) -> None:
        # Missing report -> 404 NO_REPORT.
        with self.assertRaises(AppError) as ctx:
            get_weekly_report(self.db, self.tok_h01, home_id='H01', week_start='2026-11-23', room_id='R01')
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.code, 'NO_REPORT')

        # Non-Monday date -> 400 VALIDATION_ERROR.
        with self.assertRaises(AppError) as ctx:
            get_weekly_report(self.db, self.tok_h01, home_id='H01', week_start='2026-11-24')
        self.assertEqual(ctx.exception.status_code, 400)

        # Upsert room-level and home-level reports for the same week_start.
        room_rep = WeeklyReportOut.model_validate(REST_FX['weekly_report'])
        home_rep = WeeklyReportOut.model_validate({**REST_FX['weekly_report'], 'room_id': None, 'coverage_ratio': None})
        upsert_weekly_report(self.db, room_rep)
        upsert_weekly_report(self.db, home_rep)

        got_room = get_weekly_report(self.db, self.tok_h01, home_id='H01', week_start='2026-11-23', room_id='R01')
        got_home = get_weekly_report(self.db, self.tok_h01, home_id='H01', week_start='2026-11-23', room_id=None)
        _assert_schema(got_room.model_dump(mode='json'), 'weeklyReport')
        _assert_schema(got_home.model_dump(mode='json'), 'weeklyReport')
        self.assertEqual(got_room.room_id, 'R01')
        self.assertIsNone(got_home.room_id)
        self.assertIsNone(got_home.coverage_ratio)

        # Cross-home report access -> 403 FORBIDDEN.
        with self.assertRaises(AppError) as ctx:
            get_weekly_report(self.db, self.tok_h01, home_id='H02', week_start='2026-11-23')
        self.assertEqual(ctx.exception.status_code, 403)


if __name__ == '__main__':
    unittest.main()

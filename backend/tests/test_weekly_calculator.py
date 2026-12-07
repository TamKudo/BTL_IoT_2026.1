"""Unit and API integration tests for backend/reports/weekly_calculator.py (Chặng 8A)."""
from __future__ import annotations

import io
import json
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database, format_utc
from backend.app.core.errors import AppError
from backend.app.schemas import EventCreateIn, EventPatchIn, PredictionCreateIn
from backend.app.services.events import create_event, create_prediction, patch_event
from backend.app.services.ingest import ingest_telemetry, register_home, register_node
from backend.reports.weekly_calculator import (
    calculate_and_store_weekly_reports,
    calculate_weekly_reports,
    main,
    resolve_weekly_recommender,
)
from llm.weekly_recommender import recommend as r1_recommend

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))
TEL_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_weekly_schema(instance: dict[str, Any]) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': '#/$defs/weeklyReport'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError('weeklyReport schema errors: ' + '; '.join(e.message for e in errors))


def _iso(dt: datetime) -> str:
    return format_utc(dt)


class TestWeeklyCalculator(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            llm_timeout_s=0.15,
            api_tokens={
                'tok-h01': TokenInfo('u1', 'user', frozenset({'H01'})),
                'tok-svc': TokenInfo('s1', 'service', frozenset({'*'})),
            },
        )
        self.svc = TokenInfo('s1', 'service', frozenset({'*'}))
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1', timezone='Asia/Ho_Chi_Minh')
        register_node(self.db, 'N01', 'H01', 'R01', is_reference=True)
        self._seq_counter: dict[tuple[str, str], int] = {}

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _add_reading(
        self,
        *,
        node_id: str,
        room_id: str,
        ts: datetime | None,
        pm25: float | None,
        boot_id: str = 'B001',
        time_synced: bool = True,
    ) -> None:
        key = (node_id, boot_id)
        seq = self._seq_counter.get(key, 0)
        self._seq_counter[key] = seq + 1
        base = dict(TEL_FX['valid'])
        ts_str = _iso(ts) if ts is not None else None
        flags = dict(base['sensor_flags'])
        if pm25 is None:
            flags['sds011'] = 'error'
            pm10: float | None = None
        else:
            flags['sds011'] = 'ok'
            pm10 = pm25 + 5.0
        payload = {
            **base,
            'home_id': 'H01',
            'room_id': room_id,
            'node_id': node_id,
            'boot_id': boot_id,
            'seq': seq,
            'uptime_ms': (seq + 1) * 1000,
            'timestamp': ts_str,
            'pm25': pm25,
            'pm10': pm10,
            'scd40_sample_at': ts_str if time_synced else None,
            'time_synced': time_synced,
            'sensor_flags': flags,
        }
        res = ingest_telemetry(
            self.db,
            self.settings,
            payload,
            received_at=ts_str or '2026-11-23T01:00:00.000Z',
        )
        self.assertIn(res.status, ('inserted', 'unsynced'), f'Ingest failed: {res}')

    def _add_event(
        self,
        *,
        node_id: str,
        room_id: str,
        start_dt: datetime,
        end_dt: datetime | None,
        predictions: list[tuple[str, str, datetime]] | None = None,
    ) -> str:
        """Create event and optional predictions: list of (method, source_label, as_of_dt)."""
        ev_out, _ = create_event(
            self.db,
            self.svc,
            EventCreateIn(
                home_id='H01',
                room_id=room_id,
                node_id=node_id,
                start_at=_iso(start_dt),
                detected_at=_iso(start_dt),
                feature_version='features_v1',
            ),
        )
        eid = ev_out.event_id
        if end_dt is not None:
            patch_event(
                self.db,
                self.svc,
                eid,
                EventPatchIn(status='closed', end_at=_iso(end_dt), features=None),
            )
        last_ml_id: str | None = None
        for method, label, as_of in predictions or []:
            as_of_iso = _iso(as_of)
            feat = {'as_of': as_of_iso, 'values': dict(EVENT_FX['prediction_create_request']['features']['values'])}
            if method == 'llm':
                assert last_ml_id is not None
                p_in = PredictionCreateIn.model_validate({
                    'window_s': None,
                    'as_of': as_of_iso,
                    'feature_version': 'features_v1',
                    'features': feat,
                    'source_label': label,
                    'confidence': None,
                    'model_version': 'mock-review-v1',
                    'method': 'llm',
                    'decision_status': 'accepted',
                    'review_of_prediction_id': last_ml_id,
                    'explanation': 'Đánh giá bởi LLM',
                    'follow_up_question': None,
                })
            else:
                p_in = PredictionCreateIn.model_validate({
                    'window_s': None,
                    'as_of': as_of_iso,
                    'feature_version': 'features_v1',
                    'features': feat,
                    'source_label': label,
                    'confidence': 0.85,
                    'model_version': f'{method}-v1',
                    'method': method,
                    'decision_status': 'accepted',
                    'review_of_prediction_id': None,
                })
            p_out, _ = create_prediction(self.db, self.svc, eid, p_in)
            if method != 'llm':
                last_ml_id = p_out.prediction_id
        return eid

    def test_vietnam_timezone_boundaries_1hz_dedup_and_reference_node(self) -> None:
        # Week 2026-11-23 (Monday 00:00 UTC+7 = 2026-11-22T17:00:00.000Z)
        # to   2026-11-30 (Monday 00:00 UTC+7 = 2026-11-29T17:00:00.000Z)
        register_node(self.db, 'N01_BACKUP', 'H01', 'R01', is_reference=False)

        wk_start = datetime(2026, 11, 22, 17, 0, 0, tzinfo=timezone.utc)
        wk_end = datetime(2026, 11, 29, 17, 0, 0, tzinfo=timezone.utc)

        # Outside week (must be excluded): 1ms before start, and exact end boundary.
        self._add_reading(node_id='N01', room_id='R01', ts=wk_start - timedelta(milliseconds=1), pm25=500.0)
        self._add_reading(node_id='N01', room_id='R01', ts=wk_end, pm25=500.0)

        # Inside week at exact start second: 2 readings in same integer second (latest=60.0 wins!).
        self._add_reading(node_id='N01', room_id='R01', ts=wk_start, pm25=12.0, boot_id='B001')
        self._add_reading(
            node_id='N01', room_id='R01', ts=wk_start + timedelta(milliseconds=600), pm25=60.0, boot_id='B002'
        )
        # Second +1: real zero pm25=0.0 (must count as valid second!).
        self._add_reading(node_id='N01', room_id='R01', ts=wk_start + timedelta(seconds=1), pm25=0.0)
        # Second +2: null pm25 (must be skipped, never treated as 0).
        self._add_reading(node_id='N01', room_id='R01', ts=wk_start + timedelta(seconds=2), pm25=None)
        # Unsynced reading (must be excluded).
        self._add_reading(node_id='N01', room_id='R01', ts=None, pm25=999.0, boot_id='B003', time_synced=False)
        # Last millisecond inside week: 2026-11-29T16:59:59.500Z (included!).
        self._add_reading(node_id='N01', room_id='R01', ts=wk_end - timedelta(milliseconds=500), pm25=30.0)

        # Non-reference node readings & event in same room must be ignored completely.
        self._add_reading(node_id='N01_BACKUP', room_id='R01', ts=wk_start, pm25=888.0)
        self._add_event(
            node_id='N01_BACKUP',
            room_id='R01',
            start_dt=wk_start,
            end_dt=wk_start + timedelta(seconds=5),
            predictions=[('rf', 'incense', wk_start + timedelta(seconds=5))],
        )

        # Event on reference node covering first 3 seconds (slot 0: 60.0, slot 1: 0.0, slot 2: null).
        self._add_event(
            node_id='N01',
            room_id='R01',
            start_dt=wk_start - timedelta(seconds=10),  # spans before week start -> clipped!
            end_dt=wk_start + timedelta(seconds=3),
            predictions=[('rf', 'frying', wk_start + timedelta(seconds=3))],
        )

        reports = calculate_weekly_reports(
            self.db,
            home_id='H01',
            week_start='2026-11-23',
            room_id='R01',
            expected_seconds=10,
            generated_at='2026-11-30T01:00:00Z',
        )
        self.assertEqual(len(reports), 1)
        r = reports[0]
        _assert_weekly_schema(r.model_dump(mode='json'))
        self.assertEqual(r.week_end, '2026-11-30')
        # Valid 1Hz slots in week: wk_start (+0), wk_start+1s (+1), wk_end-0.5s (+1) -> 3/10 = 0.3
        self.assertEqual(r.coverage_ratio, 0.3)
        self.assertEqual(len(r.by_source), 1)
        frying = r.by_source[0]
        self.assertEqual(frying.source_label, 'frying')
        self.assertEqual(frying.event_count, 1)
        # Only 2 valid PM2.5 seconds inside event (slot 0: 60.0, slot 1: 0.0; slot 2 was null).
        self.assertEqual(frying.duration_s, 2)
        self.assertEqual(frying.pm25_integral_ug_min_m3, 1.0)  # (60.0 + 0.0) / 60
        self.assertEqual(r.unclassified_duration_s, 0)

    def test_overlap_routes_to_mixed_same_source_no_double_count_and_llm_ignored(self) -> None:
        base = datetime(2026, 11, 24, 2, 0, 0, tzinfo=timezone.utc)
        # 12 seconds of valid readings (t=0..11), each pm25=60.0 -> 1.0 ug*min/m3 per second.
        for i in range(12):
            self._add_reading(node_id='N01', room_id='R01', ts=base + timedelta(seconds=i), pm25=60.0)

        # Event 1: [0, 4) -> ML predicts 'frying' (earlier 'rule' said 'incense', newer 'rf' wins;
        # LLM review says 'boiling' -> MUST be ignored for weekly stats!).
        self._add_event(
            node_id='N01',
            room_id='R01',
            start_dt=base,
            end_dt=base + timedelta(seconds=4),
            predictions=[
                ('rule', 'incense', base + timedelta(seconds=2)),
                ('rf', 'frying', base + timedelta(seconds=4)),
                ('llm', 'boiling', base + timedelta(seconds=4)),
            ],
        )
        # Event 2: [2, 6) -> 'incense' (overlaps Event 1 on seconds 2, 3 -> 'mixed'!).
        self._add_event(
            node_id='N01',
            room_id='R01',
            start_dt=base + timedelta(seconds=2),
            end_dt=base + timedelta(seconds=6),
            predictions=[('xgb', 'incense', base + timedelta(seconds=6))],
        )
        # Event 3: [4, 7) -> also 'incense' (overlaps Event 2 on seconds 4, 5 -> SAME source, counted once!).
        self._add_event(
            node_id='N01',
            room_id='R01',
            start_dt=base + timedelta(seconds=4),
            end_dt=base + timedelta(seconds=7),
            predictions=[('rf', 'incense', base + timedelta(seconds=7))],
        )
        # Event 4: [8, 10) -> NO prediction at all -> falls back to 'unknown'!
        self._add_event(
            node_id='N01',
            room_id='R01',
            start_dt=base + timedelta(seconds=8),
            end_dt=base + timedelta(seconds=10),
            predictions=[],
        )
        # Seconds 7, 10, 11 are outside any event -> must NOT appear in by_source!

        report = calculate_weekly_reports(
            self.db,
            home_id='H01',
            week_start='2026-11-23',
            room_id='R01',
            generated_at='2026-11-30T01:00:00Z',
        )[0]
        _assert_weekly_schema(report.model_dump(mode='json'))
        self.assertIsNone(report.coverage_ratio)  # No expected_seconds declared.

        by_label = {item.source_label: item for item in report.by_source}
        self.assertNotIn('boiling', by_label)  # LLM prediction ignored!
        self.assertEqual(set(by_label), {'frying', 'incense', 'mixed', 'unknown'})

        # Seconds 0, 1 -> frying (2s, 2.0); event_count=1
        self.assertEqual((by_label['frying'].event_count, by_label['frying'].duration_s), (1, 2))
        self.assertEqual(by_label['frying'].pm25_integral_ug_min_m3, 2.0)

        # Seconds 2, 3 -> mixed (2s, 2.0); event_count=0 (from overlap of frying + incense)
        self.assertEqual((by_label['mixed'].event_count, by_label['mixed'].duration_s), (0, 2))
        self.assertEqual(by_label['mixed'].pm25_integral_ug_min_m3, 2.0)

        # Seconds 4, 5, 6 -> incense (3s, 3.0 — NO double count on 4,5); event_count=2
        self.assertEqual((by_label['incense'].event_count, by_label['incense'].duration_s), (2, 3))
        self.assertEqual(by_label['incense'].pm25_integral_ug_min_m3, 3.0)

        # Seconds 8, 9 -> unknown (2s, 2.0); event_count=1
        self.assertEqual((by_label['unknown'].event_count, by_label['unknown'].duration_s), (1, 2))
        self.assertEqual(by_label['unknown'].pm25_integral_ug_min_m3, 2.0)
        self.assertEqual(report.unclassified_duration_s, 2)

    def test_multi_room_home_aggregation_ongoing_event_and_api_roundtrip(self) -> None:
        register_node(self.db, 'N02', 'H01', 'R02', is_reference=True)
        base = datetime(2026, 11, 25, 3, 0, 0, tzinfo=timezone.utc)

        # R01: 4 valid readings (pm25=30.0), event [0, 3) -> 'incense' (3s, 1.5 ug*min/m3).
        for i in range(4):
            self._add_reading(node_id='N01', room_id='R01', ts=base + timedelta(seconds=i), pm25=30.0)
        self._add_event(
            node_id='N01',
            room_id='R01',
            start_dt=base,
            end_dt=base + timedelta(seconds=3),
            predictions=[('rf', 'incense', base + timedelta(seconds=3))],
        )

        # R02: 6 valid readings (pm25=60.0), ongoing event starting at t=1 clipped at generated_at=t+4 -> 3s (1,2,3).
        for i in range(6):
            self._add_reading(node_id='N02', room_id='R02', ts=base + timedelta(seconds=i), pm25=60.0)
        self._add_event(
            node_id='N02',
            room_id='R02',
            start_dt=base + timedelta(seconds=1),
            end_dt=None,
            predictions=[('rf', 'incense', base + timedelta(seconds=2))],
        )

        stored = calculate_and_store_weekly_reports(
            self.db,
            home_id='H01',
            week_start='2026-11-23',
            expected_seconds={'R01': 5, 'R02': 10},
            generated_at=_iso(base + timedelta(seconds=4)),
        )
        self.assertEqual([r.room_id for r in stored], ['R01', 'R02', None])

        # Home-wide coverage: (4 + 6) / (5 + 10) = 10/15 = 0.666667
        home_rpt = stored[-1]
        self.assertEqual(home_rpt.coverage_ratio, round(10 / 15, 6))
        self.assertEqual(len(home_rpt.by_source), 1)
        self.assertEqual(home_rpt.by_source[0].event_count, 2)
        self.assertEqual(home_rpt.by_source[0].duration_s, 6)
        self.assertEqual(home_rpt.by_source[0].pm25_integral_ug_min_m3, 4.5)  # 1.5 + 3.0

        # Verify persisted reports are served cleanly by GET /api/v1/reports/weekly.
        app = create_app(self.settings, self.db)
        with TestClient(app, raise_server_exceptions=False) as client:
            hdr = {'Authorization': 'Bearer tok-h01'}
            r_room = client.get('/api/v1/reports/weekly?home_id=H01&room_id=R01&week_start=2026-11-23', headers=hdr)
            self.assertEqual(r_room.status_code, 200)
            _assert_weekly_schema(r_room.json())
            self.assertEqual(r_room.json()['coverage_ratio'], 0.8)

            r_home = client.get('/api/v1/reports/weekly?home_id=H01&week_start=2026-11-23', headers=hdr)
            self.assertEqual(r_home.status_code, 200)
            _assert_weekly_schema(r_home.json())
            self.assertIsNone(r_home.json()['room_id'])
            self.assertEqual(r_home.json()['by_source'][0]['pm25_integral_ug_min_m3'], 4.5)

    def test_recommender_anonymization_coverage_gate_timeout_and_bad_output(self) -> None:
        base = datetime(2026, 11, 24, 1, 0, 0, tzinfo=timezone.utc)
        for i in range(8):
            self._add_reading(node_id='N01', room_id='R01', ts=base + timedelta(seconds=i), pm25=60.0)
        self._add_event(
            node_id='N01',
            room_id='R01',
            start_dt=base,
            end_dt=base + timedelta(seconds=8),
            predictions=[('rf', 'frying', base + timedelta(seconds=8))],
        )

        seen_payloads: list[dict[str, Any]] = []

        def good_recommender(stats: dict[str, Any]) -> list[str]:
            seen_payloads.append(stats)
            return ['  Mở máy hút mùi khi chiên xào. ', '', 'Theo dõi thông gió phòng bếp.']

        # Coverage 8/10 = 0.8 >= 0.7 -> calls recommender with anonymized payload.
        ok_rpt = calculate_weekly_reports(
            self.db,
            home_id='H01',
            week_start='2026-11-23',
            room_id='R01',
            expected_seconds=10,
            recommender=good_recommender,
        )[0]
        self.assertEqual(
            ok_rpt.recommendations,
            ['Mở máy hút mùi khi chiên xào.', 'Theo dõi thông gió phòng bếp.'],
        )
        self.assertEqual(len(seen_payloads), 1)
        self.assertNotIn('home_id', seen_payloads[0])
        self.assertNotIn('room_id', seen_payloads[0])
        self.assertEqual(seen_payloads[0]['scope'], 'room')

        # Coverage 8/20 = 0.4 < 0.7 -> skips recommender and returns [].
        seen_payloads.clear()
        low_cov = calculate_weekly_reports(
            self.db,
            home_id='H01',
            week_start='2026-11-23',
            room_id='R01',
            expected_seconds=20,
            recommender=good_recommender,
        )[0]
        self.assertEqual(low_cov.recommendations, [])
        self.assertEqual(seen_payloads, [])

        # Timeout, runtime error, and invalid output all degrade cleanly to [].
        def slow_rec(_stats: dict[str, Any]) -> list[str]:
            time.sleep(0.25)
            return ['Quá hạn']

        def failing_rec(_stats: dict[str, Any]) -> list[str]:
            raise RuntimeError('LLM unavailable')

        def bad_type_rec(_stats: dict[str, Any]) -> Any:
            return {'text': 'not a list'}

        for bad_fn in (slow_rec, failing_rec, bad_type_rec):
            rpt = calculate_weekly_reports(
                self.db,
                home_id='H01',
                week_start='2026-11-23',
                room_id='R01',
                expected_seconds=10,
                recommender=bad_fn,
                llm_timeout_s=0.05,
            )[0]
            self.assertEqual(rpt.recommendations, [])

    def test_validation_errors_and_cli_dry_run_and_write(self) -> None:
        with self.assertRaises(AppError) as err_home:
            calculate_weekly_reports(self.db, home_id='H99', week_start='2026-11-23')
        self.assertEqual(err_home.exception.code, 'NOT_FOUND')

        with self.assertRaises(AppError) as err_room:
            calculate_weekly_reports(self.db, home_id='H01', week_start='2026-11-23', room_id='R99')
        self.assertEqual(err_room.exception.code, 'NOT_FOUND')

        with self.assertRaises(AppError) as err_day:
            calculate_weekly_reports(self.db, home_id='H01', week_start='2026-11-24')  # Tuesday
        self.assertEqual(err_day.exception.code, 'VALIDATION_ERROR')

        with self.assertRaises(AppError) as err_exp:
            calculate_weekly_reports(self.db, home_id='H01', week_start='2026-11-23', expected_seconds=0)
        self.assertEqual(err_exp.exception.code, 'VALIDATION_ERROR')

        # CLI test against a temporary SQLite file.
        db_file = str(Path(self._tmp.name) / 'cli_weekly.db')
        cli_db = Database(db_file)
        cli_db.init_schema()
        register_home(cli_db, 'H01', 'Home 1')
        register_node(cli_db, 'N01', 'H01', 'R01', is_reference=True)
        cli_db.close()

        self.assertIs(resolve_weekly_recommender(), r1_recommend)

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            rc = main(['--home', 'H01', '--week-start', '2026-11-23', '--db', db_file, '--dry-run'])
        self.assertEqual(rc, 0)
        parsed = json.loads(stdout.getvalue())
        self.assertEqual(len(parsed), 2)  # R01 + home-wide
        for item in parsed:
            _assert_weekly_schema(item)
            self.assertTrue(len(item['recommendations']) >= 1)

        stdout_no_rec = io.StringIO()
        with redirect_stdout(stdout_no_rec):
            rc_no_rec = main([
                '--home', 'H01', '--week-start', '2026-11-23', '--db', db_file, '--no-recommendations', '--dry-run',
            ])
        self.assertEqual(rc_no_rec, 0)
        for item in json.loads(stdout_no_rec.getvalue()):
            self.assertEqual(item['recommendations'], [])

        # Dry-run must NOT have written rows.
        check_db = Database(db_file)
        with check_db.read() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM weekly_reports').fetchone()[0], 0)
        check_db.close()

        # Real run writes both room and home-wide rows.
        stdout2 = io.StringIO()
        with redirect_stdout(stdout2):
            rc2 = main(['--home', 'H01', '--week-start', '2026-11-23', '--expected-seconds', '100', '--db', db_file])
        self.assertEqual(rc2, 0)
        check_db2 = Database(db_file)
        with check_db2.read() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM weekly_reports').fetchone()[0], 2)
        check_db2.close()

        # Non-Monday CLI error exits cleanly with code 1.
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as sys_err:
            main(['--home', 'H01', '--week-start', '2026-11-24', '--db', db_file])
        self.assertEqual(sys_err.exception.code, 1)


if __name__ == '__main__':
    unittest.main()

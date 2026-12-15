"""Automatic reports: local-week boundaries, refresh, fault isolation and lifespan."""
from __future__ import annotations

import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo, load_settings
from backend.app.core.db import Database, format_utc
from backend.app.schemas import EventCreateIn, EventPatchIn
from backend.app.services.events import create_event, patch_event
from backend.app.services.ingest import ingest_telemetry, register_home, register_node
from backend.app.services.reports import get_weekly_report
from backend.app.workers.weekly_reports import WeeklyReportWorker, logger
from backend.reports.weekly_calculator import calculate_and_store_weekly_reports
from backend.scripts.demo_scenarios import build_builtin_scenario


class TestWeeklyReportWorker(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.db.init_schema()
        self.now = datetime(2026, 12, 13, 17, 1, tzinfo=UTC)  # Monday in VN, Sunday in UTC
        self.settings = Settings(api_tokens={'user': TokenInfo('user', 'user', frozenset({'H01'}))})
        self.svc = TokenInfo('svc', 'service', frozenset({'*'}))
        register_home(self.db, 'H01', 'Home 1', timezone='Asia/Ho_Chi_Minh')
        register_home(self.db, 'H02', 'Home 2', timezone='UTC')
        register_node(self.db, 'N01', 'H01', 'R01')
        register_node(self.db, 'N02', 'H01', 'R02')
        register_node(self.db, 'N03', 'H02', 'R03')

    def tearDown(self):
        self.db.close()

    def _seed_event(self, offset=0):
        start = self.now - timedelta(seconds=60) + timedelta(seconds=offset)
        rows = build_builtin_scenario('frying', boot_id=f'B{offset}', base_utc=start)[:5]
        for row in rows:
            result = ingest_telemetry(self.db, self.settings, row, received_at=row['timestamp'])
            self.assertEqual(result.status, 'inserted')
        event, _ = create_event(self.db, self.svc, EventCreateIn(
            home_id='H01', room_id='R01', node_id='N01', start_at=format_utc(start),
            detected_at=format_utc(start), feature_version='features_v1'))
        patch_event(self.db, self.svc, event.event_id, EventPatchIn(
            status='closed', end_at=format_utc(start + timedelta(seconds=5)), features=None))

    def test_current_previous_local_weeks_rooms_and_upsert_new_events(self):
        self._seed_event()
        worker = WeeklyReportWorker(self.db, clock=lambda: self.now)
        self.assertEqual(worker.run_once(), 10)
        with self.db.read() as conn:
            rows = conn.execute('SELECT home_id, week_start FROM weekly_reports').fetchall()
        self.assertEqual(len(rows), 10)
        self.assertEqual({r['week_start'] for r in rows if r['home_id'] == 'H01'}, {'2026-12-07', '2026-12-14'})
        self.assertEqual({r['week_start'] for r in rows if r['home_id'] == 'H02'}, {'2026-11-30', '2026-12-07'})
        self._seed_event(offset=20)
        worker.run_once()
        report = get_weekly_report(self.db, self.svc, home_id='H01', week_start='2026-12-14', room_id='R01')
        self.assertEqual(sum(r.event_count for r in report.by_source), 2)
        self.assertEqual(report.generated_at, format_utc(self.now))
        self.assertIsNone(report.coverage_ratio)  # do not invent a collection schedule
        self.assertTrue(report.recommendations)
        with self.db.read() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM weekly_reports').fetchone()[0], 10)

    def test_week_rollover_backfills_previous_week_and_starts_new_week(self):
        worker = WeeklyReportWorker(self.db, clock=lambda: self.now)
        worker.run_once()
        self.now += timedelta(days=7)
        worker.run_once()
        with self.db.read() as conn:
            weeks = {r[0] for r in conn.execute('SELECT week_start FROM weekly_reports WHERE home_id=?', ('H01',))}
        self.assertEqual(weeks, {'2026-12-07', '2026-12-14', '2026-12-21'})

    def test_one_failed_home_week_does_not_stop_other_reports(self):
        def calculate(db, **kwargs):
            if kwargs['home_id'] == 'H01' and kwargs['week_start'] == '2026-12-07':
                raise RuntimeError('temporary failure')
            return calculate_and_store_weekly_reports(db, **kwargs)

        with (
            patch('backend.app.workers.weekly_reports.calculate_and_store_weekly_reports', side_effect=calculate),
            self.assertLogs(logger, level='ERROR'),
        ):
            self.assertEqual(WeeklyReportWorker(self.db, clock=lambda: self.now).run_once(), 7)

    def test_invalid_timezone_is_isolated_and_naive_clock_rejected(self):
        with self.db.transaction() as conn:
            conn.execute('UPDATE homes SET timezone=? WHERE home_id=?', ('Invalid/Timezone', 'H01'))
        with self.assertLogs(logger, level='ERROR'):
            self.assertEqual(WeeklyReportWorker(self.db, clock=lambda: self.now).run_once(), 4)
        with self.assertRaises(ValueError):
            WeeklyReportWorker(self.db, clock=lambda: datetime(2026, 12, 15)).run_once()

    def test_thread_retries_failed_cycle_and_start_stop_are_idempotent(self):
        retried = threading.Event()
        worker = WeeklyReportWorker(self.db, interval_s=0.01)

        def cycle():
            if mocked.call_count == 1:
                raise RuntimeError('cycle failed')
            retried.set()

        with patch.object(worker, 'run_once', side_effect=cycle) as mocked:
            with self.assertLogs(logger, level='ERROR'):
                try:
                    worker.start()
                    worker.start()
                    self.assertTrue(retried.wait(2))
                finally:
                    worker.stop()
                    worker.stop()
            self.assertGreaterEqual(mocked.call_count, 2)

    def test_fastapi_lifespan_generates_and_refreshes_report_without_manual_cli(self):
        settings = Settings(weekly_reports_enabled=True, weekly_reports_interval_s=0.02,
                            api_tokens=self.settings.api_tokens)
        app = create_app(settings, self.db, clock=lambda: self.now)
        url = '/api/v1/reports/weekly?home_id=H01&week_start=2026-12-14&room_id=R01'
        headers = {'Authorization': 'Bearer user'}
        with TestClient(app) as client:
            self._seed_event()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                response = client.get(url, headers=headers)
                if response.status_code == 200 and sum(r['event_count'] for r in response.json()['by_source']) == 1:
                    break
                time.sleep(0.01)
            else:
                self.fail('Report not refreshed by backend worker')
            self.assertEqual(client.get('/health').status_code, 200)
        self.assertIsNone(app.state.weekly_report_worker._thread)
        with TestClient(create_app(self.settings, self.db)) as client:
            self.assertIsNone(client.app.state.weekly_report_worker)

    def test_config_validation_and_opt_in(self):
        self.assertFalse(load_settings(env={}).weekly_reports_enabled)
        config = load_settings(env={'WEEKLY_REPORTS_ENABLED': 'true', 'WEEKLY_REPORTS_INTERVAL_S': '30'})
        self.assertTrue(config.weekly_reports_enabled)
        self.assertEqual(config.weekly_reports_interval_s, 30)
        for interval in ('0', '-1', 'nan', 'inf', 'bad'):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                load_settings(env={'WEEKLY_REPORTS_INTERVAL_S': interval})
        with self.assertRaises(ValueError):
            load_settings(env={'WEEKLY_REPORTS_ENABLED': 'maybe'})

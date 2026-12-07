"""Kiểm thử R1: llm/weekly_recommender.py và việc cắm vào weekly_calculator."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database, format_utc
from backend.app.schemas import EventCreateIn, EventPatchIn, PredictionCreateIn
from backend.app.services.events import create_event, create_prediction, patch_event
from backend.app.services.ingest import ingest_telemetry, register_home, register_node
from backend.reports.weekly_calculator import calculate_weekly_reports
from llm.labels import LABEL_NAMES
from llm.weekly_recommender import MAX_LINE_CHARS, MAX_LINES, SOURCE_TIPS, recommend

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = REPO_ROOT / 'contracts' / 'fixtures'
TEL_FX = json.loads((FIXTURES / 'telemetry.json').read_text(encoding='utf-8'))
EVENT_FX = json.loads((FIXTURES / 'event_flow.json').read_text(encoding='utf-8'))
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))


def row(label: str, count: int, duration_s: int, pm: float) -> dict:
    return {'source_label': label, 'event_count': count, 'duration_s': duration_s, 'pm25_integral_ug_min_m3': pm}


def stats(by_source: list[dict], coverage: float | None = 0.95, unknown_s: int = 0) -> dict:
    return {
        'scope': 'room',
        'week_start': '2026-11-23',
        'week_end': '2026-11-30',
        'coverage_ratio': coverage,
        'by_source': by_source,
        'unclassified_duration_s': unknown_s,
    }


class TestRecommend(unittest.TestCase):
    def test_top_source_line_uses_only_given_numbers(self) -> None:
        lines = recommend(stats([row('frying', 3, 1500, 600.0), row('incense', 2, 1200, 200.0)]))
        self.assertEqual(
            lines[0],
            'Nguồn đóng góp PM2.5 nhiều nhất tuần là chiên xào: 3 sự kiện, tổng 25 phút, '
            'chiếm 75% tổng PM2.5 tích lũy trong các sự kiện.',
        )
        self.assertEqual(lines[1], SOURCE_TIPS['frying'])
        self.assertEqual(lines[2], 'Ngoài ra còn ghi nhận thắp hương (2 sự kiện).')
        self.assertEqual(len(lines), 3)

    def test_picks_largest_pm_even_if_input_unsorted(self) -> None:
        lines = recommend(stats([row('boiling', 5, 3000, 10.0), row('incense', 1, 300, 90.0)]))
        self.assertIn('là thắp hương', lines[0])
        self.assertEqual(lines[1], SOURCE_TIPS['incense'])

    def test_no_events_says_so(self) -> None:
        self.assertEqual(
            recommend(stats([])),
            ['Tuần này chưa ghi nhận sự kiện phát thải nào trong khoảng thời gian có dữ liệu.'],
        )
        self.assertEqual(len(recommend(stats([row('frying', 0, 0, 0.0)]))), 1)

    def test_unknown_share_and_mixed_notes(self) -> None:
        lines = recommend(stats([row('unknown', 2, 600, 80.0), row('mixed', 1, 120, 30.0)], unknown_s=600))
        self.assertTrue(lines[0].startswith('Còn 10 phút sự kiện chưa xác định được nguồn'))
        self.assertTrue(lines[1].startswith('Có 2 phút nhiều nguồn xảy ra cùng lúc'))
        self.assertEqual(len(lines), 2)

    def test_small_unknown_share_is_not_mentioned(self) -> None:
        lines = recommend(stats([row('frying', 4, 2000, 500.0), row('unknown', 1, 100, 5.0)], unknown_s=100))
        self.assertFalse(any('chưa xác định' in line for line in lines))

    def test_coverage_notes(self) -> None:
        missing = recommend(stats([row('frying', 1, 60, 10.0)], coverage=None))
        self.assertIn('Chưa có lịch thu mẫu', missing[-1])
        partial = recommend(stats([row('frying', 1, 60, 10.0)], coverage=0.8))
        self.assertIn('khoảng 80% thời gian dự kiến', partial[-1])
        full = recommend(stats([row('frying', 1, 60, 10.0)], coverage=0.95))
        self.assertFalse(any('độ phủ' in line or 'dự kiến' in line for line in full))

    def test_zero_pm_has_no_percent_and_short_events_say_under_one_minute(self) -> None:
        line = recommend(stats([row('cleaning', 1, 20, 0.0)]))[0]
        self.assertNotIn('%', line)
        self.assertIn('dưới 1 phút', line)

    def test_line_limits_and_bad_input(self) -> None:
        many = [row(label, 1, 600, 10.0) for label in SOURCE_TIPS] + [row('mixed', 1, 600, 1.0)]
        lines = recommend(stats(many, coverage=None, unknown_s=0))
        self.assertLessEqual(len(lines), MAX_LINES)
        self.assertTrue(all(len(line) <= MAX_LINE_CHARS for line in lines))
        self.assertEqual(recommend(None), [])  # type: ignore[arg-type]
        self.assertEqual(recommend({}), ['Tuần này chưa ghi nhận sự kiện phát thải nào trong khoảng thời gian có dữ liệu.', 'Chưa có lịch thu mẫu nên chưa tính được độ phủ dữ liệu; các số liệu chỉ phản ánh khoảng thời gian đã đo.'])

    def test_every_number_comes_from_stats(self) -> None:
        payload = stats([row('frying', 3, 1500, 600.0), row('occupied_room', 7, 4200, 50.0)], coverage=0.85)
        allowed = {'3', '25', '92', '7', '85', '1', '2.5'}  # 92% = 600/650; 85% coverage; "PM2.5"
        for line in recommend(payload):
            for number in re.findall(r'\d+(?:[.,]\d+)?', line):
                self.assertIn(number, allowed, line)

    def test_tips_cover_all_main_labels_and_no_health_claims(self) -> None:
        main_labels = set(LABEL_NAMES) - {'unknown', 'mixed'}
        self.assertEqual(set(SOURCE_TIPS), main_labels)
        banned = ('bệnh', 'ung thư', 'chẩn đoán', 'nguy hiểm', 'tử vong', 'hen')
        for tip in SOURCE_TIPS.values():
            self.assertFalse(any(word in tip.lower() for word in banned), tip)


class TestWeeklyCalculatorWiring(unittest.TestCase):
    """Chạy `calculate_weekly_reports(recommender=recommend)` thật trên SQLite trong RAM."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            api_tokens={'tok-svc': TokenInfo('s1', 'service', frozenset({'*'}))},
        )
        self.svc = TokenInfo('s1', 'service', frozenset({'*'}))
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1', timezone='Asia/Ho_Chi_Minh')
        register_node(self.db, 'N01', 'H01', 'R01', is_reference=True)
        # Thứ Hai 23/11/2026 08:00 giờ Việt Nam.
        self.start = datetime(2026, 11, 23, 1, 0, 0, tzinfo=UTC)
        for i in range(180):
            self._reading(i, 80.0 if 30 <= i < 150 else 10.0)
        self._event(self.start + timedelta(seconds=30), self.start + timedelta(seconds=150), 'frying')

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _reading(self, seq: int, pm25: float) -> None:
        ts = format_utc(self.start + timedelta(seconds=seq))
        payload = {
            **TEL_FX['valid'],
            'seq': seq,
            'uptime_ms': (seq + 1) * 1000,
            'timestamp': ts,
            'scd40_sample_at': ts,
            'pm25': pm25,
            'pm10': pm25 + 5,
        }
        result = ingest_telemetry(self.db, self.settings, payload, received_at=ts)
        self.assertEqual(result.status, 'inserted', result)

    def _event(self, start: datetime, end: datetime, label: str) -> None:
        event, _ = create_event(
            self.db,
            self.svc,
            EventCreateIn(home_id='H01', room_id='R01', node_id='N01', start_at=format_utc(start),
                          detected_at=format_utc(start), feature_version='features_v1'),
        )
        patch_event(self.db, self.svc, event.event_id, EventPatchIn(status='closed', end_at=format_utc(end), features=None))
        values = dict(EVENT_FX['prediction_create_request']['features']['values'])
        create_prediction(self.db, self.svc, event.event_id, PredictionCreateIn.model_validate({
            'window_s': None, 'as_of': format_utc(end), 'feature_version': 'features_v1',
            'features': {'as_of': format_utc(end), 'values': values}, 'source_label': label,
            'confidence': 0.9, 'model_version': 'rule-v1', 'method': 'rule',
            'decision_status': 'accepted', 'review_of_prediction_id': None,
        }))

    def test_reports_get_recommendations_and_match_schema(self) -> None:
        from jsonschema import Draft202012Validator

        reports = calculate_weekly_reports(
            self.db, home_id='H01', week_start='2026-11-23', expected_seconds=180,
            generated_at='2026-11-30T01:00:00.000Z', recommender=recommend,
        )
        self.assertEqual([r.room_id for r in reports], ['R01', None])
        validator = Draft202012Validator({**SCHEMA, '$ref': '#/$defs/weeklyReport'})
        for report in reports:
            body = report.model_dump(mode='json')
            self.assertEqual(list(validator.iter_errors(body)), [])
            self.assertEqual(
                body['recommendations'][0],
                'Nguồn đóng góp PM2.5 nhiều nhất tuần là chiên xào: 1 sự kiện, tổng 2 phút, '
                'chiếm 100% tổng PM2.5 tích lũy trong các sự kiện.',
            )
            self.assertEqual(body['recommendations'][1], SOURCE_TIPS['frying'])

    def test_low_coverage_keeps_recommendations_empty(self) -> None:
        reports = calculate_weekly_reports(
            self.db, home_id='H01', week_start='2026-11-23', room_id='R01', expected_seconds=604800,
            generated_at='2026-11-30T01:00:00.000Z', recommender=recommend,
        )
        self.assertEqual(reports[0].recommendations, [])


if __name__ == '__main__':
    unittest.main()

"""Weekly report storage and query service (F7) aligned with Contract 2.4."""
from __future__ import annotations

import json
from datetime import date

from backend.app.core.auth import require_home_access
from backend.app.core.config import TokenInfo
from backend.app.core.db import Database, normalize_utc
from backend.app.core.errors import AppError
from backend.app.schemas import WeeklyReportOut
from backend.app.schemas.common import DATE_RE

HOME_WIDE_SCOPE = '__ALL__'


def _validate_monday_date(week_start: str) -> str:
    if not DATE_RE.match(week_start):
        raise AppError('VALIDATION_ERROR', 'week_start phải đúng định dạng YYYY-MM-DD')
    try:
        parsed = date.fromisoformat(week_start)
    except ValueError as exc:
        raise AppError('VALIDATION_ERROR', 'week_start không phải ngày lịch hợp lệ') from exc
    if parsed.weekday() != 0:
        raise AppError('VALIDATION_ERROR', 'week_start phải là ngày Thứ Hai theo lịch địa phương')
    return week_start


def upsert_weekly_report(db: Database, report: WeeklyReportOut) -> None:
    _validate_monday_date(report.week_start)
    room_scope = report.room_id if report.room_id is not None else HOME_WIDE_SCOPE
    norm_gen = normalize_utc(report.generated_at)
    by_source_json = json.dumps(
        [item.model_dump(mode='json') for item in report.by_source], ensure_ascii=False, separators=(',', ':')
    )
    recs_json = json.dumps(report.recommendations, ensure_ascii=False, separators=(',', ':'))

    with db.transaction() as conn:
        conn.execute(
            'INSERT INTO weekly_reports('
            'home_id, room_scope, week_start, room_id, week_end, generated_at, '
            'coverage_ratio, by_source_json, unclassified_duration_s, recommendations_json) '
            'VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?) '
            'ON CONFLICT(home_id, room_scope, week_start) DO UPDATE SET '
            'week_end = excluded.week_end, generated_at = excluded.generated_at, '
            'coverage_ratio = excluded.coverage_ratio, by_source_json = excluded.by_source_json, '
            'unclassified_duration_s = excluded.unclassified_duration_s, '
            'recommendations_json = excluded.recommendations_json',
            (
                report.home_id, room_scope, report.week_start, report.room_id, report.week_end,
                norm_gen, report.coverage_ratio, by_source_json,
                report.unclassified_duration_s, recs_json,
            ),
        )


def get_weekly_report(
    db: Database,
    token: TokenInfo,
    *,
    home_id: str,
    week_start: str,
    room_id: str | None = None,
) -> WeeklyReportOut:
    require_home_access(token, home_id)
    valid_start = _validate_monday_date(week_start)
    room_scope = room_id if room_id is not None else HOME_WIDE_SCOPE

    with db.read() as conn:
        row = conn.execute(
            'SELECT * FROM weekly_reports WHERE home_id = ? AND room_scope = ? AND week_start = ?',
            (home_id, room_scope, valid_start),
        ).fetchone()

    if row is None:
        raise AppError('NO_REPORT', f'Chưa có báo cáo tuần bắt đầu từ {valid_start}')

    return WeeklyReportOut.model_validate({
        'home_id': row['home_id'],
        'room_id': row['room_id'],
        'week_start': row['week_start'],
        'week_end': row['week_end'],
        'generated_at': row['generated_at'],
        'coverage_ratio': row['coverage_ratio'],
        'by_source': json.loads(row['by_source_json']),
        'unclassified_duration_s': row['unclassified_duration_s'],
        'recommendations': json.loads(row['recommendations_json']),
    })

"""Weekly exposure statistics calculator & CLI (F7) aligned with Contract 2.4.

Usage:
    python -m backend.reports.weekly_calculator --home H01 --week-start 2026-11-23
    python -m backend.reports.weekly_calculator --home H01 --week-start 2026-11-23 --expected-seconds 604800 --dry-run
"""
from __future__ import annotations

import argparse
import importlib
import json
import math
import sqlite3
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from backend.app.core.config import load_settings
from backend.app.core.db import (
    Database,
    format_utc,
    normalize_utc,
    now_utc_iso,
    parse_utc,
)
from backend.app.core.errors import AppError
from backend.app.core.logging_utils import get_logger
from backend.app.schemas import WeeklyReportOut, WeeklySourceStat
from backend.app.services.reports import _validate_monday_date, upsert_weekly_report

logger = get_logger('weekly_calculator')

DEFAULT_TIMEZONE = 'Asia/Ho_Chi_Minh'
ML_METHODS = ('rule', 'rf', 'xgb')
MIN_COVERAGE_FOR_RECOMMENDATIONS = 0.7
DEFAULT_LLM_TIMEOUT_S = 10.0

WeeklyRecommenderFn = Callable[[dict[str, Any]], list[str]]


def resolve_weekly_recommender() -> WeeklyRecommenderFn | None:
    """Resolve Phúc's R1 weekly recommender (`llm.weekly_recommender.recommend`) safely."""
    try:
        module = importlib.import_module('llm.weekly_recommender')
    except ModuleNotFoundError:
        logger.warning('Chưa có module llm.weekly_recommender; recommendations tạm trả []')
        return None
    fn = getattr(module, 'recommend', None)
    if not callable(fn):
        logger.warning('Module llm.weekly_recommender thiếu hàm recommend(stats) hợp lệ; trả []')
        return None
    return fn


@dataclass(frozen=True)
class _EventSpan:
    event_id: str
    source_label: str
    start_dt: datetime
    end_dt: datetime


@dataclass
class _RoomStats:
    room_id: str
    valid_pm25_seconds: int
    expected_seconds: int | None
    event_counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    duration_s: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    pm25_sum: dict[str, float] = field(default_factory=lambda: defaultdict(float))


def _week_bounds_utc(week_start: str, tz_name: str) -> tuple[str, datetime, datetime, str, str]:
    """Compute local week_end (Monday + 7d) and half-open UTC bounds [start_utc, end_utc)."""
    valid_start = _validate_monday_date(week_start)
    start_date = date.fromisoformat(valid_start)
    end_date = start_date + timedelta(days=7)
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise AppError('VALIDATION_ERROR', f'Múi giờ không hợp lệ: {tz_name}') from exc

    start_utc_dt = datetime(start_date.year, start_date.month, start_date.day, tzinfo=tz).astimezone(timezone.utc)
    end_utc_dt = datetime(end_date.year, end_date.month, end_date.day, tzinfo=tz).astimezone(timezone.utc)
    return end_date.isoformat(), start_utc_dt, end_utc_dt, format_utc(start_utc_dt), format_utc(end_utc_dt)


def _resolve_expected_seconds(
    expected_seconds: int | Mapping[str, int | None] | None,
    room_id: str,
) -> int | None:
    if expected_seconds is None:
        return None
    raw = expected_seconds.get(room_id) if isinstance(expected_seconds, Mapping) else expected_seconds
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise AppError('VALIDATION_ERROR', f'expected_seconds cho phòng {room_id} phải là số nguyên dương')
    return raw


def _compute_coverage(valid_seconds: int, expected_seconds: int | None) -> float | None:
    if expected_seconds is None or expected_seconds <= 0:
        return None
    return round(min(1.0, valid_seconds / expected_seconds), 6)


def _select_reference_nodes(conn: sqlite3.Connection, home_id: str) -> dict[str, str]:
    """Pick exactly one deterministic reference node per room (prefers is_reference=1, then node_id ASC)."""
    rows = conn.execute(
        'SELECT room_id, node_id FROM nodes '
        'WHERE home_id = ? '
        'ORDER BY room_id ASC, is_reference DESC, node_id ASC',
        (home_id,),
    ).fetchall()
    ref_nodes: dict[str, str] = {}
    for row in rows:
        ref_nodes.setdefault(row['room_id'], row['node_id'])
    return ref_nodes


def _load_room_pm25_1hz(
    conn: sqlite3.Connection,
    *,
    home_id: str,
    room_id: str,
    node_id: str,
    start_iso: str,
    end_iso: str,
) -> dict[int, tuple[datetime, float]]:
    """Normalize valid synced PM2.5 readings to 1 sample per integer second slot (latest wins)."""
    rows = conn.execute(
        'SELECT timestamp, pm25 FROM sensor_readings '
        'WHERE node_id = ? AND home_id = ? AND room_id = ? '
        'AND time_synced = 1 AND pm25 IS NOT NULL '
        'AND timestamp >= ? AND timestamp < ? '
        'ORDER BY timestamp ASC, boot_id ASC, seq ASC',
        (node_id, home_id, room_id, start_iso, end_iso),
    ).fetchall()
    by_second: dict[int, tuple[datetime, float]] = {}
    for row in rows:
        ts_dt = parse_utc(row['timestamp'])
        slot = math.floor(ts_dt.timestamp())
        by_second[slot] = (ts_dt, float(row['pm25']))
    return by_second


def _load_latest_ml_labels(conn: sqlite3.Connection, event_ids: list[str]) -> dict[str, str]:
    """Resolve the final ML/rule prediction label per event (strictly ignoring method='llm')."""
    if not event_ids:
        return {}
    ev_ph = ','.join('?' for _ in event_ids)
    m_ph = ','.join('?' for _ in ML_METHODS)
    rows = conn.execute(
        f'SELECT event_id, source_label FROM predictions '
        f'WHERE event_id IN ({ev_ph}) AND method IN ({m_ph}) '
        'ORDER BY as_of DESC, seq_order DESC',
        [*event_ids, *ML_METHODS],
    ).fetchall()
    labels: dict[str, str] = {}
    for row in rows:
        labels.setdefault(row['event_id'], row['source_label'])
    return labels


def _load_room_events(
    conn: sqlite3.Connection,
    *,
    home_id: str,
    room_id: str,
    node_id: str,
    start_dt: datetime,
    end_dt: datetime,
    start_iso: str,
    end_iso: str,
    ongoing_cutoff_dt: datetime,
) -> list[_EventSpan]:
    """Load events of the room's reference node intersecting [start_dt, end_dt), clipped to the week."""
    rows = conn.execute(
        'SELECT event_id, start_at, end_at FROM detected_events '
        'WHERE home_id = ? AND room_id = ? AND node_id = ? '
        'AND start_at < ? AND (end_at IS NULL OR end_at > ?) '
        'ORDER BY start_at ASC, event_id ASC',
        (home_id, room_id, node_id, end_iso, start_iso),
    ).fetchall()
    ml_labels = _load_latest_ml_labels(conn, [row['event_id'] for row in rows])

    spans: list[_EventSpan] = []
    for row in rows:
        ev_start = max(parse_utc(row['start_at']), start_dt)
        raw_end = parse_utc(row['end_at']) if row['end_at'] is not None else ongoing_cutoff_dt
        ev_end = min(raw_end, end_dt)
        if ev_end <= ev_start:
            continue
        label = ml_labels.get(row['event_id'], 'unknown')
        spans.append(_EventSpan(event_id=row['event_id'], source_label=label, start_dt=ev_start, end_dt=ev_end))
    return spans


def _accumulate_room_stats(
    *,
    room_id: str,
    pm25_by_second: Mapping[int, tuple[datetime, float]],
    events: list[_EventSpan],
    expected_seconds: int | None,
) -> _RoomStats:
    """Compute per-source counts, durations, and PM2.5 sums; route multi-source overlaps to 'mixed'."""
    stats = _RoomStats(
        room_id=room_id,
        valid_pm25_seconds=len(pm25_by_second),
        expected_seconds=expected_seconds,
    )
    for ev in events:
        stats.event_counts[ev.source_label] += 1

    if not events or not pm25_by_second:
        return stats

    ordered_samples = sorted(pm25_by_second.values(), key=lambda item: item[0])
    timestamps = [ts_dt for ts_dt, _ in ordered_samples]
    active_by_index: dict[int, set[str]] = defaultdict(set)
    for ev in events:
        lo = bisect_left(timestamps, ev.start_dt)
        hi = bisect_left(timestamps, ev.end_dt)
        for idx in range(lo, hi):
            active_by_index[idx].add(ev.source_label)

    for idx, active_labels in active_by_index.items():
        chosen = next(iter(active_labels)) if len(active_labels) == 1 else 'mixed'
        stats.duration_s[chosen] += 1
        stats.pm25_sum[chosen] += ordered_samples[idx][1]

    return stats


def _build_by_source(
    event_counts: Mapping[str, int],
    duration_s: Mapping[str, int],
    pm25_sum: Mapping[str, float],
) -> list[WeeklySourceStat]:
    labels = set(event_counts) | set(duration_s) | set(pm25_sum)
    items = [
        WeeklySourceStat(
            source_label=label,  # type: ignore[arg-type]
            event_count=int(event_counts.get(label, 0)),
            duration_s=int(duration_s.get(label, 0)),
            pm25_integral_ug_min_m3=round(pm25_sum.get(label, 0.0) / 60.0, 4),
        )
        for label in labels
    ]
    items.sort(key=lambda s: (-s.pm25_integral_ug_min_m3, -s.duration_s, -s.event_count, s.source_label))
    return items


def _build_anonymized_stats_payload(
    *,
    scope: str,
    week_start: str,
    week_end: str,
    coverage_ratio: float | None,
    by_source: list[WeeklySourceStat],
    unclassified_duration_s: float,
) -> dict[str, Any]:
    """Strip home_id and room_id before invoking an external LLM recommender."""
    return {
        'scope': scope,
        'week_start': week_start,
        'week_end': week_end,
        'coverage_ratio': coverage_ratio,
        'by_source': [item.model_dump(mode='json') for item in by_source],
        'unclassified_duration_s': unclassified_duration_s,
    }


def _invoke_recommender(
    recommender: WeeklyRecommenderFn | None,
    stats_payload: dict[str, Any],
    *,
    coverage_ratio: float | None,
    min_coverage_for_llm: float,
    llm_timeout_s: float,
) -> list[str]:
    if recommender is None:
        return []
    if coverage_ratio is not None and coverage_ratio < min_coverage_for_llm:
        return []

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        raw = pool.submit(recommender, stats_payload).result(timeout=llm_timeout_s)
    except FuturesTimeoutError:
        logger.warning('Weekly recommender timeout after %.1fs week=%s', llm_timeout_s, stats_payload['week_start'])
        return []
    except Exception as exc:  # noqa: BLE001 — external LLM callback must degrade cleanly to []
        logger.error('Weekly recommender failed week=%s err=%s', stats_payload['week_start'], exc)
        return []
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    if not isinstance(raw, list) or not all(isinstance(line, str) for line in raw):
        logger.warning('Weekly recommender returned invalid type; falling back to []')
        return []
    return [line.strip() for line in raw if line.strip()]


def _assemble_report(
    *,
    home_id: str,
    room_id: str | None,
    week_start: str,
    week_end: str,
    generated_at: str,
    coverage_ratio: float | None,
    event_counts: Mapping[str, int],
    duration_s: Mapping[str, int],
    pm25_sum: Mapping[str, float],
    recommender: WeeklyRecommenderFn | None,
    min_coverage_for_llm: float,
    llm_timeout_s: float,
) -> WeeklyReportOut:
    by_source = _build_by_source(event_counts, duration_s, pm25_sum)
    unclassified_s = int(duration_s.get('unknown', 0))
    anon = _build_anonymized_stats_payload(
        scope='home' if room_id is None else 'room',
        week_start=week_start,
        week_end=week_end,
        coverage_ratio=coverage_ratio,
        by_source=by_source,
        unclassified_duration_s=unclassified_s,
    )
    recs = _invoke_recommender(
        recommender,
        anon,
        coverage_ratio=coverage_ratio,
        min_coverage_for_llm=min_coverage_for_llm,
        llm_timeout_s=llm_timeout_s,
    )
    return WeeklyReportOut(
        home_id=home_id,
        room_id=room_id,
        week_start=week_start,
        week_end=week_end,
        generated_at=generated_at,
        coverage_ratio=coverage_ratio,
        by_source=by_source,
        unclassified_duration_s=unclassified_s,
        recommendations=recs,
    )


def calculate_weekly_reports(
    db: Database,
    *,
    home_id: str,
    week_start: str,
    room_id: str | None = None,
    expected_seconds: int | Mapping[str, int | None] | None = None,
    generated_at: str | None = None,
    recommender: WeeklyRecommenderFn | None = None,
    llm_timeout_s: float = DEFAULT_LLM_TIMEOUT_S,
    min_coverage_for_llm: float = MIN_COVERAGE_FOR_RECOMMENDATIONS,
) -> list[WeeklyReportOut]:
    """Calculate weekly report(s) for a home (all rooms + home-wide, or one specific room).

    When ``room_id`` is omitted, computes one report per room in ``home_id`` followed by
    one aggregated home-wide report (``room_id=None``). Home-wide ``coverage_ratio`` is
    computed when every room in the home has a positive ``expected_seconds`` schedule;
    otherwise it is ``None``.
    """
    gen_iso = normalize_utc(generated_at) if generated_at is not None else now_utc_iso()
    gen_dt = parse_utc(gen_iso)

    with db.read() as conn:
        home_row = conn.execute('SELECT timezone FROM homes WHERE home_id = ?', (home_id,)).fetchone()
        if home_row is None:
            raise AppError('NOT_FOUND', f'Không tìm thấy hộ gia đình {home_id}')
        tz_name = home_row['timezone'] or DEFAULT_TIMEZONE
        week_end, start_dt, end_dt, start_iso, end_iso = _week_bounds_utc(week_start, tz_name)

        ref_nodes = _select_reference_nodes(conn, home_id)
        if room_id is not None:
            if room_id not in ref_nodes:
                raise AppError('NOT_FOUND', f'Không tìm thấy phòng {room_id} thuộc hộ {home_id}')
            target_rooms = [room_id]
        else:
            target_rooms = sorted(ref_nodes)

        ongoing_cutoff_dt = min(end_dt, gen_dt)
        room_stats_list: list[_RoomStats] = []
        for r_id in target_rooms:
            exp_s = _resolve_expected_seconds(expected_seconds, r_id)
            ref_node_id = ref_nodes[r_id]
            pm25_1hz = _load_room_pm25_1hz(
                conn,
                home_id=home_id,
                room_id=r_id,
                node_id=ref_node_id,
                start_iso=start_iso,
                end_iso=end_iso,
            )
            events = _load_room_events(
                conn,
                home_id=home_id,
                room_id=r_id,
                node_id=ref_node_id,
                start_dt=start_dt,
                end_dt=end_dt,
                start_iso=start_iso,
                end_iso=end_iso,
                ongoing_cutoff_dt=ongoing_cutoff_dt,
            )
            room_stats_list.append(
                _accumulate_room_stats(
                    room_id=r_id,
                    pm25_by_second=pm25_1hz,
                    events=events,
                    expected_seconds=exp_s,
                )
            )

    reports: list[WeeklyReportOut] = []
    for r_stat in room_stats_list:
        reports.append(
            _assemble_report(
                home_id=home_id,
                room_id=r_stat.room_id,
                week_start=week_start,
                week_end=week_end,
                generated_at=gen_iso,
                coverage_ratio=_compute_coverage(r_stat.valid_pm25_seconds, r_stat.expected_seconds),
                event_counts=r_stat.event_counts,
                duration_s=r_stat.duration_s,
                pm25_sum=r_stat.pm25_sum,
                recommender=recommender,
                min_coverage_for_llm=min_coverage_for_llm,
                llm_timeout_s=llm_timeout_s,
            )
        )

    if room_id is None:
        home_counts: dict[str, int] = defaultdict(int)
        home_dur: dict[str, int] = defaultdict(int)
        home_pm25: dict[str, float] = defaultdict(float)
        for r_stat in room_stats_list:
            for k, v in r_stat.event_counts.items():
                home_counts[k] += v
            for k, v in r_stat.duration_s.items():
                home_dur[k] += v
            for k, v in r_stat.pm25_sum.items():
                home_pm25[k] += v

        if room_stats_list and all(r.expected_seconds is not None for r in room_stats_list):
            total_valid = sum(r.valid_pm25_seconds for r in room_stats_list)
            total_expected = sum(r.expected_seconds for r in room_stats_list if r.expected_seconds is not None)
            home_cov = _compute_coverage(total_valid, total_expected)
        else:
            home_cov = None

        reports.append(
            _assemble_report(
                home_id=home_id,
                room_id=None,
                week_start=week_start,
                week_end=week_end,
                generated_at=gen_iso,
                coverage_ratio=home_cov,
                event_counts=home_counts,
                duration_s=home_dur,
                pm25_sum=home_pm25,
                recommender=recommender,
                min_coverage_for_llm=min_coverage_for_llm,
                llm_timeout_s=llm_timeout_s,
            )
        )

    return reports


def calculate_and_store_weekly_reports(
    db: Database,
    *,
    home_id: str,
    week_start: str,
    room_id: str | None = None,
    expected_seconds: int | Mapping[str, int | None] | None = None,
    generated_at: str | None = None,
    recommender: WeeklyRecommenderFn | None = None,
    llm_timeout_s: float = DEFAULT_LLM_TIMEOUT_S,
    min_coverage_for_llm: float = MIN_COVERAGE_FOR_RECOMMENDATIONS,
) -> list[WeeklyReportOut]:
    """Calculate weekly report(s) and persist them into weekly_reports via upsert."""
    reports = calculate_weekly_reports(
        db,
        home_id=home_id,
        week_start=week_start,
        room_id=room_id,
        expected_seconds=expected_seconds,
        generated_at=generated_at,
        recommender=recommender,
        llm_timeout_s=llm_timeout_s,
        min_coverage_for_llm=min_coverage_for_llm,
    )
    for report in reports:
        upsert_weekly_report(db, report)
    return reports


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Tính và lưu báo cáo phơi nhiễm tuần (Contract 2.4).')
    parser.add_argument('--home', required=True, help='Mã hộ gia đình (vd: H01)')
    parser.add_argument('--week-start', required=True, help='Ngày Thứ Hai đầu tuần địa phương (YYYY-MM-DD)')
    parser.add_argument('--room', default=None, help='Mã phòng cụ thể (bỏ trống để tính mọi phòng + cả hộ)')
    parser.add_argument(
        '--expected-seconds',
        type=int,
        default=None,
        help='Số giây dự kiến thu mẫu mỗi phòng theo lịch (vd: 604800 cho đủ 7 ngày)',
    )
    parser.add_argument('--db', default=None, help='Đường dẫn SQLite DB (mặc định lấy DB_PATH từ .env)')
    parser.add_argument('--no-recommendations', action='store_true', help='Tắt hàm diễn đạt khuyến nghị R1 (trả [])')
    parser.add_argument('--dry-run', action='store_true', help='Chỉ tính và in JSON, không ghi vào CSDL')
    args = parser.parse_args(argv)

    settings = load_settings()
    recommender = None if args.no_recommendations else resolve_weekly_recommender()
    db = Database(args.db or settings.db_path)
    try:
        db.init_schema()
        fn = calculate_weekly_reports if args.dry_run else calculate_and_store_weekly_reports
        reports = fn(
            db,
            home_id=args.home,
            week_start=args.week_start,
            room_id=args.room,
            expected_seconds=args.expected_seconds,
            recommender=recommender,
            llm_timeout_s=settings.llm_timeout_s,
        )
    except AppError as exc:
        parser.exit(1, f'[{exc.code}] {exc.message}\n')
    finally:
        db.close()

    print(json.dumps([r.model_dump(mode='json') for r in reports], ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

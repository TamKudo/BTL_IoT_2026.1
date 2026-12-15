"""Periodically upsert current/previous local-week reports inside the API process."""
from __future__ import annotations

import math
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from backend.app.core.db import Database, format_utc
from backend.app.core.logging_utils import get_logger
from backend.reports.weekly_calculator import (
    calculate_and_store_weekly_reports,
    resolve_weekly_recommender,
)

logger = get_logger('weekly_reports')


class WeeklyReportWorker:
    """One serial worker, sharing the backend's locked SQLite connection.

    Reuses the existing calculator and R1 templates (no provider/network calls).
    No collection schedule is assumed: coverage stays null until one is supplied
    explicitly via the calculator CLI. Older historical weeks remain available
    through that CLI; this worker refreshes current and previous weeks only.
    """

    def __init__(self, db: Database, *, interval_s: float = 60,
                 clock: Callable[[], datetime] | None = None) -> None:
        if not math.isfinite(interval_s) or interval_s <= 0:
            raise ValueError('Weekly report interval must be finite and positive')
        self._db = db
        self._interval_s = interval_s
        self._clock = clock or (lambda: datetime.now(UTC))
        self._recommender = resolve_weekly_recommender()
        self._stop = threading.Event()
        self._lifecycle_lock = threading.Lock()
        self._run_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name='weekly-reports', daemon=True)
            self._thread.start()
        logger.info('Automatic weekly reports started interval_s=%s', self._interval_s)

    def stop(self) -> None:
        with self._lifecycle_lock:
            self._stop.set()
            if self._thread is not None:
                self._thread.join()
                self._thread = None
        logger.info('Automatic weekly reports stopped')

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                logger.exception('Automatic weekly report cycle failed; retrying next cycle')
            if self._stop.wait(self._interval_s):
                return

    def run_once(self) -> int:
        """Refresh both weeks for each home; isolate failures to one home/week."""
        with self._run_lock:
            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError('Report clock must be timezone-aware')
            generated_at = format_utc(now)
            with self._db.read() as conn:
                homes = conn.execute('SELECT home_id, timezone FROM homes ORDER BY home_id').fetchall()
            count = 0
            for home in homes:
                try:
                    today = now.astimezone(ZoneInfo(home['timezone'])).date()
                    monday = today - timedelta(days=today.weekday())
                except Exception:
                    logger.exception('Cannot determine weekly report dates home=%s', home['home_id'])
                    continue
                for week in (monday - timedelta(days=7), monday):
                    if self._stop.is_set():
                        return count
                    try:
                        reports = calculate_and_store_weekly_reports(
                            self._db, home_id=home['home_id'], week_start=week.isoformat(),
                            generated_at=generated_at, recommender=self._recommender,
                        )
                        count += len(reports)
                    except Exception:
                        logger.exception('Weekly report failed home=%s week=%s', home['home_id'], week)
            logger.info('Automatic weekly reports refreshed count=%s', count)
            return count

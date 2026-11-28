"""Idempotent CLI script to seed contracts/fixtures/ into SQLite for local dev/demo.

Usage:
    python -m backend.scripts.seed_fixtures --db indoor_v1.db
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from backend.app.core.config import Settings, TokenInfo, load_settings
from backend.app.core.db import Database
from backend.app.schemas import (
    EventCreateIn,
    EventPatchIn,
    LabelCreateIn,
    LabelPatchIn,
    PredictionCreateIn,
    WeeklyReportOut,
)
from backend.app.services.events import create_event, create_prediction, patch_event
from backend.app.services.ingest import (
    ingest_status,
    ingest_telemetry,
    register_home,
    register_node,
)
from backend.app.services.labels import create_label, patch_label
from backend.app.services.reports import upsert_weekly_report

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / 'contracts' / 'fixtures'


def _load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding='utf-8'))


def seed_fixtures(db: Database, settings: Settings) -> dict[str, str]:
    """Populate homes, nodes, telemetry, labels, events, predictions, and weekly reports."""
    fx_tel = _load_fixture('telemetry.json')
    fx_rest = _load_fixture('rest_api.json')
    fx_ev = _load_fixture('event_flow.json')

    svc_token = TokenInfo('seed_cli', 'service', frozenset({'*'}))

    register_home(db, 'H01', 'Home 1 (Fixture)')
    register_home(db, 'H02', 'Home 2 (Isolation Test)')
    register_node(db, 'N01', 'H01', 'R01', is_reference=True)
    register_node(db, 'N03', 'H01', 'R02', is_reference=False)  # No readings -> test 404 NO_READING
    register_node(db, 'N02', 'H02', 'R01', is_reference=True)   # Other home -> test 403 FORBIDDEN

    # 1. Telemetry & status fixtures (valid, sensor_unavailable, unsynced, reboot)
    ingest_status(db, settings, fx_tel['status_online'], retained=False, received_at='2026-11-26T00:59:59.000Z')
    ingest_telemetry(db, settings, fx_tel['valid'], received_at='2026-11-26T01:00:00.120Z')
    ingest_telemetry(db, settings, fx_tel['sensor_unavailable'], received_at='2026-11-26T01:00:01.120Z')
    ingest_telemetry(db, settings, fx_tel['unsynced'], received_at='2026-11-26T01:00:05.000Z')
    ingest_telemetry(db, settings, fx_tel['reboot'], received_at='2026-11-26T01:00:10.120Z')

    # 2. Labels (1 completed from rest_api.json + 1 active for PATCH testing)
    lbl_done, _ = create_label(
        db, svc_token, LabelCreateIn.model_validate(fx_rest['label_create_request']),
        idempotency_key='seed-label-completed-1',
    )
    with db.read() as conn:
        cur_lbl = conn.execute(
            'SELECT state FROM label_sessions WHERE label_id = ?', (lbl_done.label_id,)
        ).fetchone()
    if cur_lbl is not None and cur_lbl['state'] == 'active':
        lbl_done = patch_label(
            db, svc_token, lbl_done.label_id, LabelPatchIn.model_validate(fx_rest['label_patch_request'])
        )

    lbl_active, _ = create_label(
        db,
        svc_token,
        LabelCreateIn.model_validate({
            'home_id': 'H01',
            'room_id': 'R01',
            'source_label': 'incense',
            'start_at': '2026-11-26T01:05:00Z',
            'context': {'door_open': True, 'fan_on': False},
            'details': 'Phiên mẫu đang mở để test PATCH',
        }),
        idempotency_key='seed-label-active-1',
    )

    # 3. Full event_flow.json (event + ML 60s prediction + LLM review prediction + close + final ML prediction)
    ev_out, _ = create_event(
        db, svc_token, EventCreateIn.model_validate(fx_ev['event_create_request']),
        idempotency_key='seed-event-1',
    )
    eid = ev_out.event_id

    p1, _ = create_prediction(
        db, svc_token, eid, PredictionCreateIn.model_validate(fx_ev['prediction_create_request']),
        idempotency_key='seed-pred-1',
    )
    p2_data = {**fx_ev['llm_prediction_request'], 'review_of_prediction_id': p1.prediction_id}
    p2, _ = create_prediction(
        db, svc_token, eid, PredictionCreateIn.model_validate(p2_data),
        idempotency_key='seed-pred-2',
    )
    patch_event(db, svc_token, eid, EventPatchIn.model_validate(fx_ev['event_patch_request']))
    p3, _ = create_prediction(
        db, svc_token, eid, PredictionCreateIn.model_validate(fx_ev['final_prediction_request']),
        idempotency_key='seed-pred-3',
    )

    # 4. Weekly reports (room-level R01 + home-level room_id=null)
    upsert_weekly_report(db, WeeklyReportOut.model_validate(fx_rest['weekly_report']))
    upsert_weekly_report(
        db, WeeklyReportOut.model_validate({**fx_rest['weekly_report'], 'room_id': None, 'coverage_ratio': None})
    )

    return {
        'label_completed_id': lbl_done.label_id,
        'label_active_id': lbl_active.label_id,
        'event_id': eid,
        'prediction_ml_id': p1.prediction_id,
        'prediction_llm_id': p2.prediction_id,
        'prediction_final_id': p3.prediction_id,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description='Seed Contract v1 fixtures into SQLite DB.')
    parser.add_argument('--db', default=None, help='Path to SQLite file (defaults to DB_PATH in .env)')
    args = parser.parse_args()
    settings = load_settings()
    db_path = args.db or settings.db_path
    db = Database(db_path)
    try:
        db.init_schema()
        ids = seed_fixtures(db, settings)
        print(f'Seeded fixtures into {db_path}:')
        for key, val in ids.items():
            print(f'  {key}: {val}')
    finally:
        db.close()


if __name__ == '__main__':
    main()

"""Anonymized dataset exporter (readings.jsonl, labels.json, manifest.json) for ML (M1/M3A/M4).

Usage:
    python -m backend.scripts.export_dataset --db indoor_v1.db --out exports/pilot_v0_1 --version pilot-v0.1
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from backend.app.core.config import load_settings
from backend.app.core.db import Database, now_utc_iso
from backend.app.core.pagination import validate_time_range
from backend.app.schemas import LabelOut, ReadingOut
from backend.app.services.ingest import TELEMETRY_SCALAR_COLS


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _row_to_reading(row: Any) -> ReadingOut:
    data: dict[str, Any] = {col: row[col] for col in TELEMETRY_SCALAR_COLS}
    data['timestamp'] = row['timestamp']
    data['scd40_sample_at'] = row['scd40_sample_at']
    data['time_synced'] = bool(row['time_synced'])
    data['sensor_flags'] = json.loads(row['sensor_flags_json'])
    data['received_at'] = row['received_at']
    return ReadingOut.model_validate(data)


def _row_to_label(row: Any, *, strip_details: bool) -> LabelOut:
    return LabelOut.model_validate({
        'label_id': row['label_id'],
        'home_id': row['home_id'],
        'room_id': row['room_id'],
        'source_label': row['source_label'],
        'start_at': row['start_at'],
        'end_at': row['end_at'],
        'state': row['state'],
        'context': json.loads(row['context_json']),
        'details': None if strip_details else row['details'],
        'label_quality': row['label_quality'],
        'revision': row['revision'],
    })


def _home_clause(homes: list[str] | None, *, exclude_demo: bool) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if homes is not None:
        ph = ','.join('?' for _ in homes)
        clauses.append(f'home_id IN ({ph})')
        params.extend(homes)
    if exclude_demo:
        clauses.append("home_id != 'demo'")
    return clauses, params


def export_dataset(
    db: Database,
    out_dir: Path | str,
    *,
    dataset_version: str,
    homes: list[str] | None = None,
    from_ts: str | None = None,
    to_ts: str | None = None,
    exclude_demo: bool = True,
    confirmed_only: bool = False,
    strip_details: bool = False,
) -> dict[str, Any]:
    """Export anonymized synced readings, completed labels, and quality manifest for ML."""
    version = dataset_version.strip()
    if not version or len(version) > 64:
        raise ValueError('dataset_version phải có độ dài từ 1 đến 64 ký tự')

    norm_from, norm_to = validate_time_range(from_ts, to_ts)
    resolved_homes = sorted({h.strip() for h in homes if h.strip()}) if homes is not None else None
    if homes is not None and not resolved_homes:
        raise ValueError('Danh sách --homes không được rỗng')

    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    readings_path = target_dir / 'readings.jsonl'
    labels_path = target_dir / 'labels.json'
    manifest_path = target_dir / 'manifest.json'

    h_clauses, h_params = _home_clause(resolved_homes, exclude_demo=exclude_demo)

    with db.read() as conn:
        # 1. Nodes metadata (anonymized, never includes homes.name).
        n_where = f"WHERE {' AND '.join(f'n.{c}' for c in h_clauses)}" if h_clauses else ''
        node_rows = conn.execute(
            f'SELECT n.home_id, n.room_id, n.node_id, n.is_reference, '
            f'COALESCE(s.missing_packets, 0) AS missing_packets '
            f'FROM nodes n LEFT JOIN node_status s ON s.node_id = n.node_id '
            f'{n_where} ORDER BY n.home_id ASC, n.room_id ASC, n.node_id ASC',
            h_params,
        ).fetchall()

        # 2. Export synced readings sorted ascending for chronological ML replay.
        r_clauses = ['time_synced = 1', 'timestamp IS NOT NULL', *h_clauses]
        r_params: list[Any] = list(h_params)
        if norm_from is not None:
            r_clauses.append('timestamp >= ?')
            r_params.append(norm_from)
        if norm_to is not None:
            r_clauses.append('timestamp < ?')
            r_params.append(norm_to)
        r_sql = (
            f"SELECT * FROM sensor_readings WHERE {' AND '.join(r_clauses)} "
            'ORDER BY home_id ASC, room_id ASC, node_id ASC, timestamp ASC, boot_id ASC, seq ASC'
        )

        sensor_ok = Counter({'pms5003': 0, 'sgp41': 0, 'scd40': 0})
        exported_by_node: Counter[str] = Counter()
        exported_readings = 0
        min_ts: str | None = None
        max_ts: str | None = None

        with readings_path.open('w', encoding='utf-8', newline='\n') as fh:
            for row in conn.execute(r_sql, r_params):
                reading = _row_to_reading(row)
                fh.write(json.dumps(reading.model_dump(mode='json'), ensure_ascii=False, separators=(',', ':')) + '\n')
                exported_readings += 1
                exported_by_node[reading.node_id] += 1
                ts = reading.timestamp
                if ts is not None:
                    min_ts = ts if min_ts is None or ts < min_ts else min_ts
                    max_ts = ts if max_ts is None or ts > max_ts else max_ts
                flags = reading.sensor_flags
                for sensor in ('pms5003', 'sgp41', 'scd40'):
                    if getattr(flags, sensor) == 'ok':
                        sensor_ok[sensor] += 1

        # 3. Count excluded unsynced readings (filtered by received_at when time bounds given).
        u_clauses = ['time_synced = 0', *h_clauses]
        u_params: list[Any] = list(h_params)
        if norm_from is not None:
            u_clauses.append('received_at >= ?')
            u_params.append(norm_from)
        if norm_to is not None:
            u_clauses.append('received_at < ?')
            u_params.append(norm_to)
        unsynced_by_node = {
            r['node_id']: int(r['cnt'])
            for r in conn.execute(
                f"SELECT node_id, COUNT(*) AS cnt FROM sensor_readings WHERE {' AND '.join(u_clauses)} GROUP BY node_id",
                u_params,
            )
        }

        # 4. Query labels overlapping [from, to) and keep only completed (optionally confirmed-only).
        l_clauses = list(h_clauses)
        l_params: list[Any] = list(h_params)
        if norm_from is not None:
            l_clauses.append('(end_at IS NULL OR end_at > ?)')
            l_params.append(norm_from)
        if norm_to is not None:
            l_clauses.append('start_at < ?')
            l_params.append(norm_to)
        l_where = f"WHERE {' AND '.join(l_clauses)}" if l_clauses else ''
        label_rows = conn.execute(
            f'SELECT * FROM label_sessions {l_where} '
            'ORDER BY home_id ASC, room_id ASC, start_at ASC, label_id ASC',
            l_params,
        ).fetchall()

    exported_labels: list[dict[str, Any]] = []
    excluded_active = 0
    excluded_cancelled = 0
    excluded_uncertain = 0
    confirmed_count = 0
    uncertain_count = 0
    by_source: Counter[str] = Counter()
    by_home: Counter[str] = Counter()
    label_revisions: dict[str, int] = {}

    for row in label_rows:
        state = row['state']
        if state == 'active':
            excluded_active += 1
            continue
        if state == 'cancelled':
            excluded_cancelled += 1
            continue
        if confirmed_only and row['label_quality'] != 'confirmed':
            excluded_uncertain += 1
            continue
        lbl = _row_to_label(row, strip_details=strip_details)
        exported_labels.append(lbl.model_dump(mode='json'))
        if lbl.label_quality == 'confirmed':
            confirmed_count += 1
        else:
            uncertain_count += 1
        by_source[lbl.source_label] += 1
        by_home[lbl.home_id] += 1
        label_revisions[lbl.label_id] = lbl.revision

    labels_path.write_text(json.dumps(exported_labels, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    node_entries = [
        {
            'home_id': r['home_id'],
            'room_id': r['room_id'],
            'node_id': r['node_id'],
            'is_reference': bool(r['is_reference']),
        }
        for r in node_rows
    ]
    all_node_ids = sorted({r['node_id'] for r in node_rows} | set(exported_by_node) | set(unsynced_by_node))
    missing_map = {r['node_id']: int(r['missing_packets']) for r in node_rows}

    manifest: dict[str, Any] = {
        'export_format_version': '1.0',
        'schema_version': '1.0',
        'dataset_version': version,
        'exported_at': now_utc_iso(),
        'filters': {
            'homes': resolved_homes,
            'exclude_demo': exclude_demo,
            'from': norm_from,
            'to': norm_to,
            'confirmed_only': confirmed_only,
            'strip_details': strip_details,
        },
        'files': {
            'readings': {'path': 'readings.jsonl', 'count': exported_readings, 'sha256': _sha256_file(readings_path)},
            'labels': {'path': 'labels.json', 'count': len(exported_labels), 'sha256': _sha256_file(labels_path)},
        },
        'nodes': node_entries,
        'readings_quality': {
            'exported_synced_count': exported_readings,
            'excluded_unsynced_count': sum(unsynced_by_node.values()),
            'time_range_utc': {'min_timestamp': min_ts, 'max_timestamp': max_ts},
            'sensor_ok_counts': dict(sensor_ok),
            'by_node': {
                nid: {
                    'exported_count': exported_by_node[nid],
                    'unsynced_count': unsynced_by_node.get(nid, 0),
                    'missing_packets_current_boot': missing_map.get(nid, 0),
                }
                for nid in all_node_ids
            },
        },
        'labels_quality': {
            'exported_completed_count': len(exported_labels),
            'confirmed_count': confirmed_count,
            'uncertain_count': uncertain_count,
            'excluded_active_count': excluded_active,
            'excluded_cancelled_count': excluded_cancelled,
            'excluded_uncertain_count': excluded_uncertain,
            'by_source_label': dict(sorted(by_source.items())),
            'by_home': dict(sorted(by_home.items())),
            'label_revisions': label_revisions,
        },
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description='Export anonymized Contract v1 readings & labels for ML.')
    parser.add_argument('--db', default=None, help='Path to SQLite DB (defaults to DB_PATH in .env)')
    parser.add_argument('--out', required=True, help='Output directory (e.g. exports/pilot_v0_1)')
    parser.add_argument('--version', required=True, help='Dataset version tag (e.g. pilot-v0.1, v1.0)')
    parser.add_argument('--homes', default=None, help='Comma-separated home IDs to include (e.g. H01,H02)')
    parser.add_argument('--from', dest='from_ts', default=None, help='Inclusive UTC start timestamp (...Z)')
    parser.add_argument('--to', dest='to_ts', default=None, help='Exclusive UTC end timestamp (...Z)')
    parser.add_argument('--include-demo', action='store_true', help='Include home_id=demo (off by default)')
    parser.add_argument('--confirmed-only', action='store_true', help='Export only label_quality=confirmed sessions')
    parser.add_argument('--strip-details', action='store_true', help='Set label details to null for public sharing')
    args = parser.parse_args()

    settings = load_settings()
    db_path = args.db or settings.db_path
    homes = [h.strip() for h in args.homes.split(',')] if args.homes else None

    db = Database(db_path)
    try:
        db.init_schema()
        manifest = export_dataset(
            db,
            args.out,
            dataset_version=args.version,
            homes=homes,
            from_ts=args.from_ts,
            to_ts=args.to_ts,
            exclude_demo=not args.include_demo,
            confirmed_only=args.confirmed_only,
            strip_details=args.strip_details,
        )
    finally:
        db.close()

    rq = manifest['readings_quality']
    lq = manifest['labels_quality']
    print(f"Exported dataset {manifest['dataset_version']} -> {args.out}")
    print(f"  readings.jsonl : {rq['exported_synced_count']} synced (excluded {rq['excluded_unsynced_count']} unsynced)")
    print(f"  labels.json    : {lq['exported_completed_count']} completed ({lq['confirmed_count']} confirmed, {lq['uncertain_count']} uncertain)")
    print('  manifest.json  : OK (with SHA-256 & label_revisions)')


if __name__ == '__main__':
    main()

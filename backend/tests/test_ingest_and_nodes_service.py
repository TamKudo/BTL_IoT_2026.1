"""Unit tests for Week 1 Slice 3A: ingest service & nodes/readings query services."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database, parse_utc
from backend.app.core.errors import AppError
from backend.app.services.ingest import (
    ingest_status,
    ingest_telemetry,
    register_home,
    register_node,
)
from backend.app.services.nodes_readings import (
    get_latest_reading,
    get_node_status,
    list_nodes,
    list_readings,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
TELEMETRY_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_schema(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} errors: ' + '; '.join(e.message for e in errors))


class TestIngestAndNodesReadingsServices(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.qlog = Path(self._tmp.name) / 'quarantine.jsonl'
        self.settings = Settings(quarantine_log_path=str(self.qlog), online_timeout_s=30)
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_home(self.db, 'H02', 'Home 2')
        register_node(self.db, 'N01', 'H01', 'R01')
        register_node(self.db, 'N02', 'H02', 'R01')
        self.tok_h01 = TokenInfo('u1', 'user', frozenset({'H01'}))
        self.tok_all = TokenInfo('svc', 'service', frozenset({'*'}))

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _quarantine_entries(self) -> list[dict[str, Any]]:
        if not self.qlog.is_file():
            return []
        return [json.loads(line) for line in self.qlog.read_text(encoding='utf-8').splitlines()]

    def test_scenario_1_dedup_conflict_and_unsynced_isolation(self) -> None:
        pushed_to_ml: list[Any] = []
        r1 = ingest_telemetry(
            self.db, self.settings, TELEMETRY_FX['valid'],
            topic_home_id='H01', topic_node_id='N01',
            received_at='2026-11-26T01:00:00.120Z', on_reading=pushed_to_ml.append,
        )
        r2 = ingest_telemetry(
            self.db, self.settings, TELEMETRY_FX['duplicate'],
            topic_home_id='H01', topic_node_id='N01',
            received_at='2026-11-26T01:00:00.500Z', on_reading=pushed_to_ml.append,
        )
        self.assertEqual(r1.status, 'inserted')
        self.assertEqual(r2.status, 'duplicate')
        self.assertEqual(len(pushed_to_ml), 1)

        # Same (node_id, boot_id, seq) with mutated pm25 -> conflict quarantined, original preserved.
        conflicting = copy.deepcopy(TELEMETRY_FX['valid'])
        conflicting['pm25'] = 999
        r_conf = ingest_telemetry(
            self.db, self.settings, conflicting, received_at='2026-11-26T01:00:01.000Z',
            on_reading=pushed_to_ml.append,
        )
        self.assertEqual(r_conf.status, 'conflict')
        self.assertEqual(self._quarantine_entries()[-1]['reason'], 'PAYLOAD_CONFLICT')

        # Unsynced packet is saved privately, excluded from /readings & ML, still counts for seq.
        r_unsync = ingest_telemetry(
            self.db, self.settings, TELEMETRY_FX['unsynced'],
            received_at='2026-11-26T01:00:02.000Z', on_reading=pushed_to_ml.append,
        )
        self.assertEqual(r_unsync.status, 'unsynced')
        self.assertEqual(len(pushed_to_ml), 1)

        items, cursor = list_readings(self.db, self.tok_h01)
        self.assertIsNone(cursor)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].pm25, 12)
        _assert_schema(items[0].model_dump(), 'reading')

        with self.db.read() as conn:
            total_rows = conn.execute('SELECT COUNT(*) FROM sensor_readings').fetchone()[0]
        self.assertEqual(total_rows, 2)  # 1 synced + 1 unsynced stored separately via time_synced=0

    def test_stored_sgp41_reading_and_status_use_current_output_shape(self) -> None:
        packet = TELEMETRY_FX['valid']
        result = ingest_telemetry(self.db, self.settings, packet, received_at=packet['timestamp'])
        self.assertEqual(result.status, 'inserted')
        old_flags = json.dumps({'sds011': 'ok', 'sgp41': 'ok', 'scd40': 'ok'})
        with self.db.transaction() as conn:
            conn.execute('UPDATE sensor_readings SET sensor_flags_json = ?', (old_flags,))
            conn.execute("UPDATE node_status SET sensor_flags_json = ? WHERE node_id = 'N01'", (old_flags,))

        reading = get_latest_reading(self.db, self.tok_h01, 'N01').model_dump()
        status = get_node_status(self.db, self.settings, self.tok_h01, 'N01').model_dump()
        _assert_schema(reading, 'reading')
        _assert_schema(status, 'nodeStatus')
        self.assertEqual(reading['sensor_flags'], packet['sensor_flags'])
        self.assertEqual(status['sensor_flags'], packet['sensor_flags'])
        self.assertEqual(reading['voc_raw'], packet['voc_raw'])
        with self.db.read() as conn:
            self.assertEqual(conn.execute('SELECT sensor_flags_json FROM sensor_readings').fetchone()[0], old_flags)

    def test_scenario_2_status_lwt_retained_timeout_and_stale_boot(self) -> None:
        # Retained online after backend restart requires fresh telemetry before online=True.
        ingest_status(
            self.db, self.settings, TELEMETRY_FX['status_online'],
            retained=True, received_at='2026-11-26T01:00:00.000Z',
        )
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:01.000Z'))
        self.assertFalse(st.online)
        _assert_schema(st.model_dump(), 'nodeStatus')

        # Non-retained online makes node online within 30s timeout.
        ingest_status(
            self.db, self.settings, TELEMETRY_FX['status_online'],
            retained=False, received_at='2026-11-26T01:00:02.000Z',
        )
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:10.000Z'))
        self.assertTrue(st.online)
        st_expired = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:35.000Z'))
        self.assertFalse(st_expired.online)

        # Telemetry confirms online; LWT immediately marks offline.
        ingest_telemetry(self.db, self.settings, TELEMETRY_FX['valid'], received_at='2026-11-26T01:00:05.000Z')
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:10.000Z'))
        self.assertTrue(st.online)
        self.assertEqual(st.boot_id, 'B001')

        ingest_status(self.db, self.settings, TELEMETRY_FX['status_lwt'], received_at='2026-11-26T01:00:11.000Z')
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:12.000Z'))
        self.assertFalse(st.online)

        # Reboot into B002; stale B001 status/telemetry must not overwrite B002 status.
        ingest_telemetry(self.db, self.settings, TELEMETRY_FX['reboot'], received_at='2026-11-26T01:00:15.000Z')
        r_stale = ingest_status(
            self.db, self.settings, TELEMETRY_FX['status_lwt'], received_at='2026-11-26T01:00:16.000Z'
        )
        self.assertEqual(r_stale.status, 'ignored_stale_boot')
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:20.000Z'))
        self.assertEqual(st.boot_id, 'B002')
        self.assertTrue(st.online)

    def test_out_of_order_replay_reduces_missing_packets_and_keeps_latest_flags(self) -> None:
        base = copy.deepcopy(TELEMETRY_FX['valid'])
        # Arrive seq=2 first (missing 0 and 1 -> missing_packets=2).
        p2 = copy.deepcopy(base)
        p2.update({'boot_id': 'B10', 'seq': 2, 'timestamp': '2026-11-26T01:00:02.000Z'})
        ingest_telemetry(self.db, self.settings, p2, received_at='2026-11-26T01:00:02.100Z')
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:03.000Z'))
        self.assertEqual(st.missing_packets, 2)

        # Late seq=0 with sensor error arrives -> missing drops to 1, newer seq=2 flags preserved!
        p0 = copy.deepcopy(TELEMETRY_FX['sensor_unavailable'])
        p0.update({'boot_id': 'B10', 'seq': 0, 'timestamp': '2026-11-26T01:00:00.000Z'})
        ingest_telemetry(self.db, self.settings, p0, received_at='2026-11-26T01:00:03.000Z')
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:04.000Z'))
        self.assertEqual(st.missing_packets, 1)
        self.assertEqual(st.sensor_flags.sds011, 'ok')

        # Late seq=1 arrives -> missing drops to 0.
        p1 = copy.deepcopy(base)
        p1.update({'boot_id': 'B10', 'seq': 1, 'timestamp': '2026-11-26T01:00:01.000Z'})
        ingest_telemetry(self.db, self.settings, p1, received_at='2026-11-26T01:00:04.000Z')
        st = get_node_status(self.db, self.settings, self.tok_h01, 'N01', now=parse_utc('2026-11-26T01:00:05.000Z'))
        self.assertEqual(st.missing_packets, 0)

    def test_rejections_quarantined_for_schema_topic_skew_and_unregistered(self) -> None:
        r_schema = ingest_telemetry(self.db, self.settings, {'bad': 1})
        r_topic = ingest_telemetry(
            self.db, self.settings, TELEMETRY_FX['valid'], topic_home_id='H02', topic_node_id='N01'
        )
        r_skew = ingest_telemetry(
            self.db, self.settings, TELEMETRY_FX['valid'], received_at='2026-11-26T00:50:00.000Z'
        )
        unreg = copy.deepcopy(TELEMETRY_FX['valid'])
        unreg['node_id'] = 'N99'
        r_unreg = ingest_telemetry(self.db, self.settings, unreg, received_at='2026-11-26T01:00:01.000Z')

        self.assertEqual([r.reason for r in (r_schema, r_topic, r_skew, r_unreg)], [
            'SCHEMA_ERROR', 'TOPIC_MISMATCH', 'CLOCK_SKEW_FUTURE', 'UNREGISTERED_NODE',
        ])
        self.assertEqual(len(self._quarantine_entries()), 4)

    def test_nodes_latest_and_readings_pagination_and_home_scoping(self) -> None:
        # Valid node without readings raises 404 NO_READING.
        with self.assertRaises(AppError) as ctx:
            get_latest_reading(self.db, self.tok_h01, 'N01')
        self.assertEqual(ctx.exception.code, 'NO_READING')
        self.assertEqual(ctx.exception.status_code, 404)

        # Cross-home access raises 403 FORBIDDEN.
        with self.assertRaises(AppError) as ctx:
            get_node_status(self.db, self.settings, self.tok_h01, 'N02')
        self.assertEqual(ctx.exception.code, 'FORBIDDEN')

        # list_nodes pagination & scoping.
        nodes_h01, c_h01 = list_nodes(self.db, self.tok_h01)
        self.assertEqual([n.node_id for n in nodes_h01], ['N01'])
        self.assertIsNone(c_h01)

        page1, cur1 = list_nodes(self.db, self.tok_all, limit=1)
        self.assertEqual([n.node_id for n in page1], ['N01'])
        self.assertIsNotNone(cur1)
        page2, cur2 = list_nodes(self.db, self.tok_all, limit=1, cursor=cur1)
        self.assertEqual([n.node_id for n in page2], ['N02'])
        self.assertIsNone(cur2)

        # Insert 3 synced readings at T0, T1, T2 and paginate with limit=2 and [from, to).
        for i in range(3):
            pkt = copy.deepcopy(TELEMETRY_FX['valid'])
            pkt.update({
                'boot_id': 'BP',
                'seq': i,
                'timestamp': f'2026-11-26T01:00:0{i}.000Z',
                'scd40_sample_at': f'2026-11-26T01:00:0{i}.000Z',
            })
            ingest_telemetry(self.db, self.settings, pkt, received_at=f'2026-11-26T01:00:0{i}.100Z')

        latest = get_latest_reading(self.db, self.tok_h01, 'N01')
        self.assertEqual(latest.seq, 2)
        _assert_schema(latest.model_dump(), 'reading')

        p1, rc1 = list_readings(self.db, self.tok_h01, limit=2)
        self.assertEqual([r.seq for r in p1], [2, 1])
        self.assertIsNotNone(rc1)
        p2, rc2 = list_readings(self.db, self.tok_h01, limit=2, cursor=rc1)
        self.assertEqual([r.seq for r in p2], [0])
        self.assertIsNone(rc2)

        # [from, to) semantics: from inclusive, to exclusive.
        window, _ = list_readings(
            self.db, self.tok_h01,
            from_ts='2026-11-26T01:00:00Z',
            to_ts='2026-11-26T01:00:02Z',
        )
        self.assertEqual([r.seq for r in window], [1, 0])


if __name__ == '__main__':
    unittest.main()

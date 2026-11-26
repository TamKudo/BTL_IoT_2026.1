"""Unit tests for Week 1 Slice 1: config, SQLite WAL schema, and helpers."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.app.core.config import load_settings
from backend.app.core.db import (
    Database,
    canonical_hash,
    make_id,
    normalize_utc,
    parse_utc,
)

T0, T1, T2 = '2026-11-26T01:00:00.000Z', '2026-11-26T01:01:00.000Z', '2026-11-26T01:02:00.000Z'


class TestDbAndConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(':memory:')
        self.db.init_schema()
        self._exec("INSERT INTO homes(home_id,name,created_at) VALUES('H01','Home 1',?)", (T0,))
        self._exec("INSERT INTO nodes(node_id,home_id,room_id,created_at) VALUES('N01','H01','R01',?)", (T0,))

    def tearDown(self) -> None:
        self.db.close()

    def _exec(self, sql: str, params: tuple = ()) -> None:
        with self.db.transaction() as conn:
            conn.execute(sql, params)

    def test_schema_creates_all_9_tables_and_wal_on_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fdb = Database(Path(tmp) / 'test.db')
            try:
                fdb.init_schema()
                with fdb.read() as conn:
                    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                    mode = conn.execute('PRAGMA journal_mode').fetchone()[0]
                    fk = conn.execute('PRAGMA foreign_keys').fetchone()[0]
                expected = {
                    'homes', 'nodes', 'sensor_readings', 'node_status', 'label_sessions',
                    'detected_events', 'predictions', 'weekly_reports', 'idempotency_keys',
                }
                self.assertTrue(expected.issubset(tables))
                self.assertEqual(mode.lower(), 'wal')
                self.assertEqual(fk, 1)
            finally:
                fdb.close()

    def test_sensor_readings_dedup_unsynced_and_scd_order(self) -> None:
        sql = (
            'INSERT INTO sensor_readings(node_id,boot_id,seq,home_id,room_id,schema_version,'
            'uptime_ms,timestamp,scd40_sample_at,time_synced,sensor_flags_json,received_at,payload_hash) '
            'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)'
        )
        self._exec(sql, ('N01', 'B1', 0, 'H01', 'R01', '1.0', 1000, T1, T0, 1, '{}', T1, 'h1'))
        self._exec(sql, ('N01', 'B1', 1, 'H01', 'R01', '1.0', 2000, None, None, 0, '{}', T1, 'h2'))
        for bad_row in (
            ('N01', 'B1', 0, 'H01', 'R01', '1.0', 1000, T1, T0, 1, '{}', T1, 'h1'),  # duplicate PK
            ('N01', 'B1', 2, 'H01', 'R01', '1.0', 3000, T0, T1, 1, '{}', T1, 'h3'),  # scd40_sample_at > timestamp
            ('N01', 'B1', 3, 'H01', 'R01', '1.0', 4000, T1, None, 0, '{}', T1, 'h4'),  # unsynced with timestamp
        ):
            with self.assertRaises(sqlite3.IntegrityError):
                self._exec(sql, bad_row)

    def test_label_event_prediction_and_report_constraints(self) -> None:
        ins_label = (
            'INSERT INTO label_sessions(label_id,home_id,room_id,source_label,start_at,end_at,'
            'state,context_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)'
        )
        ins_pred = (
            'INSERT INTO predictions(prediction_id,event_id,window_s,as_of,features_json,'
            'source_label,confidence,model_version,method,decision_status,review_of_prediction_id,'
            'explanation,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)'
        )
        ins_rep = (
            'INSERT INTO weekly_reports(home_id,room_scope,week_start,room_id,week_end,'
            'generated_at,coverage_ratio,by_source_json,unclassified_duration_s,recommendations_json) '
            'VALUES(?,?,?,?,?,?,?,?,?,?)'
        )
        self._exec(ins_label, ('L1', 'H01', 'R01', 'incense', T0, None, 'active', '{}', T0, T0))
        self._exec(
            'INSERT INTO detected_events(event_id,home_id,room_id,node_id,start_at,detected_at,'
            'end_at,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)',
            ('E1', 'H01', 'R01', 'N01', T0, T1, T2, 'closed', T1, T2),
        )
        self._exec(ins_pred, ('P1', 'E1', 60, T1, '{}', 'incense', 0.7, 'rf-v1', 'rf', 'uncertain', None, None, T1))
        self._exec(ins_pred, ('P2', 'E1', 60, T1, '{}', 'unknown', None, 'llm-v1', 'llm', 'uncertain', 'P1', 'Unclear', T1))
        self._exec(ins_rep, ('H01', '__ALL__', '2026-11-23', None, '2026-11-30', T2, 0.8, '[]', 0, '[]'))

        with self.assertRaises(sqlite3.IntegrityError):  # completed label with end_at <= start_at
            self._exec(ins_label, ('L2', 'H01', 'R01', 'frying', T1, T0, 'completed', '{}', T1, T1))
        with self.assertRaises(sqlite3.IntegrityError):  # llm prediction with non-null confidence
            self._exec(ins_pred, ('P3', 'E1', 60, T1, '{}', 'unknown', 0.5, 'llm-v1', 'llm', 'uncertain', 'P1', 'Bad', T1))
        with self.assertRaises(sqlite3.IntegrityError):  # duplicate home-level weekly report
            self._exec(ins_rep, ('H01', '__ALL__', '2026-11-23', None, '2026-11-30', T2, 0.9, '[]', 0, '[]'))

    def test_helpers_and_config_loading(self) -> None:
        self.assertEqual(normalize_utc('2026-11-26T01:00:00Z'), T0)
        self.assertEqual(parse_utc(T0).tzinfo.utcoffset(None).total_seconds(), 0)
        with self.assertRaises(ValueError):
            parse_utc('2026-11-26T08:00:00+07:00')
        self.assertEqual(canonical_hash({'b': 1, 'a': 2}), canonical_hash({'a': 2, 'b': 1}))
        with self.assertRaises(ValueError):
            canonical_hash({'bad': float('nan')})
        self.assertTrue(make_id('E').startswith('E_'))

        cfg = load_settings(env={
            'DB_PATH': 'x.db',
            'API_TOKENS_JSON': '{"tok1":{"role":"user","homes":["H01"]},"svc":{"role":"service","homes":["*"]}}',
        })
        self.assertTrue(cfg.api_tokens['tok1'].can_access_home('H01'))
        self.assertFalse(cfg.api_tokens['tok1'].can_access_home('H02'))
        self.assertTrue(cfg.api_tokens['svc'].can_access_home('H99'))
        for bad_env in (
            {'API_TOKENS_JSON': '{"bad":{"role":"invalid","homes":["H01"]}}'},
            {'API_TOKENS_JSON': '{"bad":{"role":"user","homes":[]}}'},
            {'API_TOKENS_JSON': '{"t1":{"id":"dup","role":"user","homes":["H01"]},"t2":{"id":"dup","role":"user","homes":["H02"]}}'},
            {'LLM_TIMEOUT_S': 'nan'},
            {'LLM_TIMEOUT_S': 'inf'},
        ):
            with self.assertRaises(ValueError):
                load_settings(env=bad_env)


if __name__ == '__main__':
    unittest.main()

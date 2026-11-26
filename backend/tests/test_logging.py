"""Unit tests for system UTC rotating logger and quarantine JSONL logging."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

from backend.app.core.config import load_settings
from backend.app.core.logging_utils import (
    MAX_QUARANTINE_PAYLOAD_CHARS,
    close_logging,
    get_logger,
    log_quarantine,
    redact_sensitive,
    setup_logging,
)

UTC_PREFIX_RE = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z \| ')


class TestLoggingUtils(unittest.TestCase):
    def test_setup_logging_writes_utc_lines_and_respects_level(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / 'sub' / 'backend.log'
            root_logger = setup_logging(log_file, level='WARNING', enable_console=False, logger_name='backend_test')
            try:
                # Re-calling setup_logging should not duplicate handlers.
                root_logger = setup_logging(log_file, level='WARNING', enable_console=False, logger_name='backend_test')
                self.assertEqual(len(root_logger.handlers), 1)

                child = root_logger.getChild('ingest')
                child.info('should_be_hidden')
                child.warning('node=N01 seq=5 skipped')
                child.error('db_error code=500')
            finally:
                close_logging(root_logger)

            lines = log_file.read_text(encoding='utf-8').splitlines()
            self.assertEqual(len(lines), 2)
            for line in lines:
                self.assertRegex(line, UTC_PREFIX_RE)
            self.assertIn('WARNING', lines[0])
            self.assertIn('node=N01 seq=5 skipped', lines[0])
            self.assertIn('ERROR', lines[1])

    def test_get_logger_prefixes_under_backend_namespace(self) -> None:
        self.assertEqual(get_logger('ingest').name, 'backend.ingest')
        self.assertEqual(get_logger('backend.api').name, 'backend.api')
        with self.assertRaises(ValueError):
            setup_logging('logs/ignored.log', level='VERBOSE', enable_console=False, logger_name='backend_bad')

    def test_quarantine_jsonl_handles_dict_bytes_nan_and_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            qfile = Path(tmp) / 'q' / 'quarantine.jsonl'
            log_quarantine(
                qfile,
                reason='PAYLOAD_CONFLICT',
                detail='Hash mismatch for (N01, B1, 10)',
                payload={'node_id': 'N01', 'pm25': 12},
                topic='iot/v1/H01/N01/telemetry',
            )
            log_quarantine(
                qfile,
                reason='INVALID_JSON',
                detail='Unexpected byte sequence',
                payload=b'\xff{broken',
                topic='iot/v1/H01/N01/telemetry',
            )
            log_quarantine(
                qfile,
                reason='NON_FINITE',
                detail='Contains NaN',
                payload={'pm25': float('nan')},
            )
            log_quarantine(
                qfile,
                reason='OVERSIZED',
                detail='Too large',
                payload='x' * (MAX_QUARANTINE_PAYLOAD_CHARS + 200),
            )

            records = [json.loads(line) for line in qfile.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(len(records), 4)
            self.assertEqual(records[0]['reason'], 'PAYLOAD_CONFLICT')
            self.assertEqual(records[0]['payload'], {'node_id': 'N01', 'pm25': 12})
            self.assertEqual(records[1]['reason'], 'INVALID_JSON')
            self.assertIn('{broken', records[1]['payload'])
            self.assertEqual(records[2]['reason'], 'NON_FINITE')
            self.assertIsInstance(records[2]['payload'], str)
            self.assertTrue(records[3]['payload'].endswith('...[truncated]'))

    def test_redact_sensitive_and_config_log_settings(self) -> None:
        redacted = redact_sensitive({
            'Authorization': 'Bearer secret-token',
            'password': 'pw',
            'chat_id': '12345',
            'home_id': 'H01',
        })
        self.assertEqual(redacted['Authorization'], '***')
        self.assertEqual(redacted['password'], '***')
        self.assertEqual(redacted['chat_id'], '***')
        self.assertEqual(redacted['home_id'], 'H01')

        cfg = load_settings(env={'LOG_PATH': 'custom/app.log', 'LOG_LEVEL': 'debug'})
        self.assertEqual(cfg.log_path, 'custom/app.log')
        self.assertEqual(cfg.log_level, 'DEBUG')
        with self.assertRaises(ValueError):
            load_settings(env={'LOG_LEVEL': 'NOPE'})


if __name__ == '__main__':
    unittest.main()

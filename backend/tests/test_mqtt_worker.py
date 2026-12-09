"""Unit & integration tests for Week 2 Slice 6: MQTT worker, bridge, config & fixture publisher."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from paho.mqtt import client as mqtt

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo, load_settings
from backend.app.core.db import Database
from backend.app.schemas import ReadingOut
from backend.app.services.ingest import register_home, register_node
from backend.app.workers.mqtt_client import (
    STATUS_SUB_TOPIC,
    TELEMETRY_SUB_TOPIC,
    MqttIngestBridge,
    MqttWorker,
    parse_v1_topic,
)
from backend.scripts.mqtt_publish_fixtures import build_fixture_messages

REPO_ROOT = Path(__file__).resolve().parents[2]
TEL_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json').read_text(encoding='utf-8'))


class _FakePahoClient:
    def __init__(self, client_id: str) -> None:
        self.client_id = client_id
        self.auth: tuple[str, str | None] | None = None
        self.reconnect_delay: tuple[int, int] | None = None
        self.connected_args: tuple[str, int, int] | None = None
        self.subscriptions: list[Any] = []
        self.loop_started = 0
        self.loop_stopped = 0
        self.disconnected = 0
        self.on_connect: Any = None
        self.on_disconnect: Any = None
        self.on_message: Any = None

    def username_pw_set(self, username: str, password: str | None = None) -> None:
        self.auth = (username, password)

    def reconnect_delay_set(self, min_delay: int = 1, max_delay: int = 120) -> None:
        self.reconnect_delay = (min_delay, max_delay)

    def connect_async(self, host: str, port: int, keepalive: int = 60) -> None:
        self.connected_args = (host, port, keepalive)

    def loop_start(self) -> None:
        self.loop_started += 1

    def loop_stop(self) -> None:
        self.loop_stopped += 1

    def disconnect(self) -> None:
        self.disconnected += 1

    def subscribe(self, topics: Any) -> None:
        self.subscriptions.append(topics)


class TestMqttWorkerAndBridge(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.qpath = Path(self._tmp.name) / 'quarantine.jsonl'
        self.settings = Settings(
            quarantine_log_path=str(self.qpath),
            mqtt_host='127.0.0.1',
            mqtt_port=1883,
            mqtt_username='esp_user',
            mqtt_password='secret',
            mqtt_client_id='test-worker',
            api_tokens={'tok-h01': TokenInfo('u1', 'user', frozenset({'H01'}))},
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_node(self.db, 'N01', 'H01', 'R01')

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_default_worker_keeps_mqtt_session_for_configured_client_id(self) -> None:
        with patch('backend.app.workers.mqtt_client.mqtt.Client') as client:
            MqttWorker(self.settings, self.db)
        client.assert_called_once_with(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id='test-worker',
            clean_session=False,
        )

    def test_parse_v1_topic_and_new_config_fields(self) -> None:
        self.assertEqual(parse_v1_topic('iot/v1/H01/N01/telemetry'), ('H01', 'N01', 'telemetry'))
        self.assertEqual(parse_v1_topic('iot/v1/H01/N01/status'), ('H01', 'N01', 'status'))
        for bad in (
            'indoor/H01/N01/telemetry',
            'iot/v2/H01/N01/telemetry',
            'iot/v1/H01/N01/health',
            'iot/v1//N01/telemetry',
            'iot/v1/H01/N01/telemetry/extra',
        ):
            self.assertIsNone(parse_v1_topic(bad))

        cfg = load_settings(env={
            'MQTT_ENABLED': 'true',
            'MQTT_CLIENT_ID': 'custom-id',
            'MQTT_KEEPALIVE_S': '45',
            'BACKEND_API_BASE_URL': 'http://127.0.0.1:8000/',
            'BACKEND_BOT_TOKEN': 'dev-bot',
            'TELEGRAM_BOT_TOKEN': 'tg-tok',
            'TELEGRAM_CHAT_HOMES_JSON': '{"1001":{"home_id":"H01","room_id":"R01"}}',
        })
        self.assertTrue(cfg.mqtt_enabled)
        self.assertEqual(cfg.mqtt_client_id, 'custom-id')
        self.assertEqual(cfg.mqtt_keepalive_s, 45)
        self.assertEqual(cfg.backend_api_base_url, 'http://127.0.0.1:8000')
        self.assertEqual(cfg.telegram_chat_homes['1001'].home_id, 'H01')
        self.assertEqual(cfg.telegram_chat_homes['1001'].room_id, 'R01')

        for bad_env in (
            {'MQTT_ENABLED': 'maybe'},
            {'MQTT_KEEPALIVE_S': '2'},
            {'TELEGRAM_CHAT_HOMES_JSON': '[]'},
            {'TELEGRAM_CHAT_HOMES_JSON': '{"1001":{"home_id":"H01"}}'},
        ):
            with self.assertRaises((ValueError, TypeError)):
                load_settings(env=bad_env)

    def test_bridge_dedup_unsynced_lwt_retained_and_ml_monotonic_dispatch(self) -> None:
        forwarded: list[ReadingOut] = []
        fail_next = [False]

        def on_reading(r: ReadingOut) -> None:
            if fail_next[0]:
                fail_next[0] = False
                raise RuntimeError('ML boom')
            forwarded.append(r)

        bridge = MqttIngestBridge(self.db, self.settings, on_reading=on_reading)
        now = datetime(2026, 11, 26, 1, 0, 15, tzinfo=UTC)
        app = create_app(self.settings, self.db, clock=lambda: now)
        hdr = {'Authorization': 'Bearer tok-h01'}

        with TestClient(app) as client:
            # 1. Retained online status awaits real telemetry -> online=False.
            r1 = bridge.handle_message(
                'iot/v1/H01/N01/status',
                json.dumps(TEL_FX['status_online']).encode('utf-8'),
                retained=True,
                received_at='2026-11-26T00:59:58.000Z',
            )
            self.assertEqual(r1.status, 'inserted')
            self.assertFalse(client.get('/api/v1/nodes/N01/status', headers=hdr).json()['online'])

            # 2. Valid telemetry delivered twice -> only 1 reading stored and 1 forwarded to ML.
            valid_bytes = json.dumps(TEL_FX['valid']).encode('utf-8')
            self.assertEqual(
                bridge.handle_message('iot/v1/H01/N01/telemetry', valid_bytes, received_at='2026-11-26T01:00:00.120Z').status,
                'inserted',
            )
            self.assertEqual(
                bridge.handle_message('iot/v1/H01/N01/telemetry', valid_bytes, received_at='2026-11-26T01:00:00.300Z').status,
                'duplicate',
            )
            self.assertEqual(len(forwarded), 1)
            self.assertTrue(client.get('/api/v1/nodes/N01/status', headers=hdr).json()['online'])

            # 3. Late out-of-order packet (earlier timestamp) saved to DB but skipped for ML.
            older = copy.deepcopy(TEL_FX['valid'])
            older['seq'] = 119
            older['uptime_ms'] = 119000
            older['timestamp'] = '2026-11-26T00:59:59.000Z'
            self.assertEqual(
                bridge.handle_message(
                    'iot/v1/H01/N01/telemetry', json.dumps(older).encode('utf-8'), received_at='2026-11-26T01:00:01.000Z'
                ).status,
                'inserted',
            )
            self.assertEqual(len(forwarded), 1)

            # 4. Unsynced packet saved separately and NOT forwarded to ML or /readings.
            self.assertEqual(
                bridge.handle_message(
                    'iot/v1/H01/N01/telemetry',
                    json.dumps(TEL_FX['unsynced']).encode('utf-8'),
                    received_at='2026-11-26T01:00:05.000Z',
                ).status,
                'unsynced',
            )
            self.assertEqual(len(forwarded), 1)

            # 5. ML callback exception does NOT crash ingest; reading is still saved.
            fail_next[0] = True
            self.assertEqual(
                bridge.handle_message(
                    'iot/v1/H01/N01/telemetry',
                    json.dumps(TEL_FX['reboot']).encode('utf-8'),
                    received_at='2026-11-26T01:00:10.000Z',
                ).status,
                'inserted',
            )
            self.assertEqual(len(client.get('/api/v1/readings', headers=hdr).json()['items']), 3)

            # 6. LWT for current boot (B002) marks node offline immediately.
            lwt_b2 = {**TEL_FX['status_lwt'], 'boot_id': 'B002'}
            bridge.handle_message(
                'iot/v1/H01/N01/status',
                json.dumps(lwt_b2).encode('utf-8'),
                retained=True,
                received_at='2026-11-26T01:00:12.000Z',
            )
            self.assertFalse(client.get('/api/v1/nodes/N01/status', headers=hdr).json()['online'])

    def test_bridge_quarantines_invalid_topic_json_nan_oversized_and_mismatch(self) -> None:
        bridge = MqttIngestBridge(self.db, self.settings)
        self.assertEqual(bridge.handle_message('indoor/H01/N01/telemetry', b'{}').reason, 'INVALID_TOPIC')
        self.assertEqual(bridge.handle_message('iot/v1/H01/N01/telemetry', b'\xff\xfe').reason, 'INVALID_JSON')
        self.assertEqual(bridge.handle_message('iot/v1/H01/N01/telemetry', b'not-json').reason, 'INVALID_JSON')
        self.assertEqual(bridge.handle_message('iot/v1/H01/N01/telemetry', b'[1,2,3]').reason, 'INVALID_JSON')
        self.assertEqual(bridge.handle_message('iot/v1/H01/N01/telemetry', b'{"pm25": NaN}').reason, 'INVALID_JSON')
        self.assertEqual(
            bridge.handle_message('iot/v1/H01/N01/telemetry', b'{"a":"' + b'x' * 70_000 + b'"}').reason,
            'INVALID_JSON',
        )
        self.assertEqual(
            bridge.handle_message('iot/v1/H02/N01/telemetry', json.dumps(TEL_FX['valid']).encode('utf-8')).reason,
            'TOPIC_MISMATCH',
        )
        lines = [json.loads(line) for line in self.qpath.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(len(lines), 7)
        self.assertEqual([x['reason'] for x in lines], [
            'INVALID_TOPIC', 'INVALID_JSON', 'INVALID_JSON', 'INVALID_JSON',
            'INVALID_JSON', 'INVALID_JSON', 'TOPIC_MISMATCH',
        ])

    def test_worker_lifecycle_fake_paho_and_fastapi_lifespan(self) -> None:
        created_clients: list[_FakePahoClient] = []

        def factory(client_id: str) -> _FakePahoClient:
            c = _FakePahoClient(client_id)
            created_clients.append(c)
            return c

        worker = MqttWorker(self.settings, self.db, client_factory=factory)
        fake = created_clients[0]
        self.assertEqual(fake.client_id, 'test-worker')
        self.assertEqual(fake.auth, ('esp_user', 'secret'))
        self.assertEqual(fake.reconnect_delay, (1, 30))

        # Connect failure does not subscribe; connect success subscribes both QoS 1 topics.
        worker._on_connect(fake, None, None, SimpleNamespace(is_failure=True))
        self.assertEqual(fake.subscriptions, [])
        worker._on_connect(fake, None, None, SimpleNamespace(is_failure=False))
        self.assertEqual(fake.subscriptions, [[(TELEMETRY_SUB_TOPIC, 1), (STATUS_SUB_TOPIC, 1)]])

        # Incoming paho message is routed through bridge safely (date-independent live timestamp).
        live_pkt = build_fixture_messages(TEL_FX, shift_timestamps=True)[1][1]
        msg = SimpleNamespace(
            topic='iot/v1/H01/N01/telemetry',
            payload=json.dumps(live_pkt).encode('utf-8'),
            retain=False,
        )
        worker._on_message(fake, None, msg)
        with self.db.read() as conn:
            cnt = conn.execute('SELECT COUNT(*) FROM sensor_readings').fetchone()[0]
        self.assertEqual(cnt, 1)

        # Lifespan starts and stops worker cleanly; duplicate start/stop are idempotent.
        app = create_app(self.settings, self.db, mqtt_worker=worker)
        with TestClient(app) as client:
            self.assertEqual(client.get('/health').status_code, 200)
            self.assertEqual(fake.loop_started, 1)
            self.assertEqual(fake.connected_args, ('127.0.0.1', 1883, 60))
            worker.start()  # idempotent
            self.assertEqual(fake.loop_started, 1)
        self.assertEqual(fake.disconnected, 1)
        self.assertEqual(fake.loop_stopped, 1)
        worker.stop()  # idempotent
        self.assertEqual(fake.loop_stopped, 1)

    def test_fixture_publisher_messages_ingest_cleanly_with_live_timestamps(self) -> None:
        now = datetime(2026, 4, 15, 10, 0, 0, tzinfo=UTC)
        msgs = build_fixture_messages(TEL_FX, now_utc=now, shift_timestamps=True, send_lwt=True)
        self.assertEqual(len(msgs), 7)
        self.assertEqual(msgs[1][1]['boot_id'], 'LIVE_100000_B001')
        self.assertEqual(msgs[6][1]['boot_id'], 'LIVE_100000_B002')
        bridge = MqttIngestBridge(self.db, self.settings)
        statuses = [
            bridge.handle_message(
                topic,
                json.dumps(payload).encode('utf-8'),
                retained=retain,
                received_at=now.strftime('%Y-%m-%dT%H:%M:%S.000Z'),
            ).status
            for topic, payload, retain in msgs
        ]
        self.assertEqual(statuses, ['inserted', 'inserted', 'duplicate', 'inserted', 'unsynced', 'inserted', 'inserted'])


if __name__ == '__main__':
    unittest.main()

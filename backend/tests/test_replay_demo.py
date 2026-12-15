"""Unit & integration tests for backend/scripts/replay_demo.py (Chặng 11A)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database, format_utc, parse_utc
from backend.app.services.ingest import ingest_telemetry, register_home, register_node
from backend.app.workers.ml_orchestrator import (
    RealtimeMlOrchestrator,
    resolve_ml_pipeline,
)
from backend.app.workers.mqtt_client import MqttIngestBridge
from backend.reports.weekly_calculator import (
    calculate_weekly_reports,
    resolve_weekly_recommender,
)
from backend.scripts.export_dataset import export_dataset
from backend.scripts.replay_demo import (
    BUILTIN_SCENARIOS,
    build_builtin_scenario,
    export_anonymized_jsonl,
    load_readings_from_db,
    load_readings_from_file,
    main,
    prepare_replay_stream,
    publish_replay,
)
from llm.mock_reviewer import mock_review
from ml.detector import PM25Detector
from ml.replay import replay_readings

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
TEL_FIXTURE_PATH = REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json'
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _assert_def(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'{def_name} schema errors: ' + '; '.join(e.message for e in errors))


class _FakePublishInfo:
    def wait_for_publish(self, timeout: float | None = None) -> None:
        assert timeout is None or timeout > 0


class _FakeMqttClient:
    def __init__(self, client_id: str, *, fail_after: int | None = None) -> None:
        self.client_id = client_id
        self.fail_after = fail_after
        self.auth: tuple[str, str | None] | None = None
        self.connected: tuple[str, int, int] | None = None
        self.published: list[tuple[str, dict[str, Any], int, bool]] = []
        self.loop_started = 0
        self.loop_stopped = 0
        self.disconnected = 0

    def username_pw_set(self, username: str, password: str | None = None) -> None:
        self.auth = (username, password)

    def connect(self, host: str, port: int, keepalive: int = 60) -> None:
        self.connected = (host, port, keepalive)

    def loop_start(self) -> None:
        self.loop_started += 1

    def loop_stop(self) -> None:
        self.loop_stopped += 1

    def disconnect(self) -> None:
        self.disconnected += 1

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> _FakePublishInfo:
        if self.fail_after is not None and len(self.published) >= self.fail_after:
            raise KeyboardInterrupt
        self.published.append((topic, json.loads(payload), qos, retain))
        return _FakePublishInfo()


class TestReplayDemo(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / 'test_replay.db'
        self.db = Database(str(self.db_path))
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_node(self.db, 'N01', 'H01', 'R01')
        register_node(self.db, 'N02', 'H01', 'R02')
        self.settings = Settings(
            db_path=str(self.db_path),
            quarantine_log_path=str(self.tmp_dir / 'q.jsonl'),
            api_tokens={'tok-u': TokenInfo('u1', 'user', frozenset({'H01'}))},
        )

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_builtin_scenarios_match_v1_schema_and_reject_unknown(self) -> None:
        expected_counts = {
            'frying': 200, 'occupied_room': 130, 'spike': 88,
            'pilot_demo': 290, 'pilot_demo_legacy': 250,
        }
        for name in BUILTIN_SCENARIOS:
            readings = build_builtin_scenario(name)
            self.assertEqual(len(readings), expected_counts[name])
            for pkt in readings:
                _assert_def(pkt, 'telemetry')
                self.assertNotIn('received_at', pkt)
        with self.assertRaises(ValueError):
            build_builtin_scenario('invalid_name')

    def test_timestamp_shifting_never_causes_future_skew_across_speeds_and_gaps(self) -> None:
        now = datetime(2026, 12, 4, 15, 0, 0, tzinfo=UTC)
        base = build_builtin_scenario('spike')
        # Inject a 600s real recording gap in the middle to test max_gap_s cap safety!
        gapped = base[:5] + [
            {
                **base[5],
                'seq': 605,
                'uptime_ms': 605_000,
                'timestamp': format_utc(parse_utc(base[4]['timestamp']) + timedelta(seconds=600)),
            }
        ]

        for speed, max_gap, data in (
            (1.0, 5.0, base),
            (5.0, 5.0, base),
            (0.0, 5.0, base),
            (0.5, 5.0, base),
            (1.0, 2.0, gapped),
        ):
            with self.subTest(speed=speed, max_gap=max_gap, n=len(data)):
                events = prepare_replay_stream(
                    data,
                    speed=speed,
                    max_gap_s=max_gap,
                    shift_timestamps=True,
                    now_utc=now,
                    send_lwt=True,
                )
                self.assertEqual(events[0].topic, 'iot/v1/H01/N01/status')
                self.assertTrue(events[0].payload['online'])
                _assert_def(events[0].payload, 'mqttStatus')
                self.assertEqual(events[-1].topic, 'iot/v1/H01/N01/status')
                self.assertFalse(events[-1].payload['online'])
                _assert_def(events[-1].payload, 'mqttStatus')

                wall = now
                for ev in events:
                    wall += timedelta(seconds=ev.delay_before_s)
                    if ev.topic.endswith('/telemetry'):
                        _assert_def(ev.payload, 'telemetry')
                        pkt_ts = parse_utc(ev.payload['timestamp'])
                        # Must NEVER exceed wall publish clock (zero CLOCK_SKEW_FUTURE).
                        self.assertLessEqual(pkt_ts, wall)
                        self.assertTrue(ev.payload['boot_id'].startswith('RPL_150000_'))
                        self.assertLessEqual(len(ev.payload['boot_id']), 64)

        with self.assertRaises(ValueError):
            prepare_replay_stream(base, speed=-1.0)
        with self.assertRaises(ValueError):
            prepare_replay_stream(base, max_gap_s=-0.5)

    def test_loaders_file_export_ml_replay_fixture_and_sqlite_db(self) -> None:
        # 1. Seed SQLite DB with N01 + N02 synced readings & 1 unsynced packet.
        n01_rows = build_builtin_scenario('spike', node_id='N01')[:6]
        n02_rows = build_builtin_scenario('spike', room_id='R02', node_id='N02')[:4]
        unsynced = {
            **n01_rows[0],
            'seq': 999,
            'timestamp': None,
            'scd40_sample_at': None,
            'time_synced': False,
        }
        for pkt in (*n01_rows, *n02_rows, unsynced):
            res = ingest_telemetry(self.db, self.settings, pkt, received_at='2026-11-26T01:05:00.000Z')
            self.assertIn(res.status, ('inserted', 'unsynced'))

        # 2. Load from SQLite DB with node & time filter -> excludes unsynced, strips received_at.
        loaded_db = load_readings_from_db(
            self.db_path,
            home_id='H01',
            node_id='N01',
            from_ts=n01_rows[1]['timestamp'],
            to_ts=n01_rows[5]['timestamp'],
        )
        self.assertEqual(len(loaded_db), 4)
        self.assertTrue(all(r['node_id'] == 'N01' and 'received_at' not in r for r in loaded_db))

        # 3. Export via export_dataset.py (adds received_at) -> load_readings_from_file strips received_at cleanly!
        exp_dir = self.tmp_dir / 'exported'
        export_dataset(self.db, exp_dir, dataset_version='v-test')
        loaded_export = load_readings_from_file(exp_dir / 'readings.jsonl')
        self.assertEqual(len(loaded_export), 10)
        self.assertTrue(all('received_at' not in r for r in loaded_export))

        # 4. Load ml/replay.py JSONL output + filter_node + remap to H01/R01/N01.
        ml_jsonl = self.tmp_dir / 'ml_replay.jsonl'
        ml_jsonl.write_text(
            '\n'.join(json.dumps(r) for r in replay_readings()) + '\n',
            encoding='utf-8',
        )
        loaded_ml = load_readings_from_file(ml_jsonl)
        self.assertEqual(len(loaded_ml), 312)
        remapped = prepare_replay_stream(
            loaded_ml,
            speed=0.0,
            filter_node='demo-spike',
            remap_home='H01',
            remap_room='R01',
            remap_node='N01',
            include_status=False,
        )
        self.assertEqual(len(remapped), 132)
        self.assertTrue(all(e.topic == 'iot/v1/H01/N01/telemetry' for e in remapped))

        # 5. Load shared fixture dict (contracts/fixtures/telemetry.json): skips status_online/status_lwt cleanly.
        loaded_fx = load_readings_from_file(TEL_FIXTURE_PATH)
        self.assertEqual(len(loaded_fx), 5)

        # 6. Export anonymized JSONL & CLI dry-run smoke test.
        backup_path = self.tmp_dir / 'backup.jsonl'
        written = export_anonymized_jsonl(remapped, backup_path)
        self.assertEqual(written, 132)
        reloaded = load_readings_from_file(backup_path)
        self.assertEqual(len(reloaded), 132)
        for pkt in reloaded:
            _assert_def(pkt, 'telemetry')

        rc = main([
            '--from-db', str(self.db_path),
            '--node', 'N01',
            '--speed', '5',
            '--keep-timestamps',
            '--export-jsonl', str(self.tmp_dir / 'cli_backup.jsonl'),
            '--dry-run',
        ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(load_readings_from_file(self.tmp_dir / 'cli_backup.jsonl')), 6)

    def test_publish_replay_and_end_to_end_ingest_with_lwt(self) -> None:
        now = datetime(2026, 12, 4, 16, 0, 0, tzinfo=UTC)
        readings = build_builtin_scenario('occupied_room')
        events = prepare_replay_stream(
            readings,
            speed=5.0,
            shift_timestamps=True,
            now_utc=now,
            send_lwt=True,
        )

        # 1. Verify publish_replay with fake MQTT client + sleep accounting + Ctrl+C graceful stop.
        clients: list[_FakeMqttClient] = []
        sleeps: list[float] = []
        publish_clock = SimpleNamespace(now=0.0)

        def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            publish_clock.now += seconds

        def factory(cid: str) -> _FakeMqttClient:
            c = _FakeMqttClient(cid)
            clients.append(c)
            return c

        sent = publish_replay(
            events,
            host='127.0.0.1',
            port=1883,
            username='u',
            password='p',
            client_factory=factory,
            sleep_fn=sleep,
            clock_fn=lambda: publish_clock.now,
        )
        self.assertEqual(sent, len(events))
        self.assertEqual(clients[0].auth, ('u', 'p'))
        self.assertEqual(clients[0].connected, ('127.0.0.1', 1883, 30))
        self.assertEqual((clients[0].loop_started, clients[0].loop_stopped, clients[0].disconnected), (1, 1, 1))
        self.assertTrue(all(qos == 1 for _, _, qos, _ in clients[0].published))
        self.assertAlmostEqual(sum(sleeps), 129.0 / 5.0, places=3)

        # Ctrl+C mid-stream still cleanly stops loop & disconnects.
        interrupted_client = _FakeMqttClient('c-int', fail_after=3)
        partial = publish_replay(
            events,
            host='127.0.0.1',
            port=1883,
            client_factory=lambda _cid: interrupted_client,
            sleep_fn=lambda _s: None,
        )
        self.assertEqual(partial, 3)
        self.assertEqual((interrupted_client.loop_stopped, interrupted_client.disconnected), (1, 1))

        # 2. End-to-end replay through MqttIngestBridge -> SQLite -> REST API (status online -> readings -> LWT offline).
        bridge = MqttIngestBridge(self.db, self.settings)
        wall = now
        clock_holder = SimpleNamespace(now=now)
        app = create_app(self.settings, self.db, clock=lambda: clock_holder.now)
        hdr = {'Authorization': 'Bearer tok-u'}

        with TestClient(app) as client:
            for ev in events[:-1]:
                wall += timedelta(seconds=ev.delay_before_s)
                clock_holder.now = wall
                res = bridge.handle_message(
                    ev.topic,
                    json.dumps(ev.payload),
                    retained=ev.retain,
                    received_at=format_utc(wall),
                )
                self.assertEqual(res.status, 'inserted', f'Rejected {ev.topic}: {res.reason}')

            st_online = client.get('/api/v1/nodes/N01/status', headers=hdr).json()
            self.assertTrue(st_online['online'])
            self.assertEqual(st_online['missing_packets'], 0)
            rd_list = client.get('/api/v1/readings?home_id=H01&node_id=N01&limit=200', headers=hdr).json()
            self.assertEqual(len(rd_list['items']), 130)

            # Final LWT message marks node offline cleanly.
            lwt = events[-1]
            bridge.handle_message(
                lwt.topic,
                json.dumps(lwt.payload),
                retained=lwt.retain,
                received_at=format_utc(wall + timedelta(seconds=1)),
            )
            st_offline = client.get('/api/v1/nodes/N01/status', headers=hdr).json()
            self.assertFalse(st_offline['online'])

    def test_publish_schedule_compensates_mqtt_ack_time_across_full_demo(self) -> None:
        clock = SimpleNamespace(now=0.0)
        published_at = []

        class SlowAck(_FakePublishInfo):
            def wait_for_publish(self, timeout=None):
                super().wait_for_publish(timeout)
                clock.now += 0.02

        class SlowClient(_FakeMqttClient):
            def publish(self, topic, payload, qos=0, retain=False):
                published_at.append((topic, clock.now))
                super().publish(topic, payload, qos, retain)
                return SlowAck()

        def sleep(seconds):
            self.assertGreater(seconds, 0)
            clock.now += seconds

        stream = prepare_replay_stream(build_builtin_scenario('pilot_demo'), speed=1, send_lwt=True)
        sent = publish_replay(stream, host='127.0.0.1', port=1883,
                              client_factory=SlowClient, sleep_fn=sleep, clock_fn=lambda: clock.now)
        self.assertEqual(sent, 292)
        telemetry_times = [t for topic, t in published_at if topic.endswith('/telemetry')]
        self.assertAlmostEqual(telemetry_times[0], 0.02)  # initial online status acknowledgement
        for seq, published in enumerate(telemetry_times[1:], start=1):
            self.assertAlmostEqual(published, seq)
        self.assertLess(clock.now, 289.1)  # MQTT acknowledgements did not add cumulative drift

    def test_pilot_demo_has_two_separate_varying_events_and_fresh_scd_cadence(self) -> None:
        readings = build_builtin_scenario('pilot_demo')
        self.assertEqual(readings, build_builtin_scenario('pilot_demo'))
        detector = PM25Detector()
        detected = []
        for seq, pkt in enumerate(readings):
            self.assertEqual(pkt['seq'], seq)
            self.assertEqual(pkt['uptime_ms'], seq * 1000)
            self.assertEqual(parse_utc(pkt['timestamp']) - parse_utc(readings[0]['timestamp']),
                             timedelta(seconds=seq))
            sample_sec = (seq // 5) * 5
            self.assertEqual(pkt['scd40_sample_at'], readings[sample_sec]['timestamp'])
            self.assertEqual([pkt[k] for k in ('co2', 'temperature', 'humidity')],
                             [readings[sample_sec][k] for k in ('co2', 'temperature', 'humidity')])
            event = detector.process(pkt)
            if event is not None:
                detected.append(event)
        self.assertEqual([e.status for e in detected], ['ongoing', 'closed'] * 2)
        self.assertEqual([e.trigger for e in detected[::2]], ['pm25', 'pm25'])
        for closed, opened in zip(detected[1::2], detected[2::2]):
            self.assertLess(closed.end_at, opened.start_at)
        for seq in (0, 140, 145, 285, 289):
            self.assertAlmostEqual(readings[seq]['pm25'], 25.0, delta=1.8)
            self.assertAlmostEqual(readings[seq]['co2'], 700.0, delta=6.1)
        for start, end in ((0, 40), (75, 110), (145, 185), (220, 255)):
            # Both background and activity change, including fresh SCD40 samples.
            for field in ('pm25', 'pm10', 'voc_raw', 'co2', 'temperature', 'humidity'):
                self.assertGreater(len({r[field] for r in readings[start:end:5]}), 2, field)

    @unittest.skipUnless(os.environ.get('ML_DEMO_TEST_MODEL'), 'Set ML_DEMO_TEST_MODEL to verify local RF artifact')
    def test_pilot_demo_real_rf_accepts_incense_and_reviews_only_ambiguous_event(self) -> None:
        pipeline = resolve_ml_pipeline('model', model_path=os.environ['ML_DEMO_TEST_MODEL'])
        calls = []

        def reviewer(payload):
            calls.append(payload)
            return mock_review(payload)

        orch = RealtimeMlOrchestrator(self.db, self.settings, pipeline=pipeline, llm_reviewer=reviewer)
        bridge = MqttIngestBridge(self.db, self.settings, on_reading=orch.process_reading)
        now = datetime(2026, 12, 15, 3, tzinfo=UTC)
        events = prepare_replay_stream(build_builtin_scenario('pilot_demo'), speed=1, now_utc=now, send_lwt=True)
        self.assertEqual(len(events), 292)
        self.assertEqual(sum(ev.delay_before_s for ev in events), 289)
        wall = now
        for ev in events:
            wall += timedelta(seconds=ev.delay_before_s)
            result = bridge.handle_message(ev.topic, json.dumps(ev.payload), retained=ev.retain,
                                           received_at=format_utc(wall))
            self.assertEqual(result.status, 'inserted', result.reason)

        with TestClient(create_app(self.settings, self.db)) as client:
            headers = {'Authorization': 'Bearer tok-u'}
            listed = client.get('/api/v1/events?home_id=H01&limit=10', headers=headers).json()['items']
            self.assertEqual(len(listed), 2)
            ordered = list(reversed(listed))
            for index, item in enumerate(ordered):
                detail = client.get('/api/v1/events/' + item['event_id'], headers=headers).json()
                _assert_def(detail, 'event')
                self.assertEqual(detail['status'], 'closed')
                rf = [p for p in detail['predictions'] if p['method'] == 'rf']
                llm = [p for p in detail['predictions'] if p['method'] == 'llm']
                self.assertEqual([p['window_s'] for p in rf], [30, 60, None])
                if index == 0:
                    self.assertEqual([p['source_label'] for p in rf], ['incense'] * 3)
                    self.assertTrue(all(p['decision_status'] == 'accepted' for p in rf))
                    self.assertTrue(all(p['confidence'] >= 0.7 for p in rf))
                    self.assertEqual(llm, [])
                else:
                    self.assertTrue(all(p['decision_status'] == 'uncertain' for p in rf))
                    self.assertTrue(all(p['confidence'] is not None for p in rf))
                    self.assertEqual(len(llm), 3)
                    self.assertTrue(all(p['follow_up_question'] for p in llm))
                    self.assertEqual({p['review_of_prediction_id'] for p in llm},
                                     {p['prediction_id'] for p in rf})
                    self.assertEqual({c['features']['as_of'] for c in calls}, {p['as_of'] for p in rf})
            self.assertEqual(len(calls), 3)

    def test_legacy_pilot_triggers_three_events_real_ml_llm_review_and_weekly_report(self) -> None:
        real_pipeline = resolve_ml_pipeline('rule')
        self.assertIsNotNone(real_pipeline)
        assert real_pipeline is not None

        llm_calls: list[dict[str, Any]] = []

        def tracked_reviewer(payload: dict[str, Any]) -> dict[str, Any]:
            llm_calls.append(payload)
            return mock_review(payload)

        orch = RealtimeMlOrchestrator(
            self.db,
            self.settings,
            pipeline=real_pipeline,
            llm_reviewer=tracked_reviewer,
        )
        bridge = MqttIngestBridge(self.db, self.settings, on_reading=orch.process_reading)
        now = datetime(2026, 12, 10, 1, 0, 0, tzinfo=UTC)
        events = prepare_replay_stream(
            build_builtin_scenario('pilot_demo_legacy'),
            speed=1.0,
            shift_timestamps=True,
            now_utc=now,
            send_lwt=False,
        )
        wall = now
        for ev in events:
            wall += timedelta(seconds=ev.delay_before_s)
            res = bridge.handle_message(
                ev.topic,
                json.dumps(ev.payload),
                retained=ev.retain,
                received_at=format_utc(wall),
            )
            self.assertEqual(res.status, 'inserted', f'Rejected {ev.topic}: {res.reason}')

        app = create_app(self.settings, self.db, llm_reviewer=tracked_reviewer)
        hdr = {'Authorization': 'Bearer tok-u'}
        with TestClient(app) as client:
            listed = client.get('/api/v1/events?home_id=H01&limit=10', headers=hdr).json()['items']
            self.assertEqual(len(listed), 3)
            # Chronological order (API returns newest first).
            ordered = list(reversed(listed))
            ml_final_labels: list[str] = []
            llm_questions: list[str | None] = []
            for summary in ordered:
                detail = client.get(f"/api/v1/events/{summary['event_id']}", headers=hdr).json()
                _assert_def(detail, 'event')
                self.assertEqual(detail['status'], 'closed')
                ml_preds = [p for p in detail['predictions'] if p['method'] == 'rule']
                llm_preds = [p for p in detail['predictions'] if p['method'] == 'llm']
                self.assertGreaterEqual(len(ml_preds), 2)
                self.assertEqual(len(llm_preds), len(ml_preds))
                ml_final_labels.append(ml_preds[-1]['source_label'])
                llm_questions.append(llm_preds[-1]['follow_up_question'])

            self.assertEqual(ml_final_labels, ['occupied_room', 'frying', 'unknown'])
            self.assertEqual(
                llm_questions,
                [
                    'Lúc đó có bao nhiêu người trong phòng?',
                    'Lúc đó có ai đang chiên xào không?',
                    'Lúc đó trong phòng đang có hoạt động gì?',
                ],
            )
            self.assertEqual(len(llm_calls), 7)

            # Weekly report + R1 recommender covers all 3 detected source labels!
            reports = calculate_weekly_reports(
                self.db,
                home_id='H01',
                week_start='2026-12-07',
                room_id='R01',
                recommender=resolve_weekly_recommender(),
            )
            by_label = {item.source_label: item for item in reports[0].by_source}
            self.assertEqual(set(by_label), {'occupied_room', 'frying', 'unknown'})
            self.assertTrue(len(reports[0].recommendations) >= 2)


if __name__ == '__main__':
    unittest.main()

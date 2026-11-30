"""CLI helper publishing Contract v1 telemetry/status fixtures to a live Mosquitto broker.

Usage:
    python -m backend.scripts.mqtt_publish_fixtures
    python -m backend.scripts.mqtt_publish_fixtures --send-lwt
"""
from __future__ import annotations

import argparse
import copy
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

from backend.app.core.config import load_settings
from backend.app.core.db import format_utc, parse_utc

REPO_ROOT = Path(__file__).resolve().parents[2]
TELEMETRY_FIXTURE = REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json'


def build_fixture_messages(
    fixtures: dict[str, Any],
    *,
    now_utc: datetime | None = None,
    shift_timestamps: bool = True,
    send_lwt: bool = False,
    boot_prefix: str | None = None,
) -> list[tuple[str, dict[str, Any], bool]]:
    """Build ordered (topic, payload, retain) messages for Integration Scenarios 1 & 2."""
    ref_base = parse_utc(fixtures['reboot']['timestamp'])
    current = now_utc or datetime.now(timezone.utc)
    target_now = current - timedelta(seconds=1)
    delta = target_now - ref_base

    resolved_prefix = boot_prefix
    if resolved_prefix is None and shift_timestamps:
        resolved_prefix = f"LIVE_{current.strftime('%H%M%S')}"

    def _map_boot(raw_boot: str) -> str:
        return f'{resolved_prefix}_{raw_boot}' if resolved_prefix else raw_boot

    def _adjust(raw: dict[str, Any]) -> dict[str, Any]:
        item = copy.deepcopy(raw)
        if 'boot_id' in item:
            item['boot_id'] = _map_boot(item['boot_id'])
        if not shift_timestamps:
            return item
        for key in ('timestamp', 'scd40_sample_at'):
            val = item.get(key)
            if isinstance(val, str):
                item[key] = format_utc(parse_utc(val) + delta)
        return item

    tel_topic = f"iot/v1/{fixtures['valid']['home_id']}/{fixtures['valid']['node_id']}/telemetry"
    st_topic = f"iot/v1/{fixtures['status_online']['home_id']}/{fixtures['status_online']['node_id']}/status"

    valid_pkt = _adjust(fixtures['valid'])
    reboot_pkt = _adjust(fixtures['reboot'])
    status_online = _adjust(fixtures['status_online'])
    messages: list[tuple[str, dict[str, Any], bool]] = [
        (st_topic, status_online, True),
        (tel_topic, valid_pkt, False),
        (tel_topic, copy.deepcopy(valid_pkt), False),  # Duplicate QoS 1 test
        (tel_topic, _adjust(fixtures['sensor_unavailable']), False),
        (tel_topic, _adjust(fixtures['unsynced']), False),
        (tel_topic, reboot_pkt, False),
    ]
    if send_lwt:
        lwt_pkt = copy.deepcopy(fixtures['status_lwt'])
        lwt_pkt['boot_id'] = reboot_pkt['boot_id']
        messages.append((st_topic, lwt_pkt, True))
    return messages


def publish_messages(
    messages: list[tuple[str, dict[str, Any], bool]],
    *,
    host: str,
    port: int,
    username: str = '',
    password: str = '',
    delay_s: float = 0.15,
) -> None:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='btl-iot-fixture-pub')
    if username:
        client.username_pw_set(username, password or None)
    client.connect(host, port, keepalive=30)
    client.loop_start()
    try:
        for idx, (topic, payload, retain) in enumerate(messages, start=1):
            raw = json.dumps(payload, separators=(',', ':'), ensure_ascii=False)
            info = client.publish(topic, raw, qos=1, retain=retain)
            info.wait_for_publish(timeout=5.0)
            print(f'[{idx}/{len(messages)}] Published topic={topic} retain={retain}')
            if delay_s > 0:
                time.sleep(delay_s)
    finally:
        client.loop_stop()
        client.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(description='Publish Contract v1 fixtures to Mosquitto MQTT.')
    parser.add_argument('--host', default=None, help='MQTT broker host (defaults to MQTT_HOST)')
    parser.add_argument('--port', type=int, default=None, help='MQTT broker port (defaults to MQTT_PORT)')
    parser.add_argument('--keep-fixture-timestamps', action='store_true', help='Keep original 2026-11-26 timestamps')
    parser.add_argument('--send-lwt', action='store_true', help='Also publish final LWT offline status')
    parser.add_argument('--delay', type=float, default=0.15, help='Delay between published packets (seconds)')
    args = parser.parse_args()

    settings = load_settings()
    fixtures = json.loads(TELEMETRY_FIXTURE.read_text(encoding='utf-8'))
    messages = build_fixture_messages(
        fixtures,
        shift_timestamps=not args.keep_fixture_timestamps,
        send_lwt=args.send_lwt,
    )
    publish_messages(
        messages,
        host=args.host or settings.mqtt_host,
        port=args.port or settings.mqtt_port,
        username=settings.mqtt_username,
        password=settings.mqtt_password,
        delay_s=args.delay,
    )


if __name__ == '__main__':
    main()

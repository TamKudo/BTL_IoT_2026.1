"""Bench bridge: read sensor-node Serial lines on stdin and publish real samples.

The laptop supplies UTC while ESP32 Wi-Fi is not configured. This is a temporary
MQTT-to-SQLite integration check, not a test of ESP32 Wi-Fi or MQTT code.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

SDS = re.compile(r'^SDS011 PM2\.5=(\d+(?:\.\d+)?) PM10=(\d+(?:\.\d+)?) ug/m3$')
SCD = re.compile(r'^SCD40 CO2=(\d+) ppm T=(-?\d+(?:\.\d+)?) C RH=(\d+(?:\.\d+)?) %$')


def parse_sensor_line(line: str) -> tuple[int | None, str, tuple[float, ...]] | None:
    timestamp_ms = None
    if line.startswith('@') and '\t' in line:
        raw_ms, line = line.split('\t', 1)
        timestamp_ms = int(raw_ms[1:])
    sds = SDS.fullmatch(line.strip())
    if sds:
        return timestamp_ms, 'sds', (float(sds[1]), float(sds[2]))
    scd = SCD.fullmatch(line.strip())
    if scd:
        return timestamp_ms, 'scd', (float(scd[1]), float(scd[2]), float(scd[3]))
    return None


def make_payload(
    *, boot_id: str, seq: int, uptime_ms: int, pm: tuple[float, float],
    scd: tuple[float, float, float], timestamp: str,
) -> dict:
    return {
        'schema_version': '1.0',
        'home_id': 'H01', 'room_id': 'R01', 'node_id': 'N01',
        'boot_id': boot_id, 'seq': seq, 'uptime_ms': uptime_ms,
        'timestamp': timestamp, 'time_synced': True,
        'pm1': None, 'pm25': pm[0], 'pm10': pm[1],
        'particles_gt_03': None, 'particles_gt_05': None,
        'particles_gt_10': None, 'particles_gt_25': None,
        'particles_gt_50': None, 'particles_gt_100': None,
        'voc_raw': None, 'nox_raw': None,
        'co2': scd[0], 'temperature': scd[1], 'humidity': scd[2],
        'scd40_sample_at': timestamp,
        'sensor_flags': {'pms5003': 'ok', 'sgp41': 'error', 'scd40': 'ok'},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=1883)
    parser.add_argument('--count', type=int, default=3)
    args = parser.parse_args()
    if args.count < 1:
        parser.error('--count must be at least 1')

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect(args.host, args.port, 30)
    client.loop_start()
    boot_id = 'B' + uuid.uuid4().hex[:12]
    started = time.monotonic()
    latest_pm: tuple[float, float] | None = None
    pm_at = 0
    seq = 0
    try:
        for line in sys.stdin:
            parsed = parse_sensor_line(line)
            if parsed is None:
                continue
            timestamp_ms, kind, values = parsed
            if timestamp_ms is None:
                raise RuntimeError('Serial input must include --epoch-ms timestamps')
            if kind == 'sds':
                latest_pm = values  # type: ignore[assignment]
                pm_at = timestamp_ms
                continue
            if latest_pm is None or timestamp_ms - pm_at > 5000:
                continue
            timestamp = datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc).strftime(
                '%Y-%m-%dT%H:%M:%S.%f'
            )[:23] + 'Z'
            payload = make_payload(
                boot_id=boot_id, seq=seq,
                uptime_ms=int((time.monotonic() - started) * 1000),
                pm=latest_pm, scd=values, timestamp=timestamp,
            )
            info = client.publish(
                'iot/v1/H01/N01/telemetry',
                json.dumps(payload, separators=(',', ':')), qos=1, retain=False,
            )
            info.wait_for_publish(timeout=5)
            if not info.is_published():
                raise RuntimeError('MQTT PUBACK not received')
            print(f"published boot={boot_id} seq={seq} pm25={latest_pm[0]} co2={values[0]}", flush=True)
            seq += 1
            if seq >= args.count:
                break
    finally:
        client.loop_stop()
        client.disconnect()
    if seq != args.count:
        raise RuntimeError(f'Only {seq}/{args.count} paired sensor samples received')


if __name__ == '__main__':
    main()

"""Forward real SCD40 serial readings to the backend v1 MQTT contract.

For a USB-connected bench test only: the laptop supplies UTC timestamps.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import uuid
from datetime import datetime, timezone

import paho.mqtt.client as mqtt
import serial


READING = re.compile(
    r'^CO2: (\d+) ppm \| Temperature: (-?\d+(?:\.\d+)?) C '
    r'\| Humidity: (\d+(?:\.\d+)?) %$'
)


def payload_from_line(line: str, *, boot_id: str, seq: int, uptime_ms: int) -> dict | None:
    match = READING.fullmatch(line.strip())
    if not match:
        return None
    timestamp = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:23] + 'Z'
    co2, temperature, humidity = match.groups()
    return {
        'schema_version': '1.0',
        'home_id': 'H01', 'room_id': 'R01', 'node_id': 'N01',
        'boot_id': boot_id, 'seq': seq, 'uptime_ms': uptime_ms,
        'timestamp': timestamp, 'time_synced': True,
        'pm1': None, 'pm25': None, 'pm10': None,
        'particles_gt_03': None, 'particles_gt_05': None, 'particles_gt_10': None,
        'particles_gt_25': None, 'particles_gt_50': None, 'particles_gt_100': None,
        'voc_raw': None, 'nox_raw': None,
        'co2': int(co2), 'temperature': float(temperature), 'humidity': float(humidity),
        'scd40_sample_at': timestamp,
        'sensor_flags': {'pms5003': 'error', 'sgp41': 'error', 'scd40': 'ok'},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='COM5')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--mqtt-port', type=int, default=1883)
    parser.add_argument('--count', type=int, default=0, help='Number of samples; 0 streams continuously')
    args = parser.parse_args()
    boot_id = 'B' + uuid.uuid4().hex[:12]
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.connect(args.host, args.mqtt_port, 30)
    client.loop_start()
    started = time.monotonic()
    try:
        with serial.Serial(args.port, 115200, timeout=2) as device:
            seq = 0
            while args.count == 0 or seq < args.count:
                line = device.readline().decode('utf-8', errors='replace').strip()
                if not line:
                    continue
                reading = payload_from_line(
                    line, boot_id=boot_id, seq=seq,
                    uptime_ms=int((time.monotonic() - started) * 1000),
                )
                if reading is None:
                    print(line, flush=True)
                    continue
                info = client.publish(
                    'iot/v1/H01/N01/telemetry',
                    json.dumps(reading, separators=(',', ':')),
                    qos=1, retain=False,
                )
                info.wait_for_publish(timeout=10)
                if not info.is_published():
                    raise RuntimeError('MQTT PUBACK not received')
                print(f"sent seq={seq} co2={reading['co2']} timestamp={reading['timestamp']}", flush=True)
                seq += 1
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == '__main__':
    main()

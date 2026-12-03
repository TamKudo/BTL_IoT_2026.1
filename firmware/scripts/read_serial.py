"""Read a short ESP32 serial diagnostic without leaving the port open."""

import sys
import time

import serial


port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
duration = int(sys.argv[2]) if len(sys.argv) > 2 else 25
epoch_ms = '--epoch-ms' in sys.argv[3:]
with serial.Serial(port, 115200, timeout=1) as connection:
    deadline = time.monotonic() + duration
    while time.monotonic() < deadline:
        line = connection.readline()
        if line:
            prefix = f'@{time.time_ns() // 1_000_000}\t' if epoch_ms else ''
            print(prefix + line.decode(errors="replace").strip(), flush=True)

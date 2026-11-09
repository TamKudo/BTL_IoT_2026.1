"""Deterministic synthetic event; sends 100 samples, with no hardware needed."""
import json
import time
import urllib.request
import uuid

boot = uuid.uuid4().hex
start = time.time() - 100
for i in range(100):
    p = dict(schema=1, home_id='demo', node_id='node01', room_id='kitchen',
             boot_id=boot, seq=i, ts=start+i, ntp_synced=True,
             pm25=80 if 30 <= i < 60 else 5, pms_valid=True)
    req = urllib.request.Request('http://127.0.0.1:8000/telemetry',
        data=json.dumps(p).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req) as response:
        response.read()
print('Sent 100 synthetic samples. Inspect http://127.0.0.1:8000/events')

import json
import os
import paho.mqtt.client as mqtt
from server import Store

store = Store(os.getenv('DB_PATH', 'indoor.db'))


def connected(client, userdata, flags, reason, properties):
    if reason == 0:
        client.subscribe('indoor/+/+/telemetry', qos=1)


def message(client, userdata, msg):
    try:
        p = json.loads(msg.payload)
        parts = msg.topic.split('/')
        if parts[1:3] != [p['home_id'], p['node_id']]:
            raise ValueError('topic identity mismatch')
        store.ingest(p)
    except (ValueError, KeyError, TypeError) as e:
        print('Rejected telemetry:', str(e), flush=True)


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = connected
client.on_message = message
client.connect(os.getenv('MQTT_HOST', 'localhost'), int(os.getenv('MQTT_PORT', '1883')), 60)
client.loop_forever()

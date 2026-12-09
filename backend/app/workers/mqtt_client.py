"""MQTT v1 subscriber connecting Mosquitto to Backend ingest & ML callback (Contract 2.1)."""
from __future__ import annotations

import json
import signal
import threading
import time
from collections.abc import Callable
from typing import Any

import paho.mqtt.client as mqtt

from backend.app.core.config import Settings, load_settings
from backend.app.core.db import Database
from backend.app.core.logging_utils import get_logger, log_quarantine, setup_logging
from backend.app.schemas import ReadingOut
from backend.app.services.ingest import IngestResult, ingest_status, ingest_telemetry

logger = get_logger('mqtt_worker')

TELEMETRY_SUB_TOPIC = 'iot/v1/+/+/telemetry'
STATUS_SUB_TOPIC = 'iot/v1/+/+/status'
VALID_CHANNELS = frozenset({'telemetry', 'status'})
MAX_MQTT_PAYLOAD_BYTES = 65_536


def parse_v1_topic(topic: str) -> tuple[str, str, str] | None:
    """Parse iot/v1/{home_id}/{node_id}/{telemetry|status} or return None if invalid."""
    parts = topic.split('/')
    if len(parts) != 5 or parts[0] != 'iot' or parts[1] != 'v1':
        return None
    home_id, node_id, channel = parts[2], parts[3], parts[4]
    if not home_id or not node_id or channel not in VALID_CHANNELS:
        return None
    return home_id, node_id, channel


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f'Non-finite JSON constant not allowed: {token}')


def _decode_json_object(raw: bytes | bytearray | str) -> dict[str, Any]:
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_MQTT_PAYLOAD_BYTES:
            raise ValueError(f'Payload exceeds {MAX_MQTT_PAYLOAD_BYTES} bytes')
        text = raw.decode('utf-8')
    else:
        if len(raw.encode('utf-8')) > MAX_MQTT_PAYLOAD_BYTES:
            raise ValueError(f'Payload exceeds {MAX_MQTT_PAYLOAD_BYTES} bytes')
        text = raw
    parsed = json.loads(text, parse_constant=_reject_json_constant)
    if not isinstance(parsed, dict):
        raise TypeError('MQTT JSON payload must be an object')
    return parsed


def _is_mqtt_failure(reason_code: Any) -> bool:
    if hasattr(reason_code, 'is_failure'):
        return bool(reason_code.is_failure)
    return reason_code != 0


class MqttIngestBridge:
    """Pure MQTT message dispatcher (network-free) feeding ingest services and ML callback."""

    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        on_reading: Callable[[ReadingOut], None] | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._on_reading = on_reading
        self._ml_lock = threading.Lock()
        self._last_ml_ts: dict[str, str] = {}

    def _quarantine(self, reason: str, detail: str, payload: Any, topic: str) -> IngestResult:
        log_quarantine(
            self._settings.quarantine_log_path,
            reason=reason,
            detail=detail,
            payload=payload,
            source='mqtt',
            topic=topic,
        )
        logger.warning('MQTT message rejected topic=%s reason=%s detail=%s', topic, reason, detail)
        return IngestResult(status='rejected', reason=reason)

    def _dispatch_to_ml(self, reading: ReadingOut) -> None:
        """Forward strictly increasing synced readings per node to ML (Contract 2.3)."""
        if self._on_reading is None or reading.timestamp is None:
            return
        with self._ml_lock:
            prev_ts = self._last_ml_ts.get(reading.node_id)
            if prev_ts is not None and reading.timestamp <= prev_ts:
                logger.debug(
                    'Skipping late realtime reading for ML node=%s ts=%s <= %s',
                    reading.node_id,
                    reading.timestamp,
                    prev_ts,
                )
                return
            self._last_ml_ts[reading.node_id] = reading.timestamp
        try:
            self._on_reading(reading)
        except Exception:
            logger.exception('ML on_reading callback failed node=%s', reading.node_id)

    def handle_message(
        self,
        topic: str,
        payload: bytes | bytearray | str,
        *,
        retained: bool = False,
        received_at: str | None = None,
    ) -> IngestResult:
        parsed_topic = parse_v1_topic(topic)
        if parsed_topic is None:
            return self._quarantine('INVALID_TOPIC', f'Unsupported MQTT topic: {topic}', payload, topic)
        home_id, node_id, channel = parsed_topic

        try:
            data = _decode_json_object(payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
            return self._quarantine('INVALID_JSON', str(exc), payload, topic)

        if channel == 'status':
            return ingest_status(
                self._db,
                self._settings,
                data,
                topic_home_id=home_id,
                topic_node_id=node_id,
                retained=retained,
                received_at=received_at,
                source='mqtt',
                topic=topic,
            )

        return ingest_telemetry(
            self._db,
            self._settings,
            data,
            topic_home_id=home_id,
            topic_node_id=node_id,
            received_at=received_at,
            source='mqtt',
            topic=topic,
            on_reading=self._dispatch_to_ml,
        )


def _default_mqtt_client(client_id: str) -> mqtt.Client:
    # Keep subscriptions and queued QoS 1 readings while the worker reconnects.
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=False)


class MqttWorker:
    """Background paho-mqtt v2 subscriber with automatic reconnect and safe shutdown."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        *,
        on_reading: Callable[[ReadingOut], None] | None = None,
        client_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._settings = settings
        self.bridge = MqttIngestBridge(db, settings, on_reading=on_reading)
        factory = client_factory or _default_mqtt_client
        self._client = factory(settings.mqtt_client_id)
        if settings.mqtt_username:
            self._client.username_pw_set(settings.mqtt_username, settings.mqtt_password or None)
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._started = False

    def _on_connect(
        self,
        client: Any,
        _userdata: Any,
        _flags: Any,
        reason_code: Any,
        _properties: Any = None,
    ) -> None:
        if _is_mqtt_failure(reason_code):
            logger.error('MQTT broker rejected connection reason=%s', reason_code)
            return
        client.subscribe([(TELEMETRY_SUB_TOPIC, 1), (STATUS_SUB_TOPIC, 1)])
        logger.info(
            'MQTT connected host=%s port=%d subscribed=%s,%s',
            self._settings.mqtt_host,
            self._settings.mqtt_port,
            TELEMETRY_SUB_TOPIC,
            STATUS_SUB_TOPIC,
        )

    def _on_disconnect(
        self,
        _client: Any,
        _userdata: Any,
        _disconnect_flags: Any,
        reason_code: Any,
        _properties: Any = None,
    ) -> None:
        if _is_mqtt_failure(reason_code):
            logger.warning('MQTT disconnected unexpectedly reason=%s (auto-reconnecting)', reason_code)
        else:
            logger.info('MQTT disconnected cleanly')

    def _on_message(self, _client: Any, _userdata: Any, msg: Any) -> None:
        try:
            self.bridge.handle_message(msg.topic, msg.payload, retained=bool(msg.retain))
        except Exception:
            logger.exception('Unhandled MQTT message error topic=%s', getattr(msg, 'topic', '?'))

    def start(self) -> None:
        if self._started:
            return
        self._client.connect_async(
            self._settings.mqtt_host,
            self._settings.mqtt_port,
            keepalive=self._settings.mqtt_keepalive_s,
        )
        self._client.loop_start()
        self._started = True
        logger.info(
            'MQTT worker started target=%s:%d client_id=%s',
            self._settings.mqtt_host,
            self._settings.mqtt_port,
            self._settings.mqtt_client_id,
        )

    def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        try:
            self._client.disconnect()
        except (OSError, RuntimeError) as exc:
            logger.debug('MQTT disconnect ignored during shutdown: %s', exc)
        self._client.loop_stop()
        logger.info('MQTT worker stopped')


def main() -> None:
    """Run MQTT subscriber standalone (optional when not embedded inside FastAPI lifespan)."""
    settings = load_settings()
    setup_logging(settings.log_path, settings.log_level)
    db = Database(settings.db_path)
    db.init_schema()
    worker = MqttWorker(settings, db)
    stop_event = threading.Event()

    def _handle_stop(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, _handle_stop)

    worker.start()
    try:
        while not stop_event.is_set():
            time.sleep(0.5)
    finally:
        worker.stop()
        db.close()


if __name__ == '__main__':
    main()

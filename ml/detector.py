"""PM2.5 event detection on validated contract v1 readings (ML-03)."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from math import isfinite

from ml.readings import parse_timestamp

START_DELTA = 15
END_DELTA = 5
START_SAMPLES = 3
END_SAMPLES = 10
BASELINE_ALPHA = 0.02
MAX_VALID_GAP = timedelta(seconds=30)


def _utc_ms(timestamp: datetime) -> str:
    return timestamp.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def _usable_pm25(reading: Mapping) -> float | None:
    flags = reading.get('sensor_flags')
    pm25 = reading.get('pm25')
    if not isinstance(flags, Mapping) or flags.get('sds011') != 'ok':
        return None
    if type(pm25) not in (int, float) or pm25 < 0:
        return None
    try:
        value = float(pm25)
    except OverflowError:
        return None
    return value if isfinite(value) else None


@dataclass(frozen=True)
class DetectedEvent:
    home_id: str
    room_id: str
    node_id: str
    start_at: str
    detected_at: str
    baseline_pm25: float
    end_at: str | None = None

    @property
    def status(self) -> str:
        return 'ongoing' if self.end_at is None else 'closed'

    def create_payload(self) -> dict[str, str]:
        """Build the body for POST /internal/v1/events."""
        return {
            'home_id': self.home_id,
            'room_id': self.room_id,
            'node_id': self.node_id,
            'start_at': self.start_at,
            'detected_at': self.detected_at,
            'feature_version': 'features_v1',
        }

    def patch_payload(self) -> dict[str, str | None]:
        """Build the event update body before feature extraction is available."""
        return {'status': self.status, 'end_at': self.end_at, 'features': None}


@dataclass
class _PM25State:
    baseline: float
    last_valid_at: datetime
    pending_high: list[datetime] = field(default_factory=list)
    low_count: int = 0
    event: DetectedEvent | None = None

    def close(self, end_at: datetime) -> DetectedEvent | None:
        if self.event is None:
            return None
        closed = replace(self.event, end_at=_utc_ms(end_at))
        self.event = None
        self.low_count = 0
        return closed


class PM25Detector:
    """Consume readings in arrival order and emit only event opens/closes.

    The caller supplies v1 readings already deduplicated by ingest or ML-01.
    Keep one instance per stream and call process serially. State lives in memory.
    """

    def __init__(self) -> None:
        self._last_seen: dict[str, datetime] = {}
        self._states: dict[str, _PM25State] = {}

    def process(self, reading: Mapping) -> DetectedEvent | None:
        raw_timestamp = reading.get('timestamp')
        if raw_timestamp is None or reading.get('time_synced') is not True:
            return None
        timestamp = parse_timestamp(raw_timestamp)
        node_id = reading['node_id']
        last_seen = self._last_seen.get(node_id)
        if last_seen is not None and timestamp <= last_seen:
            return None
        self._last_seen[node_id] = timestamp

        pm25 = _usable_pm25(reading)
        if pm25 is None:
            return None
        state = self._states.get(node_id)
        if state is None or timestamp - state.last_valid_at > MAX_VALID_GAP:
            self._states[node_id] = _PM25State(pm25, timestamp)
            return state.close(state.last_valid_at) if state is not None else None

        state.last_valid_at = timestamp
        if state.event is not None:
            state.low_count = state.low_count + 1 if pm25 < state.baseline + END_DELTA else 0
            if state.low_count == END_SAMPLES:
                return state.close(timestamp)
            return None

        if pm25 <= state.baseline + START_DELTA:
            state.pending_high.clear()
            state.baseline = (1 - BASELINE_ALPHA) * state.baseline + BASELINE_ALPHA * pm25
            return None

        state.pending_high.append(timestamp)
        if len(state.pending_high) < START_SAMPLES:
            return None

        state.event = DetectedEvent(
            home_id=reading['home_id'],
            room_id=reading['room_id'],
            node_id=node_id,
            start_at=_utc_ms(state.pending_high[0]),
            detected_at=_utc_ms(timestamp),
            baseline_pm25=state.baseline,
        )
        state.pending_high.clear()
        return state.event

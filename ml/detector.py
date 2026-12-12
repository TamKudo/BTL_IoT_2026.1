"""PM2.5 and CO2 event detection on validated contract v1 readings (ML-03)."""

from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from statistics import median

from ml.readings import (
    Scd40Guard,
    format_timestamp,
    parse_timestamp,
    usable_measurement,
)

MAX_VALID_GAP = timedelta(seconds=30)
MAX_EVENT_DURATION = timedelta(minutes=30)  # provisional
# Turn on only after the firmware stops producing VOC jumps when the SCD40 fails.
VOC_TRIGGER_ENABLED = False


@dataclass(frozen=True)
class _Rule:
    field: str
    sign: int             # +1: event raises the signal, -1: event lowers it
    open_delta: float
    close_delta: float
    open_samples: int
    close_samples: int
    history: int          # samples kept for the median baseline (about 5 minutes)
    min_history: int      # samples needed before this signal may open an event


# Order matters: PM2.5 wins when several signals trigger on the same reading.
RULES = (
    _Rule('pm25', +1, 15, 5, 3, 10, history=300, min_history=30),
    # SCD40 gives a new sample about every 5 s.
    _Rule('co2', +1, 150, 75, 3, 3, history=60, min_history=6),
    _Rule('voc_raw', -1, 400, 130, 3, 10, history=300, min_history=30),
)


@dataclass(frozen=True)
class DetectedEvent:
    home_id: str
    room_id: str
    node_id: str
    start_at: str
    detected_at: str
    baseline_pm25: float
    end_at: str | None = None
    trigger: str = 'pm25'  # local only, not part of the API payloads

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
class _Channel:
    history: deque
    streak: list[datetime] = field(default_factory=list)
    last_valid_at: datetime | None = None
    last_sample: str | None = None


@dataclass
class _NodeState:
    channels: dict[str, _Channel] = field(default_factory=lambda: {
        rule.field: _Channel(deque(maxlen=rule.history)) for rule in RULES
    })
    last_at: datetime | None = None
    event: DetectedEvent | None = None
    baseline: float = 0.0   # frozen baseline of the triggering signal
    low_count: int = 0

    def close(self, end_at: datetime) -> DetectedEvent:
        closed = replace(self.event, end_at=format_timestamp(end_at))
        self.event = None
        self.low_count = 0
        for channel in self.channels.values():
            channel.streak.clear()
        return closed


class PM25Detector:
    """Consume readings in arrival order and emit only event opens/closes.

    The name is kept for existing callers; CO2 (and optionally VOC) can also
    open an event. Keep one instance per stream and call process serially.
    """

    def __init__(self) -> None:
        self._states: dict[str, _NodeState] = {}
        self._guard = Scd40Guard()

    def process(self, reading: Mapping) -> DetectedEvent | None:
        raw_timestamp = reading.get('timestamp')
        if raw_timestamp is None or reading.get('time_synced') is not True:
            return None
        now = parse_timestamp(raw_timestamp)
        node_id = reading['node_id']
        state = self._states.setdefault(node_id, _NodeState())
        if state.last_at is not None and now <= state.last_at:
            return None

        if state.last_at is not None and now - state.last_at > MAX_VALID_GAP:
            closed = state.close(state.last_at) if state.event else None
            state = self._states[node_id] = _NodeState()
            self._feed(state, self._guard.apply(reading), now)
            state.last_at = now
            return closed

        state.last_at = now
        return self._feed(state, self._guard.apply(reading), now)

    def _feed(self, state: _NodeState, reading: Mapping, now: datetime) -> DetectedEvent | None:
        fresh = {}
        for rule in RULES:
            if rule.field == 'voc_raw' and not VOC_TRIGGER_ENABLED:
                continue
            value = usable_measurement(reading, rule.field)
            if value is None:
                continue
            channel = state.channels[rule.field]
            if rule.field == 'co2':
                # Do not count one SCD40 sample several times.
                sample = reading.get('scd40_sample_at')
                if sample is None or sample == channel.last_sample:
                    continue
                channel.last_sample = sample
            if (state.event is None and channel.last_valid_at is not None
                    and now - channel.last_valid_at > MAX_VALID_GAP):
                # The sensor was away: relearn the baseline instead of using old values.
                channel.streak.clear()
                channel.history.clear()
            channel.last_valid_at = now
            fresh[rule.field] = value

        if state.event is not None:
            return self._update_event(state, fresh, now)

        opened = None
        for rule in RULES:
            if rule.field not in fresh:
                continue
            value = fresh[rule.field]
            channel = state.channels[rule.field]
            if len(channel.history) >= rule.min_history:
                baseline = median(channel.history)
                if rule.sign * (value - baseline) > rule.open_delta:
                    channel.streak.append(now)
                    if len(channel.streak) >= rule.open_samples and opened is None:
                        opened = (rule, channel.streak[0], baseline)
                    continue  # keep the baseline frozen during a streak
            channel.streak.clear()
            channel.history.append(value)

        if opened is None:
            return None
        rule, start, baseline = opened
        pm25_history = state.channels['pm25'].history
        if not pm25_history:
            return None
        state.baseline = baseline
        state.event = DetectedEvent(
            home_id=reading['home_id'],
            room_id=reading['room_id'],
            node_id=reading['node_id'],
            start_at=format_timestamp(start),
            detected_at=format_timestamp(now),
            baseline_pm25=float(median(pm25_history)),
            trigger=rule.field,
        )
        return state.event

    def _update_event(self, state: _NodeState, fresh: dict, now: datetime) -> DetectedEvent | None:
        rule = next(r for r in RULES if r.field == state.event.trigger)
        channel = state.channels[rule.field]

        if now - parse_timestamp(state.event.start_at) >= MAX_EVENT_DURATION:
            closed = state.close(now)
            for item in state.channels.values():
                item.history.clear()  # learn a new baseline
            return closed

        if rule.field not in fresh:
            # The triggering sensor disappeared: close at its last valid sample.
            if now - channel.last_valid_at > 2 * MAX_VALID_GAP:
                return state.close(max(channel.last_valid_at,
                                       parse_timestamp(state.event.detected_at)))
            return None

        low = rule.sign * (fresh[rule.field] - state.baseline) < rule.close_delta
        state.low_count = state.low_count + 1 if low else 0
        if state.low_count >= rule.close_samples:
            return state.close(now)
        return None
"""Built-in Contract v1 telemetry scenarios for replay_demo.py (M3B / M5 / M6).

Includes single-event scenarios ('frying', 'occupied_room', 'spike') plus
'pilot_demo': a 3-event sequence grounded on the real sensor baseline measured
in pilot-2026-12-09.db (pm25≈25.5, pm10≈37.5, voc_raw≈31670, co2≈720→1520,
T≈27.3°C, RH≈86.2%) designed to exercise real ML detection, rule classification,
LLM uncertain review (mock or OpenAI L3), Telegram Bot follow-up questions, and
multi-source weekly reports end-to-end.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from backend.app.core.db import format_utc
from backend.app.schemas import TelemetryPayload

BUILTIN_SCENARIOS = ('frying', 'occupied_room', 'spike', 'pilot_demo')
DEFAULT_BASE_UTC = datetime(2026, 11, 26, 1, 0, 0, tzinfo=UTC)


@dataclass(frozen=True)
class _ScenarioSpec:
    total_s: int
    spike_start: int
    spike_end: int
    base_pm: tuple[float, float]
    event_pm: tuple[float, float]
    base_voc: int | None
    event_voc: int | None
    base_scd: tuple[float, float, float] | None
    event_scd: tuple[float, float, float] | None


@dataclass(frozen=True)
class _PhaseWindow:
    start_s: int
    pm_end_s: int
    gas_end_s: int
    pm: tuple[float, float]
    voc: int
    scd: tuple[float, float, float]


_SCENARIO_SPECS: dict[str, _ScenarioSpec] = {
    # 15s baseline -> 125s frying spike (30/60/120s + final) -> 15s recovery.
    'frying': _ScenarioSpec(
        155, 15, 140, (10.0, 15.0), (78.0, 95.0), 25000, 25380, (580.0, 25.4, 55.0), (650.0, 27.2, 56.0),
    ),
    # 15s baseline -> 55s moderate PM2.5 + CO2 rise (30s + 60s + final) -> 15s recovery.
    'occupied_room': _ScenarioSpec(
        85, 15, 70, (10.0, 14.0), (32.0, 38.0), 25000, 25040, (600.0, 25.5, 57.0), (820.0, 26.0, 58.0),
    ),
    # Fast 40s smoke scenario: SDS011 spike while SGP40 & SCD40 report unavailable (null).
    'spike': _ScenarioSpec(
        40, 12, 27, (8.0, 13.0), (75.0, 92.0), None, None, None, None,
    ),
}

# Grounded on real pilot-2026-12-09.db baseline (15:59..16:07 UTC, N01/H01/R01):
# - Event 1 (15..74s): occupied_room (real CO2 peak 720->1520 ppm + moderate PM2.5 +20).
# - Event 2 (90..154s): frying (high PM2.5 +56.5, VOC +380, temp +1.8 C).
# - Event 3 (170..234s): unknown/ambiguous fine-smoke case (high PM2.5/PM10=0.94, mild VOC +160,
#   flat temp +0.2 C -> ML rule returns 'unknown'/'uncertain' -> LLM reviews & asks user).
_PILOT_DEMO_TOTAL_S = 250
_PILOT_BASE_PM = (25.5, 37.5)
_PILOT_BASE_VOC = 31670
_PILOT_BASE_SCD = (720.0, 27.3, 86.2)
_PILOT_PHASES: tuple[_PhaseWindow, ...] = (
    _PhaseWindow(15, 65, 75, (45.5, 56.0), 31710, (1520.0, 27.5, 87.2)),
    _PhaseWindow(90, 145, 155, (82.0, 98.0), 32050, (810.0, 29.1, 87.5)),
    _PhaseWindow(170, 225, 235, (74.0, 79.0), 31830, (740.0, 27.5, 86.0)),
)


def _build_validated_packet(
    *,
    home_id: str,
    room_id: str,
    node_id: str,
    boot_id: str,
    seq: int,
    ts: datetime,
    pm: tuple[float, float],
    voc_raw: int | None,
    scd: tuple[float, float, float] | None,
    scd_ts: datetime | None,
) -> dict[str, Any]:
    pkt = {
        'schema_version': '1.0',
        'home_id': home_id,
        'room_id': room_id,
        'node_id': node_id,
        'boot_id': boot_id,
        'seq': seq,
        'uptime_ms': seq * 1000,
        'timestamp': format_utc(ts),
        'pm25': pm[0],
        'pm10': pm[1],
        'voc_raw': voc_raw,
        'co2': scd[0] if scd is not None else None,
        'temperature': scd[1] if scd is not None else None,
        'humidity': scd[2] if scd is not None else None,
        'scd40_sample_at': format_utc(scd_ts) if (scd is not None and scd_ts is not None) else None,
        'time_synced': True,
        'sensor_flags': {
            'sds011': 'ok',
            'sgp40': 'ok' if voc_raw is not None else 'error',
            'scd40': 'ok' if scd is not None else 'error',
        },
    }
    return TelemetryPayload.model_validate(pkt).model_dump(mode='json')


def _build_pilot_demo(
    *,
    home_id: str,
    room_id: str,
    node_id: str,
    boot_id: str,
    base_utc: datetime,
) -> list[dict[str, Any]]:
    readings: list[dict[str, Any]] = []
    for seq in range(_PILOT_DEMO_TOTAL_S):
        ts = base_utc + timedelta(seconds=seq)
        scd_sec = (seq // 5) * 5
        pm = _PILOT_BASE_PM
        voc = _PILOT_BASE_VOC
        scd = _PILOT_BASE_SCD
        for phase in _PILOT_PHASES:
            if phase.start_s <= seq < phase.pm_end_s:
                pm = phase.pm
            if phase.start_s <= seq < phase.gas_end_s:
                voc = phase.voc
            if phase.start_s <= scd_sec < phase.gas_end_s:
                scd = phase.scd
        readings.append(
            _build_validated_packet(
                home_id=home_id,
                room_id=room_id,
                node_id=node_id,
                boot_id=boot_id,
                seq=seq,
                ts=ts,
                pm=pm,
                voc_raw=voc,
                scd=scd,
                scd_ts=base_utc + timedelta(seconds=scd_sec),
            )
        )
    return readings


def build_builtin_scenario(
    name: str,
    *,
    home_id: str = 'H01',
    room_id: str = 'R01',
    node_id: str = 'N01',
    boot_id: str = 'B001',
    base_utc: datetime = DEFAULT_BASE_UTC,
) -> list[dict[str, Any]]:
    """Generate a deterministic 1 Hz Contract v1 telemetry scenario for demo & fallback."""
    if name == 'pilot_demo':
        return _build_pilot_demo(
            home_id=home_id, room_id=room_id, node_id=node_id, boot_id=boot_id, base_utc=base_utc
        )
    spec = _SCENARIO_SPECS.get(name)
    if spec is None:
        raise ValueError(f'Kịch bản không hợp lệ: {name!r} (chọn trong {BUILTIN_SCENARIOS})')

    has_voc = spec.base_voc is not None and spec.event_voc is not None
    has_scd = spec.base_scd is not None and spec.event_scd is not None
    readings: list[dict[str, Any]] = []
    for seq in range(spec.total_s):
        ts = base_utc + timedelta(seconds=seq)
        scd_sec = (seq // 5) * 5
        in_event = spec.spike_start <= seq < spec.spike_end
        # Gas/thermal signals dissipate slower than PM2.5 settling so final snapshot retains source cues.
        gas_active = seq >= spec.spike_start
        scd_active = scd_sec >= spec.spike_start
        readings.append(
            _build_validated_packet(
                home_id=home_id,
                room_id=room_id,
                node_id=node_id,
                boot_id=boot_id,
                seq=seq,
                ts=ts,
                pm=spec.event_pm if in_event else spec.base_pm,
                voc_raw=(spec.event_voc if gas_active else spec.base_voc) if has_voc else None,
                scd=(spec.event_scd if scd_active else spec.base_scd) if has_scd else None,
                scd_ts=base_utc + timedelta(seconds=scd_sec) if has_scd else None,
            )
        )
    return readings

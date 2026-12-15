"""Built-in Contract v1 telemetry scenarios for replay_demo.py (M3B / M5 / M6).

Includes single-event scenarios and 'pilot_demo': two separate simulated events
curated for the synthetic v0.4 RF realtime v2 demo (incense, then an ambiguous
case), with continuously varying signals. This is not an accuracy test.
The earlier three-event pilot sequence remains available as 'pilot_demo_legacy'.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from backend.app.core.db import format_utc
from backend.app.schemas import TelemetryPayload

BUILTIN_SCENARIOS = ('frying', 'occupied_room', 'spike', 'pilot_demo', 'pilot_demo_legacy')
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
    ramp_s: int
    peak_end_s: int
    decay_end_s: int
    gas_end_s: int
    pm_delta: tuple[float, float]
    voc_delta: int
    scd_delta: tuple[float, float, float]


_SCENARIO_SPECS: dict[str, _ScenarioSpec] = {
    # 60s baseline -> 125s frying spike (30/60/120s + final) -> 15s recovery.
    'frying': _ScenarioSpec(
        200, 60, 185, (10.0, 15.0), (78.0, 95.0), 25000, 24620, (580.0, 25.4, 55.0), (650.0, 27.2, 56.0),
    ),
    # 60s baseline -> 55s moderate PM2.5 + CO2 rise (30s + 60s + final) -> 15s recovery.
    'occupied_room': _ScenarioSpec(
        130, 60, 115, (10.0, 14.0), (32.0, 38.0), 25000, 24960, (600.0, 25.5, 57.0), (820.0, 26.0, 58.0),
    ),
    # 60s baseline before a short spike with SGP40 & SCD40 unavailable.
    'spike': _ScenarioSpec(
        88, 60, 75, (8.0, 13.0), (75.0, 92.0), None, None, None, None,
    ),
}

# Grounded on real pilot-2026-12-09.db baseline (15:59..16:07 UTC, N01/H01/R01) with smooth
# ramp -> noisy plateau -> exponential decay curves:
# - Event 1 (15..73s): occupied_room (real CO2 peak 720->1520 ppm + moderate PM2.5 +21).
# - Event 2 (90..153s): frying (high PM2.5 +57, VOC -380, temp +1.8 C).
# - Event 3 (170..233s): unknown/ambiguous fine-smoke case (PM2.5/PM10≈0.93, mild VOC -160,
#   flat temp +0.2 C -> ML rule returns 'unknown'/'uncertain' -> LLM reviews & asks user).
_PILOT_DEMO_TOTAL_S = 250
_PILOT_BASE_PM = (25.5, 37.5)
_PILOT_BASE_VOC = 31670
_PILOT_BASE_SCD = (720.0, 27.3, 86.2)
_PILOT_PHASES: tuple[_PhaseWindow, ...] = (
    _PhaseWindow(15, 10, 55, 64, 75, (21.0, 20.5), 40, (800.0, 0.2, 1.0)),
    _PhaseWindow(90, 15, 138, 147, 157, (57.0, 61.0), -380, (90.0, 1.8, 1.3)),
    _PhaseWindow(170, 15, 218, 227, 237, (49.0, 42.0), -160, (20.0, 0.2, -0.2)),
)


def _pm_envelope(seq: int, phase: _PhaseWindow) -> float:
    """Smooth rise (crossing start threshold immediately) -> plateau -> exponential decay."""
    if seq < phase.start_s or seq >= phase.decay_end_s:
        return 0.0
    if seq < phase.start_s + phase.ramp_s:
        frac = (seq - phase.start_s) / max(1, phase.ramp_s)
        return 0.80 + 0.20 * math.sin(frac * math.pi / 2)
    if seq < phase.peak_end_s:
        return 1.0
    decay_frac = (seq - phase.peak_end_s) / max(1, phase.decay_end_s - phase.peak_end_s)
    return math.exp(-3.2 * decay_frac)


def _gas_envelope(sec: int, phase: _PhaseWindow) -> float:
    """Slower gas/thermal rise and gentler decay lingering until event close."""
    if sec < phase.start_s or sec >= phase.gas_end_s:
        return 0.0
    if sec < phase.start_s + phase.ramp_s:
        frac = (sec - phase.start_s) / max(1, phase.ramp_s)
        return 0.65 + 0.35 * frac
    if sec < phase.peak_end_s:
        return 1.0
    tail_frac = (sec - phase.peak_end_s) / max(1, phase.gas_end_s - phase.peak_end_s)
    return max(0.75, 1.0 - 0.25 * tail_frac)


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
        # Small deterministic micro-jitter matching real SDS011/SGP40/SCD40 sensor noise.
        pm_j = 0.25 * math.sin(seq * 0.7)
        voc_j = round(6 * math.sin(seq * 0.45))
        scd_j = 2.5 * math.sin(scd_sec * 0.2)

        pm25 = _PILOT_BASE_PM[0] + pm_j
        pm10 = _PILOT_BASE_PM[1] + 1.4 * pm_j
        voc = _PILOT_BASE_VOC + voc_j
        co2 = _PILOT_BASE_SCD[0] + scd_j
        temp = _PILOT_BASE_SCD[1]
        hum = _PILOT_BASE_SCD[2]

        for phase in _PILOT_PHASES:
            pm_k = _pm_envelope(seq, phase)
            if pm_k > 0.0:
                pm25 += phase.pm_delta[0] * pm_k
                pm10 += phase.pm_delta[1] * pm_k
            gas_k = _gas_envelope(seq, phase)
            if gas_k > 0.0:
                voc += round(phase.voc_delta * gas_k)
            scd_k = _gas_envelope(scd_sec, phase)
            if scd_k > 0.0:
                co2 += phase.scd_delta[0] * scd_k
                temp += phase.scd_delta[1] * scd_k
                hum += phase.scd_delta[2] * scd_k

        pm25_r = round(pm25, 1)
        pm10_r = round(max(pm10, pm25_r + 1.5), 1)
        readings.append(
            _build_validated_packet(
                home_id=home_id,
                room_id=room_id,
                node_id=node_id,
                boot_id=boot_id,
                seq=seq,
                ts=ts,
                pm=(pm25_r, pm10_r),
                voc_raw=max(0, min(65535, int(voc))),
                scd=(round(co2, 1), round(temp, 2), round(max(0.0, min(100.0, hum)), 2)),
                scd_ts=base_utc + timedelta(seconds=scd_sec),
            )
        )
    return readings


def _build_ml_flow_demo(
    *,
    home_id: str,
    room_id: str,
    node_id: str,
    boot_id: str,
    base_utc: datetime,
) -> list[dict[str, Any]]:
    """Two isolated events; RF decides from sensor values using its usual policy.

    Each 145s block has 45s baseline, 75s activity and 25s recovery. SCD40 values
    update every 5s and are held between samples, matching firmware cadence.
    Profiles were selected for an illustrative v0.4 demo, not held-out evaluation.
    No source label, decision status or confidence is embedded in MQTT payloads.
    """
    # PM2.5, PM10, VOC raw, CO2, temperature, humidity deltas from a common baseline.
    profiles = (
        (85.0, 89.25, -200, 60.0, 0.0, -0.5),     # incense
        (48.0, 68.0, -350, 40.0, 0.4, 1.0),       # ambiguous smoke-like signals
    )

    def envelope(second: int) -> float:
        phase = second % 145
        if phase < 45 or phase >= 120:
            return 0.0
        if phase < 75:
            return 0.4 + 0.6 * (phase - 45) / 30
        if phase >= 110:
            return (120 - phase) / 10
        return 1.0 + 0.035 * math.sin((phase - 75) * 0.24)

    def gas_envelope(second: int) -> float:
        # Gases/humidity dissipate more slowly than particulate settling.
        return max(envelope(second), 0.4 if 45 <= second % 145 < 135 else 0.0)

    readings: list[dict[str, Any]] = []
    for seq in range(290):
        pm25_delta, pm10_delta, voc_delta, co2_delta, temp_delta, hum_delta = profiles[seq // 145]
        level = envelope(seq)
        scd_sec = (seq // 5) * 5
        scd_level = gas_envelope(scd_sec)
        jitter = 1.1 * math.sin(seq * 0.7) + 0.6 * math.sin(seq * 0.23)
        readings.append(_build_validated_packet(
            home_id=home_id, room_id=room_id, node_id=node_id, boot_id=boot_id,
            seq=seq, ts=base_utc + timedelta(seconds=seq),
            pm=(round(25.0 + jitter + pm25_delta * level, 1),
                round(40.0 + 1.3 * jitter + pm10_delta * level, 1)),
            voc_raw=round(31500 + 15 * math.sin(seq * 0.29) + 8 * math.sin(seq * 0.13)
                          + voc_delta * gas_envelope(seq)),
            scd=(round(700.0 + 6 * math.sin(scd_sec * 0.23) + co2_delta * scd_level, 1),
                 round(26.0 + 0.06 * math.sin(scd_sec * 0.11) + temp_delta * scd_level, 2),
                 round(65.0 + 0.15 * math.sin(scd_sec * 0.13) + hum_delta * scd_level, 2)),
            scd_ts=base_utc + timedelta(seconds=scd_sec),
        ))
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
    if name in ('pilot_demo', 'pilot_demo_legacy'):
        builder = _build_ml_flow_demo if name == 'pilot_demo' else _build_pilot_demo
        return builder(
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

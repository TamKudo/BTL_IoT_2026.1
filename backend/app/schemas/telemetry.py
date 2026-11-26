"""Telemetry, sensor reading, MQTT status, and node schemas (Contract v1)."""
from __future__ import annotations

from typing import Literal

from pydantic import model_validator

from backend.app.core.db import parse_utc
from backend.app.schemas.common import (
    FiniteNum,
    HumidityNum,
    IdStr,
    NonNegInt,
    NonNegNum,
    StrictModel,
    UtcTimestamp,
)

SensorFlag = Literal['ok', 'warming_up', 'stale', 'error']


class SensorFlags(StrictModel):
    pms5003: SensorFlag
    sgp41: SensorFlag
    scd40: SensorFlag


class TelemetryPayload(StrictModel):
    schema_version: Literal['1.0']
    home_id: IdStr
    node_id: IdStr
    boot_id: IdStr
    room_id: IdStr
    seq: NonNegInt
    uptime_ms: NonNegInt
    timestamp: UtcTimestamp | None
    pm1: NonNegNum | None
    pm25: NonNegNum | None
    pm10: NonNegNum | None
    particles_gt_03: NonNegInt | None
    particles_gt_05: NonNegInt | None
    particles_gt_10: NonNegInt | None
    particles_gt_25: NonNegInt | None
    particles_gt_50: NonNegInt | None
    particles_gt_100: NonNegInt | None
    voc_raw: NonNegInt | None
    nox_raw: NonNegInt | None
    co2: NonNegNum | None
    temperature: FiniteNum | None
    humidity: HumidityNum | None
    scd40_sample_at: UtcTimestamp | None
    time_synced: bool
    sensor_flags: SensorFlags

    @model_validator(mode='after')
    def _check_contract_rules(self) -> TelemetryPayload:
        if self.time_synced and self.timestamp is None:
            raise ValueError('timestamp is required when time_synced is true')
        if not self.time_synced and (self.timestamp is not None or self.scd40_sample_at is not None):
            raise ValueError('timestamp and scd40_sample_at must be null when time_synced is false')
        pms = (
            self.pm1, self.pm25, self.pm10, self.particles_gt_03, self.particles_gt_05,
            self.particles_gt_10, self.particles_gt_25, self.particles_gt_50, self.particles_gt_100,
        )
        if self.sensor_flags.pms5003 != 'ok' and any(v is not None for v in pms):
            raise ValueError('PMS5003 fields must be null when pms5003 flag is not ok')
        if self.sensor_flags.sgp41 != 'ok' and (self.voc_raw is not None or self.nox_raw is not None):
            raise ValueError('SGP41 fields must be null when sgp41 flag is not ok')
        scd = (self.co2, self.temperature, self.humidity, self.scd40_sample_at)
        if self.sensor_flags.scd40 != 'ok' and any(v is not None for v in scd):
            raise ValueError('SCD40 fields must be null when scd40 flag is not ok')
        if self.sensor_flags.scd40 == 'ok' and self.time_synced and self.scd40_sample_at is None:
            raise ValueError('scd40_sample_at is required when scd40 is ok and time_synced is true')
        if self.scd40_sample_at and self.timestamp and parse_utc(self.scd40_sample_at) > parse_utc(self.timestamp):
            raise ValueError('scd40_sample_at cannot be later than timestamp')
        return self


class ReadingOut(TelemetryPayload):
    time_synced: Literal[True]
    received_at: UtcTimestamp


class MqttStatusPayload(StrictModel):
    schema_version: Literal['1.0']
    home_id: IdStr
    node_id: IdStr
    boot_id: IdStr
    online: bool


class NodeOut(StrictModel):
    home_id: IdStr
    room_id: IdStr
    node_id: IdStr


class NodeStatusOut(NodeOut):
    boot_id: IdStr | None
    online: bool
    last_seen_at: UtcTimestamp | None
    missing_packets: NonNegInt
    sensor_flags: SensorFlags | None

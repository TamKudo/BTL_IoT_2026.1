"""Application configuration loaded from environment or .env."""
from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

VALID_ROLES = frozenset({'user', 'bot', 'service', 'admin'})
VALID_LOG_LEVELS = frozenset({'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'})
VALID_LLM_REVIEW_MODES = frozenset({'off', 'mock', 'real'})
VALID_ML_PIPELINE_MODES = frozenset({'off', 'rule', 'model'})
DEFAULT_CORS_ORIGINS = (
    'http://localhost:3000',
    'http://127.0.0.1:3000',
    'http://localhost:5173',
    'http://127.0.0.1:5173',
)


@dataclass(frozen=True)
class TokenInfo:
    token_id: str
    role: str
    homes: frozenset[str]

    def can_access_home(self, home_id: str) -> bool:
        return '*' in self.homes or home_id in self.homes


@dataclass(frozen=True)
class TelegramChatTarget:
    home_id: str
    room_id: str


@dataclass(frozen=True)
class Settings:
    db_path: str = 'indoor_v1.db'
    log_path: str = 'logs/backend.log'
    log_level: str = 'INFO'
    quarantine_log_path: str = 'logs/quarantine.jsonl'
    mqtt_enabled: bool = False
    mqtt_host: str = '127.0.0.1'
    mqtt_port: int = 1883
    mqtt_username: str = ''
    mqtt_password: str = ''
    mqtt_client_id: str = 'btl-iot-backend-v1'
    mqtt_keepalive_s: int = 60
    online_timeout_s: int = 30
    ml_pipeline_mode: str = 'off'
    ml_model_path: str = 'local/ml09/synthetic-h01-v0.3-rf-realtime-v1'
    llm_review_mode: str = 'off'
    llm_timeout_s: float = 10.0
    weekly_reports_enabled: bool = False
    weekly_reports_interval_s: float = 60.0
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    api_tokens: Mapping[str, TokenInfo] = field(default_factory=dict)
    telegram_bot_token: str = ''
    telegram_chat_homes: Mapping[str, TelegramChatTarget] = field(default_factory=dict)
    backend_api_base_url: str = 'http://127.0.0.1:8000'
    backend_bot_token: str = ''


def _parse_bool(raw: str, name: str) -> bool:
    norm = raw.strip().lower()
    if norm in {'1', 'true', 'yes', 'on'}:
        return True
    if norm in {'0', 'false', 'no', 'off'}:
        return False
    raise ValueError(f'Invalid boolean value for {name}: {raw!r}')


def _parse_chat_homes(raw: str) -> dict[str, TelegramChatTarget]:
    if not raw.strip():
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError('TELEGRAM_CHAT_HOMES_JSON must be a JSON object')
    targets: dict[str, TelegramChatTarget] = {}
    for chat_id, spec in data.items():
        if not isinstance(chat_id, str) or not chat_id.strip() or not isinstance(spec, dict):
            raise ValueError('Invalid chat entry in TELEGRAM_CHAT_HOMES_JSON')
        home_id = spec.get('home_id')
        room_id = spec.get('room_id')
        if not isinstance(home_id, str) or not home_id.strip() or not isinstance(room_id, str) or not room_id.strip():
            raise ValueError(f'Invalid home_id/room_id for Telegram chat {chat_id!r}')
        targets[chat_id.strip()] = TelegramChatTarget(home_id=home_id.strip(), room_id=room_id.strip())
    return targets


def _parse_tokens(raw: str) -> dict[str, TokenInfo]:
    if not raw.strip():
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError('API_TOKENS_JSON must be a JSON object')
    tokens: dict[str, TokenInfo] = {}
    seen_ids: set[str] = set()
    for idx, (secret, spec) in enumerate(data.items(), start=1):
        if not isinstance(secret, str) or not secret or not isinstance(spec, dict):
            raise ValueError('Invalid token entry in API_TOKENS_JSON')
        role = spec.get('role')
        homes = spec.get('homes')
        if (
            role not in VALID_ROLES
            or not isinstance(homes, list)
            or not homes
            or not all(isinstance(h, str) and h for h in homes)
        ):
            raise ValueError(f'Invalid role or homes for token #{idx}')
        token_id = str(spec.get('id') or f'tok_{idx}')
        if token_id in seen_ids:
            raise ValueError(f'Duplicate token id in API_TOKENS_JSON: {token_id}')
        seen_ids.add(token_id)
        tokens[secret] = TokenInfo(token_id=token_id, role=role, homes=frozenset(homes))
    return tokens


def load_settings(env: Mapping[str, str] | None = None, env_file: Path | str | None = '.env') -> Settings:
    merged: dict[str, str] = {}
    if env is None:
        if env_file and Path(env_file).is_file():
            merged.update({k: v for k, v in dotenv_values(env_file).items() if v is not None})
        merged.update(os.environ)
    else:
        merged.update(env)

    online_timeout = int(merged.get('ONLINE_TIMEOUT_S', '30'))
    ml_pipeline_mode = merged.get('ML_PIPELINE_MODE', 'off').strip().lower()
    llm_review_mode = merged.get('LLM_REVIEW_MODE', 'off').strip().lower()
    llm_timeout = float(merged.get('LLM_TIMEOUT_S', '10'))
    mqtt_enabled = _parse_bool(merged.get('MQTT_ENABLED', 'false'), 'MQTT_ENABLED')
    weekly_reports_enabled = _parse_bool(merged.get('WEEKLY_REPORTS_ENABLED', 'false'), 'WEEKLY_REPORTS_ENABLED')
    weekly_reports_interval = float(merged.get('WEEKLY_REPORTS_INTERVAL_S', '60'))
    if not math.isfinite(weekly_reports_interval) or weekly_reports_interval <= 0:
        raise ValueError('WEEKLY_REPORTS_INTERVAL_S must be finite and positive')
    mqtt_port = int(merged.get('MQTT_PORT', '1883'))
    mqtt_keepalive_s = int(merged.get('MQTT_KEEPALIVE_S', '60'))
    log_level = merged.get('LOG_LEVEL', 'INFO').upper()
    if (
        online_timeout <= 0
        or not math.isfinite(llm_timeout)
        or llm_timeout <= 0
        or not 1 <= mqtt_port <= 65535
        or mqtt_keepalive_s < 5
    ):
        raise ValueError(
            'Timeout values must be finite positive numbers, MQTT_PORT 1..65535, MQTT_KEEPALIVE_S >= 5'
        )
    if log_level not in VALID_LOG_LEVELS:
        raise ValueError(f'Invalid LOG_LEVEL: {log_level!r}')
    if llm_review_mode not in VALID_LLM_REVIEW_MODES:
        raise ValueError(f'Invalid LLM_REVIEW_MODE: {llm_review_mode!r}')
    if ml_pipeline_mode not in VALID_ML_PIPELINE_MODES:
        raise ValueError(f'Invalid ML_PIPELINE_MODE: {ml_pipeline_mode!r}')

    raw_cors = merged.get('CORS_ORIGINS')
    cors_origins = (
        tuple(o.strip() for o in raw_cors.split(',') if o.strip())
        if raw_cors is not None
        else DEFAULT_CORS_ORIGINS
    )

    return Settings(
        db_path=merged.get('DB_PATH', 'indoor_v1.db'),
        log_path=merged.get('LOG_PATH', 'logs/backend.log'),
        log_level=log_level,
        quarantine_log_path=merged.get('QUARANTINE_LOG_PATH', 'logs/quarantine.jsonl'),
        mqtt_enabled=mqtt_enabled,
        mqtt_host=merged.get('MQTT_HOST', '127.0.0.1'),
        mqtt_port=mqtt_port,
        mqtt_username=merged.get('MQTT_USERNAME', ''),
        mqtt_password=merged.get('MQTT_PASSWORD', ''),
        mqtt_client_id=merged.get('MQTT_CLIENT_ID', 'btl-iot-backend-v1').strip() or 'btl-iot-backend-v1',
        mqtt_keepalive_s=mqtt_keepalive_s,
        online_timeout_s=online_timeout,
        ml_pipeline_mode=ml_pipeline_mode,
        ml_model_path=merged.get('ML_MODEL_PATH', 'local/ml09/synthetic-h01-v0.3-rf-realtime-v1'),
        llm_review_mode=llm_review_mode,
        llm_timeout_s=llm_timeout,
        weekly_reports_enabled=weekly_reports_enabled,
        weekly_reports_interval_s=weekly_reports_interval,
        cors_origins=cors_origins,
        api_tokens=_parse_tokens(merged.get('API_TOKENS_JSON', '')),
        telegram_bot_token=merged.get('TELEGRAM_BOT_TOKEN', '').strip(),
        telegram_chat_homes=_parse_chat_homes(merged.get('TELEGRAM_CHAT_HOMES_JSON', '')),
        backend_api_base_url=merged.get('BACKEND_API_BASE_URL', 'http://127.0.0.1:8000').rstrip('/'),
        backend_bot_token=merged.get('BACKEND_BOT_TOKEN', '').strip(),
    )

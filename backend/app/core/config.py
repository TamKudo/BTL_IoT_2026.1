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
class Settings:
    db_path: str = 'indoor_v1.db'
    log_path: str = 'logs/backend.log'
    log_level: str = 'INFO'
    quarantine_log_path: str = 'logs/quarantine.jsonl'
    mqtt_host: str = '127.0.0.1'
    mqtt_port: int = 1883
    mqtt_username: str = ''
    mqtt_password: str = ''
    online_timeout_s: int = 30
    llm_timeout_s: float = 10.0
    cors_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    api_tokens: Mapping[str, TokenInfo] = field(default_factory=dict)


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
    llm_timeout = float(merged.get('LLM_TIMEOUT_S', '10'))
    mqtt_port = int(merged.get('MQTT_PORT', '1883'))
    log_level = merged.get('LOG_LEVEL', 'INFO').upper()
    if online_timeout <= 0 or not math.isfinite(llm_timeout) or llm_timeout <= 0 or not 1 <= mqtt_port <= 65535:
        raise ValueError('Timeout values must be finite positive numbers and MQTT_PORT must be 1..65535')
    if log_level not in VALID_LOG_LEVELS:
        raise ValueError(f'Invalid LOG_LEVEL: {log_level!r}')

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
        mqtt_host=merged.get('MQTT_HOST', '127.0.0.1'),
        mqtt_port=mqtt_port,
        mqtt_username=merged.get('MQTT_USERNAME', ''),
        mqtt_password=merged.get('MQTT_PASSWORD', ''),
        online_timeout_s=online_timeout,
        llm_timeout_s=llm_timeout,
        cors_origins=cors_origins,
        api_tokens=_parse_tokens(merged.get('API_TOKENS_JSON', '')),
    )

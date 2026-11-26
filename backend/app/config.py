"""Application configuration loaded from environment or .env."""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

VALID_ROLES = frozenset({'user', 'bot', 'service', 'admin'})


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
    quarantine_log_path: str = 'logs/quarantine.jsonl'
    mqtt_host: str = '127.0.0.1'
    mqtt_port: int = 1883
    mqtt_username: str = ''
    mqtt_password: str = ''
    online_timeout_s: int = 30
    llm_timeout_s: float = 10.0
    api_tokens: Mapping[str, TokenInfo] = field(default_factory=dict)


def _parse_tokens(raw: str) -> dict[str, TokenInfo]:
    if not raw.strip():
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError('API_TOKENS_JSON must be a JSON object')
    tokens: dict[str, TokenInfo] = {}
    for idx, (secret, spec) in enumerate(data.items(), start=1):
        if not isinstance(secret, str) or not secret or not isinstance(spec, dict):
            raise ValueError('Invalid token entry in API_TOKENS_JSON')
        role, homes = spec.get('role'), spec.get('homes')
        if role not in VALID_ROLES or not isinstance(homes, list) or not all(isinstance(h, str) and h for h in homes):
            raise ValueError(f'Invalid role or homes for token #{idx}')
        tokens[secret] = TokenInfo(str(spec.get('id') or f'tok_{idx}'), role, frozenset(homes))
    return tokens


def load_settings(env: Mapping[str, str] | None = None, env_file: Path | str | None = '.env') -> Settings:
    merged: dict[str, str] = {}
    if env is None:
        if env_file and Path(env_file).is_file():
            merged.update({k: v for k, v in dotenv_values(env_file).items() if v is not None})
        merged.update(os.environ)
    else:
        merged.update(env)
    online_timeout, llm_timeout, mqtt_port = (
        int(merged.get('ONLINE_TIMEOUT_S', '30')),
        float(merged.get('LLM_TIMEOUT_S', '10')),
        int(merged.get('MQTT_PORT', '1883')),
    )
    if online_timeout <= 0 or llm_timeout <= 0 or not 1 <= mqtt_port <= 65535:
        raise ValueError('Timeout values and MQTT_PORT must be positive')
    return Settings(
        db_path=merged.get('DB_PATH', 'indoor_v1.db'),
        quarantine_log_path=merged.get('QUARANTINE_LOG_PATH', 'logs/quarantine.jsonl'),
        mqtt_host=merged.get('MQTT_HOST', '127.0.0.1'),
        mqtt_port=mqtt_port,
        mqtt_username=merged.get('MQTT_USERNAME', ''),
        mqtt_password=merged.get('MQTT_PASSWORD', ''),
        online_timeout_s=online_timeout,
        llm_timeout_s=llm_timeout,
        api_tokens=_parse_tokens(merged.get('API_TOKENS_JSON', '')),
    )

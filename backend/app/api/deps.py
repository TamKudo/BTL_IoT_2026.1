"""FastAPI dependency injection helpers for settings, DB, auth, and headers."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.app.core.auth import INTERNAL_ROLES, authenticate_header, require_roles
from backend.app.core.config import Settings, TokenInfo
from backend.app.core.db import Database

_http_bearer = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_now(request: Request) -> datetime:
    clock = getattr(request.app.state, 'clock', None)
    if clock is not None:
        return clock()
    return datetime.now(timezone.utc)


def get_current_token(
    request: Request,
    _bearer: Annotated[HTTPAuthorizationCredentials | None, Depends(_http_bearer)] = None,
) -> TokenInfo:
    return authenticate_header(request.headers.get('authorization'), get_settings(request))


TokenDep = Annotated[TokenInfo, Depends(get_current_token)]


def get_internal_token(token: TokenDep) -> TokenInfo:
    require_roles(token, INTERNAL_ROLES)
    return token


def get_idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias='Idempotency-Key')] = None,
) -> str | None:
    return idempotency_key


SettingsDep = Annotated[Settings, Depends(get_settings)]
DbDep = Annotated[Database, Depends(get_db)]
NowDep = Annotated[datetime, Depends(get_now)]
InternalTokenDep = Annotated[TokenInfo, Depends(get_internal_token)]
IdempotencyKeyDep = Annotated[str | None, Depends(get_idempotency_key)]

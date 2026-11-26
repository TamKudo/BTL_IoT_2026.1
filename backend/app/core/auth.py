"""Bearer authentication and home-scoped authorization helpers."""
from __future__ import annotations

import hmac

from backend.app.core.config import Settings, TokenInfo
from backend.app.core.errors import AppError

INTERNAL_ROLES = frozenset({'service', 'admin'})


def authenticate_header(authorization: str | None, settings: Settings) -> TokenInfo:
    if not authorization or not isinstance(authorization, str):
        raise AppError('UNAUTHENTICATED', 'Missing Authorization header')
    scheme, _, token = authorization.partition(' ')
    candidate = token.strip()
    if scheme.lower() != 'bearer' or not candidate:
        raise AppError('UNAUTHENTICATED', 'Authorization header must use Bearer token')
    matched: TokenInfo | None = None
    for secret, info in settings.api_tokens.items():
        if hmac.compare_digest(candidate, secret):
            matched = info
    if matched is None:
        raise AppError('UNAUTHENTICATED', 'Invalid Bearer token')
    return matched


def require_roles(token: TokenInfo, allowed_roles: frozenset[str]) -> None:
    if token.role not in allowed_roles:
        raise AppError('FORBIDDEN', 'Token role is not permitted for this endpoint')


def require_home_access(token: TokenInfo, home_id: str) -> None:
    if not token.can_access_home(home_id):
        raise AppError('FORBIDDEN', f'No access to home {home_id}')


def resolve_allowed_homes(token: TokenInfo, requested_home_id: str | None) -> list[str] | None:
    if requested_home_id is not None:
        require_home_access(token, requested_home_id)
        return [requested_home_id]
    if '*' in token.homes:
        return None
    if not token.homes:
        raise AppError('FORBIDDEN', 'Token has no home scopes assigned')
    return sorted(token.homes)

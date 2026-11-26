"""Standardized Contract v1 error codes and application exception."""
from __future__ import annotations

from typing import Literal

ErrorCode = Literal[
    'VALIDATION_ERROR',
    'UNAUTHENTICATED',
    'FORBIDDEN',
    'NOT_FOUND',
    'NO_READING',
    'NO_REPORT',
    'CONFLICT',
    'INTERNAL_ERROR',
    'SERVICE_UNAVAILABLE',
]

STATUS_BY_CODE: dict[ErrorCode, int] = {
    'VALIDATION_ERROR': 400,
    'UNAUTHENTICATED': 401,
    'FORBIDDEN': 403,
    'NOT_FOUND': 404,
    'NO_READING': 404,
    'NO_REPORT': 404,
    'CONFLICT': 409,
    'INTERNAL_ERROR': 500,
    'SERVICE_UNAVAILABLE': 503,
}


class AppError(Exception):
    """Domain/API exception mapped directly to Contract v1 error responses."""

    def __init__(self, code: ErrorCode, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message
        self.status_code = STATUS_BY_CODE[code] if status_code is None else status_code

    def to_payload(self) -> dict[str, dict[str, str]]:
        return {'error': {'code': self.code, 'message': self.message}}

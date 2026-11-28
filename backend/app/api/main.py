"""FastAPI application factory with Contract v1 error handling and request logging."""
from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.api.v1_labels import router as labels_router
from backend.app.api.v1_nodes_readings import router as nodes_readings_router
from backend.app.core.config import Settings, load_settings
from backend.app.core.db import Database
from backend.app.core.errors import AppError, ErrorCode
from backend.app.core.logging_utils import get_logger, setup_logging
from backend.app.core.responses import error_response, ok

logger = get_logger('api')

_HTTP_STATUS_CODE_MAP: dict[int, ErrorCode] = {
    400: 'VALIDATION_ERROR',
    401: 'UNAUTHENTICATED',
    403: 'FORBIDDEN',
    404: 'NOT_FOUND',
    405: 'VALIDATION_ERROR',
    409: 'CONFLICT',
    503: 'SERVICE_UNAVAILABLE',
}


def _first_validation_message(errors: list[dict[str, object]]) -> str:
    if not errors:
        return 'Invalid request payload or query parameters'
    first = errors[0]
    loc = '.'.join(str(part) for part in first.get('loc', ()) if part != 'body')
    msg = str(first.get('msg', 'Validation error'))
    return f'{loc}: {msg}' if loc else msg


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    *,
    init_logging: bool = False,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    resolved_settings = settings if settings is not None else load_settings()
    owns_db = db is None
    resolved_db = db if db is not None else Database(resolved_settings.db_path)
    resolved_db.init_schema()

    if init_logging:
        setup_logging(resolved_settings.log_path, resolved_settings.log_level)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info('Backend API started db=%s', resolved_settings.db_path)
        try:
            yield
        finally:
            if owns_db:
                resolved_db.close()
            logger.info('Backend API stopped')

    app = FastAPI(title='BTL IoT Nhóm 10 Backend API', version='1.0', lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.db = resolved_db
    app.state.clock = clock

    @app.middleware('http')
    async def log_requests(request: Request, call_next: Callable[[Request], object]) -> JSONResponse:
        started = time.perf_counter()
        response = await call_next(request)  # type: ignore[misc]
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        status = response.status_code
        if status >= 500:
            logger.error('%s %s -> %d (%.1fms)', request.method, request.url.path, status, elapsed_ms)
        elif status >= 400:
            logger.warning('%s %s -> %d (%.1fms)', request.method, request.url.path, status, elapsed_ms)
        else:
            logger.info('%s %s -> %d (%.1fms)', request.method, request.url.path, status, elapsed_ms)
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(_request: Request, exc: RequestValidationError) -> JSONResponse:
        msg = _first_validation_message(list(exc.errors()))
        return error_response(AppError('VALIDATION_ERROR', msg))

    @app.exception_handler(ValidationError)
    async def handle_pydantic_validation(_request: Request, exc: ValidationError) -> JSONResponse:
        msg = _first_validation_message(list(exc.errors()))
        return error_response(AppError('VALIDATION_ERROR', msg))

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_STATUS_CODE_MAP.get(exc.status_code, 'INTERNAL_ERROR')
        return error_response(AppError(code, str(exc.detail), status_code=exc.status_code))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception('Unhandled error on %s %s: %s', request.method, request.url.path, exc)
        return error_response(AppError('INTERNAL_ERROR', 'Internal server error'))

    @app.get('/health', tags=['health'])
    def health_check() -> JSONResponse:
        try:
            with resolved_db.read() as conn:
                conn.execute('SELECT 1').fetchone()
        except Exception as exc:
            logger.error('Health check failed: %s', exc)
            raise AppError('SERVICE_UNAVAILABLE', 'Database is unavailable') from exc
        return ok({'ok': True})

    app.include_router(nodes_readings_router)
    app.include_router(labels_router)
    return app

"""FastAPI application factory with Contract v1 error handling and request logging."""
from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.api.internal_v1 import router as internal_v1_router
from backend.app.api.v1_events_reports import router as events_reports_router
from backend.app.api.v1_labels import router as labels_router
from backend.app.api.v1_nodes_readings import router as nodes_readings_router
from backend.app.core.config import Settings, load_settings
from backend.app.core.db import Database
from backend.app.core.errors import AppError, ErrorCode
from backend.app.core.logging_utils import get_logger, setup_logging
from backend.app.core.responses import error_response, ok
from backend.app.schemas import ReadingOut
from backend.app.services.llm_review import LlmReviewerFn, resolve_llm_reviewer
from backend.app.workers.ml_orchestrator import (
    MlPipeline,
    RealtimeMlOrchestrator,
    resolve_ml_pipeline,
)
from backend.app.workers.mqtt_client import MqttWorker
from backend.app.workers.weekly_reports import WeeklyReportWorker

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

_HTTP_DEFAULT_MESSAGES: dict[int, str] = {
    404: 'Không tìm thấy đường dẫn API yêu cầu',
    405: 'Phương thức HTTP không được hỗ trợ cho đường dẫn này',
}

_PYDANTIC_MSG_VI: dict[str, str] = {
    'missing': 'Thiếu trường bắt buộc',
    'extra_forbidden': 'Không được gửi trường thừa ngoài schema quy định',
    'json_invalid': 'Nội dung JSON không hợp lệ',
    'int_parsing': 'Phải là số nguyên hợp lệ',
    'int_type': 'Phải là kiểu số nguyên',
    'float_parsing': 'Phải là số thực hợp lệ',
    'float_type': 'Phải là kiểu số',
    'bool_type': 'Phải là kiểu boolean (true/false)',
    'string_type': 'Phải là kiểu chuỗi ký tự',
    'string_too_short': 'Chuỗi quá ngắn so với độ dài tối thiểu',
    'string_too_long': 'Chuỗi vượt quá độ dài tối đa cho phép',
    'string_pattern_mismatch': 'Giá trị không đúng định dạng ký tự cho phép',
    'literal_error': 'Giá trị không nằm trong danh sách cho phép',
    'greater_than_equal': 'Giá trị nhỏ hơn mức tối thiểu cho phép',
    'less_than_equal': 'Giá trị vượt quá mức tối đa cho phép',
    'finite_number': 'Giá trị số phải hữu hạn (không cho phép NaN/Infinity)',
    'model_type': 'Phải là một object JSON hợp lệ',
    'list_type': 'Phải là một mảng JSON hợp lệ',
}


def _first_validation_message(errors: list[dict[str, object]]) -> str:
    if not errors:
        return 'Dữ liệu request hoặc tham số truy vấn không hợp lệ'
    first = errors[0]
    loc = '.'.join(str(part) for part in first.get('loc', ()) if part != 'body')
    err_type = str(first.get('type', ''))
    raw_msg = str(first.get('msg', 'Dữ liệu không hợp lệ'))
    if err_type == 'value_error':
        msg = raw_msg.removeprefix('Value error, ')
    else:
        msg = _PYDANTIC_MSG_VI.get(err_type, raw_msg)
    return f'{loc}: {msg}' if loc else msg


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    *,
    init_logging: bool = False,
    clock: Callable[[], datetime] | None = None,
    llm_reviewer: LlmReviewerFn | None = None,
    on_reading: Callable[[ReadingOut], None] | None = None,
    mqtt_worker: MqttWorker | None = None,
    ml_pipeline: MlPipeline | None = None,
) -> FastAPI:
    resolved_settings = settings if settings is not None else load_settings()
    owns_db = db is None
    resolved_db = db if db is not None else Database(resolved_settings.db_path)
    resolved_db.init_schema()

    if init_logging:
        setup_logging(resolved_settings.log_path, resolved_settings.log_level)

    resolved_reviewer = (
        llm_reviewer if llm_reviewer is not None else resolve_llm_reviewer(resolved_settings.llm_review_mode)
    )
    resolved_ml_pipeline = (
        ml_pipeline if ml_pipeline is not None else resolve_ml_pipeline(
            resolved_settings.ml_pipeline_mode, model_path=resolved_settings.ml_model_path)
    )
    resolved_orchestrator = (
        RealtimeMlOrchestrator(
            resolved_db,
            resolved_settings,
            pipeline=resolved_ml_pipeline,
            llm_reviewer=resolved_reviewer,
        )
        if resolved_ml_pipeline is not None
        else None
    )

    effective_on_reading: Callable[[ReadingOut], None] | None = on_reading
    if resolved_orchestrator is not None:
        if on_reading is None:
            effective_on_reading = resolved_orchestrator.enqueue_reading
        else:
            def _chained_on_reading(reading: ReadingOut) -> None:
                try:
                    on_reading(reading)
                finally:
                    resolved_orchestrator.enqueue_reading(reading)

            effective_on_reading = _chained_on_reading

    resolved_worker = mqtt_worker
    if resolved_worker is None and resolved_settings.mqtt_enabled:
        resolved_worker = MqttWorker(resolved_settings, resolved_db, on_reading=effective_on_reading)

    report_worker = (WeeklyReportWorker(resolved_db, interval_s=resolved_settings.weekly_reports_interval_s,
                                        clock=clock)
                     if resolved_settings.weekly_reports_enabled else None)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if resolved_orchestrator is not None:
            resolved_orchestrator.start()
        if resolved_worker is not None:
            resolved_worker.start()
        if report_worker is not None:
            report_worker.start()
        logger.info(
            'Backend API started db=%s mqtt=%s ml_mode=%s ml_ready=%s llm_mode=%s llm_ready=%s',
            resolved_settings.db_path,
            resolved_worker is not None,
            resolved_settings.ml_pipeline_mode,
            resolved_orchestrator is not None,
            resolved_settings.llm_review_mode,
            resolved_reviewer is not None,
        )
        try:
            yield
        finally:
            if resolved_worker is not None:
                resolved_worker.stop()
            if resolved_orchestrator is not None:
                resolved_orchestrator.stop()
            if report_worker is not None:
                report_worker.stop()
            if owns_db:
                resolved_db.close()
            logger.info('Backend API stopped')

    app = FastAPI(title='BTL IoT Nhóm 10 Backend API', version='1.0', lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.db = resolved_db
    app.state.clock = clock
    app.state.llm_reviewer = resolved_reviewer
    app.state.ml_orchestrator = resolved_orchestrator
    app.state.mqtt_worker = resolved_worker
    app.state.weekly_report_worker = report_worker

    if resolved_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(resolved_settings.cors_origins),
            allow_credentials=False,
            allow_methods=['GET', 'POST', 'PATCH', 'OPTIONS'],
            allow_headers=['Authorization', 'Content-Type', 'Idempotency-Key'],
        )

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
        detail = _HTTP_DEFAULT_MESSAGES.get(exc.status_code, str(exc.detail))
        return error_response(AppError(code, detail, status_code=exc.status_code))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception('Unhandled error on %s %s: %s', request.method, request.url.path, exc)
        return error_response(AppError('INTERNAL_ERROR', 'Lỗi hệ thống nội bộ'))

    @app.get('/health', tags=['health'])
    def health_check() -> JSONResponse:
        try:
            with resolved_db.read() as conn:
                conn.execute('SELECT 1').fetchone()
        except Exception as exc:
            logger.error('Health check failed: %s', exc)
            raise AppError('SERVICE_UNAVAILABLE', 'Cơ sở dữ liệu hiện không sẵn sàng') from exc
        return ok({'ok': True})

    app.include_router(nodes_readings_router)
    app.include_router(labels_router)
    app.include_router(events_reports_router)
    app.include_router(internal_v1_router)
    return app

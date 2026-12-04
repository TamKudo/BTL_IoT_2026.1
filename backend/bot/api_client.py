"""HTTP client calling Backend /api/v1 endpoints with Bot Bearer token."""
from __future__ import annotations

from typing import Any

import httpx


class BackendApiError(Exception):
    """Structured error raised when Backend REST API returns 4xx/5xx or is unreachable."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class BackendApiClient:
    """Thin httpx wrapper around Backend /api/v1 endpoints used by Telegram Bot."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_s: float = 10.0,
        client: Any | None = None,
    ) -> None:
        self._token = token
        self._owns_client = client is None
        self._client = (
            client if client is not None else httpx.Client(base_url=base_url.rstrip('/'), timeout=timeout_s)
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        hdr = {'Authorization': f'Bearer {self._token}'}
        if idempotency_key:
            hdr['Idempotency-Key'] = idempotency_key
        return hdr

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        try:
            resp = self._client.request(
                method,
                path,
                params={k: v for k, v in (params or {}).items() if v is not None},
                json=json_body,
                headers=self._headers(idempotency_key),
            )
        except httpx.HTTPError as exc:
            raise BackendApiError(503, 'SERVICE_UNAVAILABLE', 'Không kết nối được tới máy chủ Backend') from exc

        try:
            body = resp.json()
        except ValueError as exc:
            raise BackendApiError(
                resp.status_code, 'INTERNAL_ERROR', 'Phản hồi từ Backend không phải JSON hợp lệ'
            ) from exc

        if resp.status_code >= 400:
            err = body.get('error') if isinstance(body, dict) else None
            code = err.get('code', 'INTERNAL_ERROR') if isinstance(err, dict) else 'INTERNAL_ERROR'
            msg = err.get('message', f'Lỗi hệ thống (HTTP {resp.status_code})') if isinstance(err, dict) else str(body)
            raise BackendApiError(resp.status_code, code, msg)
        return body

    def create_label(
        self,
        *,
        home_id: str,
        room_id: str,
        source_label: str,
        start_at: str,
        context: dict[str, Any] | None = None,
        details: str | None = None,
        label_quality: str = 'confirmed',
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            'home_id': home_id,
            'room_id': room_id,
            'source_label': source_label,
            'start_at': start_at,
            'context': context if context is not None else {},
            'details': details,
            'label_quality': label_quality,
        }
        return self._request('POST', '/api/v1/labels', json_body=payload, idempotency_key=idempotency_key)

    def patch_label(self, label_id: str, revision: int, **updates: Any) -> dict[str, Any]:
        return self._request('PATCH', f'/api/v1/labels/{label_id}', json_body={'revision': revision, **updates})

    def list_labels(
        self,
        *,
        home_id: str | None = None,
        room_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        data = self._request('GET', '/api/v1/labels', params={'home_id': home_id, 'room_id': room_id, 'limit': limit})
        return list(data.get('items', []))

    def list_nodes(self, *, home_id: str | None = None) -> list[dict[str, Any]]:
        data = self._request('GET', '/api/v1/nodes', params={'home_id': home_id, 'limit': 100})
        return list(data.get('items', []))

    def get_node_status(self, node_id: str) -> dict[str, Any]:
        return self._request('GET', f'/api/v1/nodes/{node_id}/status')

    def get_node_latest(self, node_id: str) -> dict[str, Any] | None:
        try:
            return self._request('GET', f'/api/v1/nodes/{node_id}/latest')
        except BackendApiError as exc:
            if exc.status_code == 404 and exc.code == 'NO_READING':
                return None
            raise

    def list_events(
        self,
        *,
        home_id: str | None = None,
        room_id: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        data = self._request('GET', '/api/v1/events', params={'home_id': home_id, 'room_id': room_id, 'limit': limit})
        return list(data.get('items', []))

    def get_event(self, event_id: str) -> dict[str, Any]:
        return self._request('GET', f'/api/v1/events/{event_id}')

    def get_prediction_confirmation(self, prediction_id: str) -> dict[str, Any]:
        return self._request('GET', f'/api/v1/predictions/{prediction_id}/confirmation')

    def submit_prediction_confirmation(
        self,
        prediction_id: str,
        *,
        answer: bool | int | str,
        confirmed_source_label: str | None = None,
        context_patch: dict[str, Any] | None = None,
        answered_at: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {'answer': answer}
        if confirmed_source_label is not None:
            payload['confirmed_source_label'] = confirmed_source_label
        if context_patch is not None:
            payload['context_patch'] = context_patch
        if answered_at is not None:
            payload['answered_at'] = answered_at
        return self._request(
            'POST',
            f'/api/v1/predictions/{prediction_id}/confirmation',
            json_body=payload,
            idempotency_key=idempotency_key,
        )

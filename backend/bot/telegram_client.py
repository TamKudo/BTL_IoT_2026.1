"""Minimal Telegram Bot API HTTP client & Long Polling loop built on httpx."""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import httpx

from backend.app.core.logging_utils import get_logger
from backend.bot.handlers import BotRouter

logger = get_logger('bot.telegram')


class TelegramApiError(Exception):
    """Raised on Telegram HTTP/API failure (never embeds the bot token in messages)."""

    def __init__(self, method: str, detail: str, *, status_code: int = 0) -> None:
        super().__init__(f'Telegram {method} failed: {detail}')
        self.method = method
        self.detail = detail
        self.status_code = status_code


class TelegramHttpClient:
    """Direct Telegram Bot API client using httpx (zero third-party Telegram SDK needed)."""

    def __init__(
        self,
        bot_token: str,
        *,
        timeout_s: float = 15.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._owns_client = client is None
        base_url = f'https://api.telegram.org/bot{bot_token}'
        self._client = client if client is not None else httpx.Client(base_url=base_url, timeout=timeout_s)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _call(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout_s: float | None = None,
    ) -> Any:
        try:
            resp = self._client.post(f'/{method}', json=payload or {}, timeout=timeout_s)
        except httpx.HTTPError as exc:
            raise TelegramApiError(method, type(exc).__name__) from exc

        try:
            body = resp.json()
        except ValueError as exc:
            raise TelegramApiError(method, 'Invalid JSON response', status_code=resp.status_code) from exc

        if resp.status_code >= 400 or not body.get('ok'):
            desc = str(body.get('description') or f'HTTP {resp.status_code}')
            raise TelegramApiError(method, desc, status_code=resp.status_code)
        return body.get('result')

    def get_me(self) -> dict[str, Any]:
        return dict(self._call('getMe'))

    def set_my_commands(self, commands: list[dict[str, str]]) -> None:
        self._call('setMyCommands', {'commands': commands})

    def get_updates(self, *, offset: int | None = None, timeout_s: int = 25) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {'timeout': timeout_s, 'allowed_updates': ['message', 'callback_query']}
        if offset is not None:
            payload['offset'] = offset
        result = self._call('getUpdates', payload, timeout_s=float(timeout_s + 10))
        return list(result) if isinstance(result, list) else []

    def _msg_payload(self, base: dict[str, Any], reply_markup: dict[str, Any] | None) -> dict[str, Any]:
        return {**base, 'reply_markup': reply_markup} if reply_markup is not None else base

    def send_message(self, chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        self._call('sendMessage', self._msg_payload({'chat_id': chat_id, 'text': text}, reply_markup))

    def edit_message_text(
        self, chat_id: str, message_id: int, text: str, reply_markup: dict[str, Any] | None = None
    ) -> None:
        payload = self._msg_payload({'chat_id': chat_id, 'message_id': message_id, 'text': text}, reply_markup)
        try:
            self._call('editMessageText', payload)
        except TelegramApiError as exc:
            if 'message is not modified' not in exc.detail.lower():
                raise

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None:
        payload = {'callback_query_id': callback_query_id, **({'text': text} if text is not None else {})}
        try:
            self._call('answerCallbackQuery', payload)
        except TelegramApiError as exc:
            if 'query is too old' not in exc.detail.lower() and 'query id is invalid' not in exc.detail.lower():
                raise
            logger.debug('Ignoring expired callback query: %s', exc.detail)


class TelegramPoller:
    """Resilient Long Polling runner with monotonic update_id offset and exponential backoff."""

    def __init__(
        self,
        tg: TelegramHttpClient,
        router: BotRouter,
        *,
        poll_timeout_s: int = 25,
        max_backoff_s: float = 30.0,
        on_tick: Callable[[], Any] | None = None,
    ) -> None:
        self._tg = tg
        self._router = router
        self._poll_timeout_s = poll_timeout_s
        self._max_backoff_s = max_backoff_s
        self._on_tick = on_tick
        self.offset: int | None = None

    def poll_once(self) -> int:
        if self._on_tick is not None:
            try:
                self._on_tick()
            except Exception:
                logger.exception('Bot on_tick callback failed')
        updates = self._tg.get_updates(offset=self.offset, timeout_s=self._poll_timeout_s)
        for upd in updates:
            uid = upd.get('update_id')
            if isinstance(uid, int):
                self.offset = max(self.offset or 0, uid + 1)
            try:
                self._router.handle_update(upd)
            except Exception:
                logger.exception('Failed to process Telegram update_id=%s', uid)
        return len(updates)

    def run_forever(self, stop_event: threading.Event) -> None:
        backoff = 1.0
        while not stop_event.is_set():
            try:
                self.poll_once()
                backoff = 1.0
            except TelegramApiError as exc:
                logger.warning('Telegram polling error (%s); retrying in %.1fs', exc.detail, backoff)
                stop_event.wait(backoff)
                backoff = min(self._max_backoff_s, backoff * 2.0)
            except Exception:
                logger.exception('Unexpected bot polling error; retrying in %.1fs', backoff)
                stop_event.wait(backoff)
                backoff = min(self._max_backoff_s, backoff * 2.0)

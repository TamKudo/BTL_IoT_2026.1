"""Integration & unit tests for Week 2 Slice 7B: /active, /history, /status & Long Polling."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TelegramChatTarget, TokenInfo
from backend.app.core.db import Database
from backend.app.services.ingest import ingest_telemetry, register_home, register_node
from backend.bot.api_client import BackendApiClient
from backend.bot.handlers import BotRouter
from backend.bot.telegram_client import (
    TelegramApiError,
    TelegramHttpClient,
    TelegramPoller,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TEL_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'telemetry.json').read_text(encoding='utf-8'))


class _FakeTelegram:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.edited: list[dict[str, Any]] = []
        self.answered: list[str] = []

    def send_message(self, chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None:
        self.sent.append({'chat_id': chat_id, 'text': text, 'reply_markup': reply_markup})

    def edit_message_text(
        self, chat_id: str, message_id: int, text: str, reply_markup: dict[str, Any] | None = None
    ) -> None:
        self.edited.append({'chat_id': chat_id, 'message_id': message_id, 'text': text, 'reply_markup': reply_markup})

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None:
        self.answered.append(callback_query_id)


def _msg(chat_id: int, text: str) -> dict[str, Any]:
    return {'message': {'chat': {'id': chat_id}, 'text': text}}


def _cb(cb_id: str, chat_id: int, message_id: int, data: str) -> dict[str, Any]:
    return {'callback_query': {'id': cb_id, 'data': data, 'message': {'chat': {'id': chat_id}, 'message_id': message_id}}}


class TestBotActiveHistoryStatusAndPolling(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.now_dt = datetime(2026, 11, 26, 1, 0, 10, tzinfo=timezone.utc)
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            api_tokens={'bot-tok': TokenInfo('bot1', 'bot', frozenset({'H01'}))},
            telegram_chat_homes={'9001': TelegramChatTarget(home_id='H01', room_id='R01')},
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        register_home(self.db, 'H01', 'Home 1')
        register_node(self.db, 'N01', 'H01', 'R01')

        self.app = create_app(self.settings, self.db, clock=lambda: self.now_dt)
        self.http_client = TestClient(self.app)
        self.api = BackendApiClient('http://testserver', 'bot-tok', client=self.http_client)
        self.tg = _FakeTelegram()
        self.router = BotRouter(
            self.settings,
            self.api,
            self.tg,
            now_fn=lambda: self.now_dt.strftime('%Y-%m-%dT%H:%M:%S.000Z'),
        )

    def tearDown(self) -> None:
        self.http_client.close()
        self.db.close()
        self._tmp.cleanup()

    def test_active_history_edit_with_revision_conflict_and_chat_id_hint(self) -> None:
        # Unauthorized chat gets its own chat_id so admin can add it to .env.
        self.router.handle_update(_msg(77777, '/start'))
        self.assertIn('77777', self.tg.sent[-1]['text'])

        # Create 2 sessions, verify /active shows both, and stale rev reloads /active.
        s1 = self.api.create_label(home_id='H01', room_id='R01', source_label='frying', start_at='2026-11-26T01:00:00Z')
        self.api.create_label(home_id='H01', room_id='R01', source_label='incense', start_at='2026-11-26T01:00:02Z')
        self.router.handle_update(_msg(9001, '/active'))
        self.assertIn('Chiên xào', self.tg.sent[-1]['text'])
        self.assertIn('Thắp hương', self.tg.sent[-1]['text'])

        # /history -> open s1 detail -> edit source_label (rev 1->2) -> flip quality (rev 2->3).
        self.router.handle_update(_msg(9001, '/history'))
        self.assertIn('5 phiên nhãn gần nhất', self.tg.sent[-1]['text'])

        lid = s1['label_id']
        self.router.handle_update(_cb('c1', 9001, 50, f'his:{lid}'))
        self.assertIn('rev 1', self.tg.edited[-1]['text'])

        self.router.handle_update(_cb('c2', 9001, 50, f'hsrc:{lid}:1'))
        self.assertIn('Chọn loại nguồn mới', self.tg.edited[-1]['text'])

        self.router.handle_update(_cb('c3', 9001, 50, f'esrc:{lid}:1:boiling'))
        self.assertIn('Đã cập nhật phiên nhãn', self.tg.edited[-1]['text'])
        self.assertIn('Nấu canh / luộc', self.tg.edited[-1]['text'])
        self.assertIn('rev 2', self.tg.edited[-1]['text'])

        self.router.handle_update(_cb('c4', 9001, 50, f'hqual:{lid}:2:u'))
        self.assertIn('Chưa chắc chắn', self.tg.edited[-1]['text'])
        self.assertIn('rev 3', self.tg.edited[-1]['text'])

        # Stale revision edit on history -> 409 CONFLICT auto-reloads history list.
        self.router.handle_update(_cb('c5', 9001, 50, f'esrc:{lid}:1:cleaning'))
        self.assertIn('revision cũ', self.tg.edited[-1]['text'])

        # Stale revision end on active -> 409 CONFLICT auto-reloads active list with rev 3.
        self.router.handle_update(_cb('c6', 9001, 51, f'end:{lid}:1'))
        self.assertIn('đã thay đổi ở nơi khác', self.tg.edited[-1]['text'])
        self.assertIn('rev 3', self.tg.edited[-1]['text'])

    def test_status_handles_no_reading_null_sensors_and_valid_reading(self) -> None:
        self.router.handle_update(_msg(9001, '/status'))
        self.assertIn('Nút N01', self.tg.sent[-1]['text'])
        self.assertIn('chưa có bản ghi hợp lệ', self.tg.sent[-1]['text'])

        # Null sensor fields must display "—", never 0.
        ingest_telemetry(self.db, self.settings, TEL_FX['sensor_unavailable'], received_at='2026-11-26T01:00:05.000Z')
        self.router.handle_update(_cb('st1', 9001, 60, 'menu:status'))
        txt_null = self.tg.edited[-1]['text']
        self.assertIn('🟢 Trực tuyến', txt_null)
        self.assertIn('PM2.5=—', txt_null)
        self.assertIn('CO₂=—', txt_null)
        self.assertIn('❌ Lỗi', txt_null)
        self.assertIn('SGP40: ⏳ Khởi động', txt_null)

        # Valid reading displays actual numbers.
        ingest_telemetry(self.db, self.settings, TEL_FX['reboot'], received_at='2026-11-26T01:00:09.000Z')
        self.router.handle_update(_cb('st2', 9001, 60, 'menu:status'))
        txt_ok = self.tg.edited[-1]['text']
        self.assertIn('PM2.5=12 µg/m³', txt_ok)
        self.assertIn('CO₂=650 ppm', txt_ok)
        self.assertIn('SGP40: ✅ OK', txt_ok)

    def test_telegram_http_client_safety_and_poller_offset_backoff(self) -> None:
        secret_tok = 'SECRET_BOT_TOKEN_999'
        calls: list[tuple[str, dict[str, Any]]] = []
        fail_first = [True]

        def transport_handler(request: httpx.Request) -> httpx.Response:
            method = request.url.path.rsplit('/', 1)[-1]
            payload = json.loads(request.content.decode('utf-8')) if request.content else {}
            calls.append((method, payload))
            if method == 'getMe':
                return httpx.Response(200, json={'ok': True, 'result': {'username': 'nhom10_bot'}})
            if method == 'editMessageText':
                return httpx.Response(400, json={'ok': False, 'description': 'Bad Request: message is not modified'})
            if method == 'answerCallbackQuery':
                return httpx.Response(400, json={'ok': False, 'description': 'Bad Request: query is too old'})
            if method == 'sendMessage':
                raise httpx.ConnectError('network down')
            if method == 'getUpdates':
                if fail_first[0]:
                    fail_first[0] = False
                    raise httpx.ReadTimeout('timeout')
                return httpx.Response(
                    200,
                    json={
                        'ok': True,
                        'result': [
                            {'update_id': 10, 'message': {'chat': {'id': 9001}, 'text': '/boom'}},
                            {'update_id': 11, 'message': {'chat': {'id': 9001}, 'text': '/ok'}},
                        ],
                    },
                )
            return httpx.Response(200, json={'ok': True, 'result': True})

        mock_client = httpx.Client(
            base_url=f'https://api.telegram.org/bot{secret_tok}',
            transport=httpx.MockTransport(transport_handler),
        )
        tg = TelegramHttpClient(secret_tok, client=mock_client)
        try:
            self.assertEqual(tg.get_me()['username'], 'nhom10_bot')
            tg.set_my_commands([{'command': 'new', 'description': 'Test'}])
            # Swallows benign Telegram 400 responses without raising.
            tg.edit_message_text('9001', 1, 'same')
            tg.answer_callback_query('old-cb')

            # Network error must NEVER expose secret_tok.
            with self.assertRaises(TelegramApiError) as err_ctx:
                tg.send_message('9001', 'hi')
            self.assertNotIn(secret_tok, str(err_ctx.exception))

            # Poller recovers from timeout, advances offset past failing update, and stops cleanly.
            seen: list[str] = []
            stop_event = threading.Event()

            class _FakeRouter:
                def handle_update(self, upd: dict[str, Any]) -> None:
                    text = upd['message']['text']
                    seen.append(text)
                    if text == '/boom':
                        raise RuntimeError('handler bug')
                    stop_event.set()

            poller = TelegramPoller(tg, _FakeRouter(), poll_timeout_s=1, max_backoff_s=0.05)  # type: ignore[arg-type]
            # Shorten first backoff by calling poll_once once to trigger error, then run_forever.
            with self.assertRaises(TelegramApiError):
                poller.poll_once()
            poller.run_forever(stop_event)
            self.assertEqual(seen, ['/boom', '/ok'])
            self.assertEqual(poller.offset, 12)
        finally:
            mock_client.close()


if __name__ == '__main__':
    unittest.main()

"""Integration tests for Week 2 Slice 7A: Telegram Bot keyboards, REST client & labeling flow."""
from __future__ import annotations

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TelegramChatTarget, TokenInfo
from backend.app.core.db import Database
from backend.app.services.ingest import register_home, register_node
from backend.bot.api_client import BackendApiClient, BackendApiError
from backend.bot.handlers import BotRouter
from backend.bot.keyboards import format_duration, format_vn_time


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


def _msg_update(chat_id: int, text: str) -> dict[str, Any]:
    return {'message': {'chat': {'id': chat_id}, 'text': text}}


def _cb_update(cb_id: str, chat_id: int, message_id: int, data: str) -> dict[str, Any]:
    return {'callback_query': {'id': cb_id, 'data': data, 'message': {'chat': {'id': chat_id}, 'message_id': message_id}}}


class TestBotHandlersAndApiClient(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.now_dt = datetime(2026, 11, 26, 1, 0, 0, tzinfo=UTC)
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

    def test_unauthorized_chat_blocked_for_message_and_callback(self) -> None:
        self.router.handle_update(_msg_update(9999, '/start'))
        self.router.handle_update(_cb_update('cb-unauth', 9999, 10, 'menu:new'))
        self.assertEqual(len(self.tg.sent), 2)
        self.assertIn('chưa được cấp quyền', self.tg.sent[0]['text'])
        self.assertEqual(self.tg.answered, ['cb-unauth'])
        self.assertEqual(self.api.list_labels(home_id='H01'), [])

    def test_full_labeling_workflow_context_multi_session_end_and_cancel(self) -> None:
        # 1. /start@BotName and /new
        self.router.handle_update(_msg_update(9001, '/start@iot_nhom10_bot'))
        self.assertIn('H01 / R01', self.tg.sent[-1]['text'])

        self.router.handle_update(_msg_update(9001, '/new'))
        self.assertIn('Chọn nguồn phát thải', self.tg.sent[-1]['text'])

        # 2. Pick frying, toggle context fields, occupancy, quality, then confirm
        self.router.handle_update(_cb_update('cb-1', 9001, 101, 'new_src:frying'))
        self.router.handle_update(_cb_update('cb-2', 9001, 101, 'draft:toggle:hood_on'))  # True
        self.router.handle_update(_cb_update('cb-3', 9001, 101, 'draft:toggle:window_open'))  # True
        self.router.handle_update(_cb_update('cb-4', 9001, 101, 'draft:toggle:window_open'))  # False
        self.router.handle_update(_cb_update('cb-occ-menu', 9001, 101, 'draft:occ'))
        self.assertIn('Chọn số người', self.tg.edited[-1]['text'])
        self.router.handle_update(_cb_update('cb-occ-2', 9001, 101, 'draft:occ:2'))
        self.router.handle_update(_cb_update('cb-qual', 9001, 101, 'draft:qual'))  # uncertain
        self.router.handle_update(_cb_update('cb-confirm-1', 9001, 101, 'draft:confirm'))

        self.assertIn('08:00:00 26/11', self.tg.edited[-1]['text'])  # UTC 01:00 -> VN 08:00
        labels = self.api.list_labels(home_id='H01', room_id='R01')
        self.assertEqual(len(labels), 1)
        l1 = labels[0]
        self.assertEqual(l1['source_label'], 'frying')
        self.assertEqual(l1['context'], {'hood_on': True, 'window_open': False, 'occupancy': 2})
        self.assertEqual(l1['label_quality'], 'uncertain')

        # 3. Open second concurrent session (incense) at 01:01:00Z
        self.now_dt = datetime(2026, 11, 26, 1, 1, 0, tzinfo=UTC)
        self.router.handle_update(_cb_update('cb-s2', 9001, 102, 'new_src:incense'))
        self.router.handle_update(_cb_update('cb-confirm-2', 9001, 102, 'draft:confirm'))
        all_labels = self.api.list_labels(home_id='H01', room_id='R01')
        self.assertEqual(len(all_labels), 2)
        l2 = next(x for x in all_labels if x['source_label'] == 'incense')

        # 4. End session 1 at 01:05:30Z -> completed with duration 5 phút 30 giây
        self.now_dt = datetime(2026, 11, 26, 1, 5, 30, tzinfo=UTC)
        self.router.handle_update(_cb_update('cb-end-1', 9001, 103, f"end:{l1['label_id']}:1"))
        self.assertIn('5 phút 30 giây', self.tg.edited[-1]['text'])
        self.assertIn('08:05:30 26/11', self.tg.edited[-1]['text'])

        # 5. Cancel session 2 -> cancelled, only completed session remains in default GET /labels
        self.router.handle_update(_cb_update('cb-can-2', 9001, 104, f"can:{l2['label_id']}:1"))
        self.assertIn('Đã hủy phiên', self.tg.edited[-1]['text'])
        remaining = self.api.list_labels(home_id='H01', room_id='R01')
        self.assertEqual([x['state'] for x in remaining], ['completed'])

    def test_revision_conflict_and_expired_draft_handled(self) -> None:
        self.router.handle_update(_cb_update('cb-exp', 9001, 200, 'draft:confirm'))
        self.assertIn('hết hạn', self.tg.edited[-1]['text'])

        created = self.api.create_label(
            home_id='H01',
            room_id='R01',
            source_label='boiling',
            start_at='2026-11-26T01:00:00Z',
            idempotency_key='idem-test-1',
        )
        replayed = self.api.create_label(
            home_id='H01',
            room_id='R01',
            source_label='boiling',
            start_at='2026-11-26T01:00:00Z',
            idempotency_key='idem-test-1',
        )
        self.assertEqual(created['label_id'], replayed['label_id'])

        # Update revision out-of-band (1 -> 2), then press stale rev-1 button.
        self.api.patch_label(created['label_id'], 1, label_quality='uncertain')
        self.now_dt = datetime(2026, 11, 26, 1, 2, 0, tzinfo=UTC)
        self.router.handle_update(_cb_update('cb-stale', 9001, 201, f"end:{created['label_id']}:1"))
        self.assertIn('đã thay đổi ở nơi khác', self.tg.edited[-1]['text'])

    def test_network_error_and_time_formatters(self) -> None:
        def _fail_transport(_req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError('connection refused')

        broken_api = BackendApiClient('http://offline', 'bot-tok', client=httpx.Client(transport=httpx.MockTransport(_fail_transport)))
        try:
            with self.assertRaises(BackendApiError) as ctx:
                broken_api.list_labels(home_id='H01')
            self.assertEqual(ctx.exception.code, 'SERVICE_UNAVAILABLE')

            broken_router = BotRouter(self.settings, broken_api, self.tg)
            broken_router.handle_update(_cb_update('cb-net-1', 9001, 300, 'new_src:frying'))
            broken_router.handle_update(_cb_update('cb-net-2', 9001, 300, 'draft:confirm'))
            self.assertIn('Không kết nối được tới máy chủ Backend', self.tg.edited[-1]['text'])
        finally:
            broken_api.close()

        self.assertEqual(format_vn_time(None), '—')
        self.assertEqual(format_duration('2026-11-26T01:00:00Z', '2026-11-26T02:15:00Z'), '1 giờ 15 phút')

    def test_draft_occupancy_quick_pick_clear_and_custom_number_input(self) -> None:
        self.router.handle_update(_cb_update('cb-src', 9001, 401, 'new_src:occupied_room'))

        # Quick-pick > 4 (e.g. 8) works directly without cycling back to 1.
        self.router.handle_update(_cb_update('cb-open', 9001, 401, 'draft:occ'))
        buttons = [
            btn['callback_data']
            for row in self.tg.edited[-1]['reply_markup']['inline_keyboard']
            for btn in row
        ]
        self.assertIn('draft:occ:8', buttons)
        self.assertIn('draft:occ:10', buttons)
        self.assertIn('draft:occ:asknum', buttons)

        self.router.handle_update(_cb_update('cb-pick-8', 9001, 401, 'draft:occ:8'))
        self.assertIn('Số người: 8', self.tg.edited[-1]['text'])

        # Clear back to unknown.
        self.router.handle_update(_cb_update('cb-open-2', 9001, 401, 'draft:occ'))
        self.router.handle_update(_cb_update('cb-none', 9001, 401, 'draft:occ:none'))
        self.assertNotIn('Số người:', self.tg.edited[-1]['text'])

        # Enter custom number (> 10), rejecting invalid inputs first.
        self.router.handle_update(_cb_update('cb-open-3', 9001, 401, 'draft:occ'))
        self.router.handle_update(_cb_update('cb-ask', 9001, 401, 'draft:occ:asknum'))
        self.assertIn('Nhập số người', self.tg.edited[-1]['text'])

        self.router.handle_update(_msg_update(9001, 'mười lăm'))
        self.assertIn('từ 0 đến 1000', self.tg.sent[-1]['text'])
        self.router.handle_update(_msg_update(9001, '1001'))
        self.assertIn('từ 0 đến 1000', self.tg.sent[-1]['text'])

        self.router.handle_update(_msg_update(9001, '15'))
        self.assertIn('Số người: 15', self.tg.sent[-1]['text'])

        # Confirm draft -> saved in SQLite with occupancy=15.
        self.router.handle_update(_cb_update('cb-go', 9001, 402, 'draft:confirm'))
        labels = self.api.list_labels(home_id='H01', room_id='R01')
        self.assertEqual(len(labels), 1)
        self.assertEqual(labels[0]['source_label'], 'occupied_room')
        self.assertEqual(labels[0]['context'], {'occupancy': 15})


if __name__ == '__main__':
    unittest.main()

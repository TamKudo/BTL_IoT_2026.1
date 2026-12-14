"""Tests for Chặng 9B: Telegram Bot LLM follow-up question push & quick-reply confirmations."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import Settings, TelegramChatTarget, TokenInfo
from backend.app.core.db import Database
from backend.bot.api_client import BackendApiClient
from backend.bot.confirmations import classify_question, followup_question_keyboard
from backend.bot.handlers import BotRouter
from backend.bot.telegram_client import TelegramPoller
from backend.scripts.seed_fixtures import seed_fixtures

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENT_FX = json.loads((REPO_ROOT / 'contracts' / 'fixtures' / 'event_flow.json').read_text(encoding='utf-8'))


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


def _msg(chat_id: int, text: str, *, message_id: int = 100) -> dict[str, Any]:
    return {'message': {'message_id': message_id, 'chat': {'id': chat_id}, 'text': text}}


def _cb(cb_id: str, chat_id: int, message_id: int, data: str) -> dict[str, Any]:
    return {'callback_query': {'id': cb_id, 'data': data, 'message': {'message_id': message_id, 'chat': {'id': chat_id}}}}


class TestBotFollowUpConfirmations(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = Settings(
            quarantine_log_path=str(Path(self._tmp.name) / 'quarantine.jsonl'),
            llm_review_mode='mock',
            api_tokens={
                'tok-bot': TokenInfo('bot1', 'bot', frozenset({'H01'})),
                'tok-svc': TokenInfo('svc1', 'service', frozenset({'*'})),
            },
            telegram_chat_homes={
                '9001': TelegramChatTarget('H01', 'R01'),
                '9002': TelegramChatTarget('H01', 'R01'),
                '9999': TelegramChatTarget('H02', 'R01'),
            },
        )
        self.db = Database(':memory:')
        self.db.init_schema()
        self.seed_ids = seed_fixtures(self.db, self.settings)
        self.app = create_app(self.settings, self.db)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.api = BackendApiClient('http://testserver', 'tok-bot', client=self.client)
        self.tg = _FakeTelegram()
        self.router = BotRouter(
            self.settings,
            self.api,
            self.tg,
            now_fn=lambda: '2026-11-26T01:02:30.000Z',
        )
        self.svc_hdr = {'Authorization': 'Bearer tok-svc'}

    def tearDown(self) -> None:
        self.client.close()
        self.db.close()
        self._tmp.cleanup()

    def _create_llm_question(self, *, ml_label: str, question: str) -> str:
        ev_id = self.client.post(
            '/internal/v1/events', headers=self.svc_hdr, json=EVENT_FX['event_create_request']
        ).json()['event_id']
        ml_req = copy.deepcopy(EVENT_FX['prediction_create_request'])
        ml_req['source_label'] = ml_label
        ml_id = self.client.post(
            f'/internal/v1/events/{ev_id}/predictions', headers=self.svc_hdr, json=ml_req
        ).json()['prediction_id']
        llm_req = copy.deepcopy(EVENT_FX['llm_prediction_request'])
        llm_req['review_of_prediction_id'] = ml_id
        llm_req['follow_up_question'] = question
        return self.client.post(
            f'/internal/v1/events/{ev_id}/predictions', headers=self.svc_hdr, json=llm_req
        ).json()['prediction_id']

    def test_callback_data_fits_telegram_64_byte_limit_for_all_kinds(self) -> None:
        pred_id = 'P_1234567890abcdef'
        for kind in ('occupancy', 'yes_no', 'source'):
            kb = followup_question_keyboard(pred_id, kind)  # type: ignore[arg-type]
            for row in kb['inline_keyboard']:
                for btn in row:
                    self.assertLessEqual(len(btn['callback_data'].encode('utf-8')), 64, btn['callback_data'])
        self.assertEqual(classify_question('Lúc đó có bao nhiêu người trong phòng?', 'occupied_room'), 'occupancy')
        self.assertEqual(classify_question('Lúc đó có ai đang chiên xào không?', 'frying'), 'yes_no')
        self.assertEqual(classify_question('Lúc đó trong phòng đang có hoạt động gì?', 'unknown'), 'source')
        self.assertEqual(
            classify_question('Có thêm thông tin gì về tình huống xảy ra không?', 'occupied_room'), 'source'
        )
        self.assertEqual(
            classify_question('Người dùng có thể cung cấp thêm thông tin về ngữ cảnh không?', 'frying'), 'source'
        )
        self.assertEqual(classify_question('Bạn có biết có ai trong phòng không?', 'unknown'), 'source')

    def test_dispatch_range_answer_and_multi_member_conflict(self) -> None:
        llm_id = self.seed_ids['prediction_llm_id']

        # First dispatch sends to both H01/R01 chats (9001 & 9002), NOT H02 (9999).
        sent = self.router.dispatch_pending_followups()
        self.assertEqual(sent, 2)
        self.assertEqual({m['chat_id'] for m in self.tg.sent}, {'9001', '9002'})
        self.assertIn('bao nhiêu người', self.tg.sent[0]['text'])

        # Second dispatch does not duplicate notifications.
        self.assertEqual(self.router.dispatch_pending_followups(), 0)

        # Member 1 (9001) taps range button "4-6".
        self.router.handle_update(_cb('cb-r1', 9001, 50, f'cf:{llm_id}:r:4-6'))
        self.assertIn('✅ Đã ghi nhận phản hồi', self.tg.edited[-1]['text'])
        self.assertIn('4–6 người', self.tg.edited[-1]['text'])

        # Stored in backend cleanly.
        stored = self.api.get_prediction_confirmation(llm_id)
        self.assertEqual(stored['confirmation']['answer'], '4-6')
        self.assertIsNone(stored['confirmation']['context_patch'])

        # Member 2 (9002) taps "7-10" later -> backend returns 409, Bot politely displays existing answer.
        self.router.handle_update(_cb('cb-r2', 9002, 51, f'cf:{llm_id}:r:7-10'))
        self.assertIn('đã được thành viên khác xác nhận', self.tg.edited[-1]['text'])
        self.assertIn('4–6 người', self.tg.edited[-1]['text'])

    def test_exact_number_input_back_button_and_questions_command(self) -> None:
        llm_id = self.seed_ids['prediction_llm_id']

        # /questions shows the pending question on demand.
        self.router.handle_update(_msg(9001, '/questions'))
        self.assertIn('bao nhiêu người', self.tg.sent[-1]['text'])

        # Tap "Nhập số cụ thể" then "Quay lại" cancels input cleanly.
        self.router.handle_update(_cb('cb-ask1', 9001, 70, f'cf:{llm_id}:asknum'))
        self.assertIn('Nhập số nguyên cụ thể', self.tg.edited[-1]['text'])
        self.router.handle_update(_cb('cb-back', 9001, 70, f'cf:{llm_id}:back'))
        self.assertIn('bao nhiêu người', self.tg.edited[-1]['text'])

        # Tap "Nhập số cụ thể" again, send invalid text, then send exact number "5".
        self.router.handle_update(_cb('cb-ask2', 9001, 70, f'cf:{llm_id}:asknum'))
        self.router.handle_update(_msg(9001, 'khoảng 5', message_id=201))
        self.assertIn('Vui lòng nhập một số nguyên', self.tg.sent[-1]['text'])

        self.router.handle_update(_msg(9001, '5', message_id=202))
        self.assertIn('✅ Đã ghi nhận phản hồi', self.tg.sent[-1]['text'])
        self.assertIn('5 người', self.tg.sent[-1]['text'])

        stored = self.api.get_prediction_confirmation(llm_id)['confirmation']
        self.assertIs(type(stored['answer']), int)
        self.assertEqual(stored['answer'], 5)
        self.assertEqual(stored['context_patch'], {'occupancy': 5})

        # /questions now reports no pending questions.
        self.router.handle_update(_msg(9001, '/questions'))
        self.assertIn('không có câu hỏi xác nhận nào đang chờ', self.tg.sent[-1]['text'])

    def test_yes_no_outdoor_context_and_generic_source_buttons(self) -> None:
        # Mark seeded question answered first so only new questions are dispatched.
        self.api.submit_prediction_confirmation(self.seed_ids['prediction_llm_id'], answer='1-3')

        pred_fry = self._create_llm_question(ml_label='frying', question='Lúc đó có ai đang chiên xào không?')
        pred_out = self._create_llm_question(
            ml_label='outdoor_inflow', question='Lúc đó cửa sổ hoặc cửa ra vào có mở không?'
        )
        pred_gen = self._create_llm_question(ml_label='unknown', question='Lúc đó trong phòng đang có hoạt động gì?')

        self.assertEqual(self.router.dispatch_pending_followups(), 6)  # 3 questions x 2 chats in H01/R01

        # Yes on frying -> answer=True, confirmed_source_label='frying'.
        self.router.handle_update(_cb('cb-fry', 9001, 80, f'cf:{pred_fry}:b:1'))
        conf_fry = self.api.get_prediction_confirmation(pred_fry)['confirmation']
        self.assertIs(conf_fry['answer'], True)
        self.assertEqual(conf_fry['confirmed_source_label'], 'frying')

        # No on outdoor_inflow -> answer=False, both openings closed.
        self.router.handle_update(_cb('cb-out', 9001, 81, f'cf:{pred_out}:b:0'))
        conf_out = self.api.get_prediction_confirmation(pred_out)['confirmation']
        self.assertIs(conf_out['answer'], False)
        self.assertEqual(conf_out['context_patch'], {'window_open': False, 'door_open': False})

        # Source picker on generic question -> answer='incense', confirmed_source_label='incense'.
        self.router.handle_update(_cb('cb-gen', 9001, 82, f'cf:{pred_gen}:s:incense'))
        conf_gen = self.api.get_prediction_confirmation(pred_gen)['confirmation']
        self.assertEqual(conf_gen['answer'], 'incense')
        self.assertEqual(conf_gen['confirmed_source_label'], 'incense')

    def test_poller_on_tick_runs_and_isolates_errors(self) -> None:
        ticks = [0]

        class _StubTg:
            def get_updates(self, *, offset: int | None = None, timeout_s: int = 25) -> list[dict[str, Any]]:
                return []

        def flaky_tick() -> None:
            ticks[0] += 1
            if ticks[0] == 1:
                raise RuntimeError('transient tick failure')

        poller = TelegramPoller(_StubTg(), self.router, poll_timeout_s=1, on_tick=flaky_tick)  # type: ignore[arg-type]
        self.assertEqual(poller.poll_once(), 0)
        self.assertEqual(poller.poll_once(), 0)
        self.assertEqual(ticks[0], 2)

    def test_dispatch_sends_questions_in_chronological_ascending_order(self) -> None:
        self.api.submit_prediction_confirmation(self.seed_ids['prediction_llm_id'], answer='1-3')

        def _make_timed_question(start_at: str, detected_at: str, as_of: str, question: str) -> str:
            ev_req = copy.deepcopy(EVENT_FX['event_create_request'])
            ev_req['start_at'] = start_at
            ev_req['detected_at'] = detected_at
            ev_id = self.client.post('/internal/v1/events', headers=self.svc_hdr, json=ev_req).json()['event_id']
            ml_req = copy.deepcopy(EVENT_FX['prediction_create_request'])
            ml_req['as_of'] = as_of
            ml_req['features']['as_of'] = as_of
            ml_req['source_label'] = 'frying'
            ml_id = self.client.post(
                f'/internal/v1/events/{ev_id}/predictions', headers=self.svc_hdr, json=ml_req
            ).json()['prediction_id']
            llm_req = copy.deepcopy(EVENT_FX['llm_prediction_request'])
            llm_req['as_of'] = as_of
            llm_req['features']['as_of'] = as_of
            llm_req['review_of_prediction_id'] = ml_id
            llm_req['follow_up_question'] = question
            return self.client.post(
                f'/internal/v1/events/{ev_id}/predictions', headers=self.svc_hdr, json=llm_req
            ).json()['prediction_id']

        # Create events out of order (newer first, older second) to ensure ascending sort by as_of.
        _make_timed_question(
            '2026-12-14T14:20:00.000Z', '2026-12-14T14:20:03.000Z', '2026-12-14T14:20:33.000Z', 'Câu hỏi thứ hai?'
        )
        _make_timed_question(
            '2026-12-14T14:10:00.000Z', '2026-12-14T14:10:03.000Z', '2026-12-14T14:10:33.000Z', 'Câu hỏi thứ nhất?'
        )
        _make_timed_question(
            '2026-12-14T14:30:00.000Z', '2026-12-14T14:30:03.000Z', '2026-12-14T14:30:33.000Z', 'Câu hỏi thứ ba?'
        )

        self.router.dispatch_pending_followups()
        msgs_for_9001 = [m['text'] for m in self.tg.sent if m['chat_id'] == '9001']
        self.assertEqual(len(msgs_for_9001), 3)
        self.assertIn('Câu hỏi thứ nhất?', msgs_for_9001[0])
        self.assertIn('Câu hỏi thứ hai?', msgs_for_9001[1])
        self.assertIn('Câu hỏi thứ ba?', msgs_for_9001[2])


if __name__ == '__main__':
    unittest.main()

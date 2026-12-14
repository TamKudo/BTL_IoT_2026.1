"""LLM follow-up question keyboards, dispatcher, and confirmation formatting for Telegram Bot."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

from backend.app.core.config import Settings
from backend.app.core.logging_utils import get_logger
from backend.bot.api_client import BackendApiClient, BackendApiError
from backend.bot.keyboards import SOURCE_LABELS_VI, format_vn_time, source_label_vi

logger = get_logger('bot.confirmations')

QuestionKind = Literal['occupancy', 'yes_no', 'source']

MAIN_EMISSION_SOURCES: tuple[str, ...] = (
    'incense',
    'frying',
    'boiling',
    'mosquito_incense',
    'cleaning',
    'occupied_room',
    'outdoor_inflow',
    'unknown',
)
_YES_NO_CANDIDATES = frozenset({'incense', 'frying', 'boiling', 'mosquito_incense', 'cleaning', 'outdoor_inflow'})
_GENERIC_SOURCE_PHRASES: tuple[str, ...] = (
    'hoạt động gì',
    'nguồn nào',
    'thông tin',
    'ngữ cảnh',
    'tình huống',
    'đang làm gì',
)
_RANGE_OPTIONS: tuple[tuple[str, str], ...] = (
    ('1-3', '1–3 người'),
    ('4-6', '4–6 người'),
    ('7-10', '7–10 người'),
    ('>10', 'Trên 10 người'),
)


@dataclass(frozen=True)
class PendingQuestion:
    prediction_id: str
    event_id: str
    home_id: str
    room_id: str
    as_of: str
    question: str
    explanation: str | None
    ml_candidate: str | None
    kind: QuestionKind


def classify_question(question: str, ml_candidate: str | None = None) -> QuestionKind:
    """Classify an LLM follow-up question to pick the most convenient quick-reply buttons."""
    lowered = question.strip().lower()
    if 'bao nhiêu người' in lowered or 'số người' in lowered or (ml_candidate == 'occupied_room' and 'người' in lowered):
        return 'occupancy'
    if any(phrase in lowered for phrase in _GENERIC_SOURCE_PHRASES):
        return 'source'
    if ml_candidate in {None, 'unknown', 'mixed'}:
        return 'source'
    if lowered.endswith(('không?', 'không', 'chưa?', 'chưa')) or ml_candidate in _YES_NO_CANDIDATES:
        return 'yes_no'
    return 'source'


def followup_question_keyboard(prediction_id: str, kind: QuestionKind) -> dict[str, Any]:
    """Build inline buttons keeping every callback_data safely within Telegram's 64-byte limit."""
    if kind == 'occupancy':
        return {
            'inline_keyboard': [
                [
                    {'text': '0 người', 'callback_data': f'cf:{prediction_id}:n:0'},
                    {'text': '1–3 người', 'callback_data': f'cf:{prediction_id}:r:1-3'},
                    {'text': '4–6 người', 'callback_data': f'cf:{prediction_id}:r:4-6'},
                ],
                [
                    {'text': '7–10 người', 'callback_data': f'cf:{prediction_id}:r:7-10'},
                    {'text': 'Trên 10', 'callback_data': f'cf:{prediction_id}:r:>10'},
                ],
                [
                    {'text': '⌨️ Nhập số cụ thể', 'callback_data': f'cf:{prediction_id}:asknum'},
                    {'text': '❓ Không rõ', 'callback_data': f'cf:{prediction_id}:r:unknown'},
                ],
            ]
        }
    if kind == 'yes_no':
        return {
            'inline_keyboard': [
                [
                    {'text': '✅ Có', 'callback_data': f'cf:{prediction_id}:b:1'},
                    {'text': '❌ Không', 'callback_data': f'cf:{prediction_id}:b:0'},
                    {'text': '❓ Không rõ', 'callback_data': f'cf:{prediction_id}:r:unknown'},
                ]
            ]
        }
    rows: list[list[dict[str, str]]] = []
    for idx in range(0, len(MAIN_EMISSION_SOURCES), 2):
        pair = MAIN_EMISSION_SOURCES[idx : idx + 2]
        rows.append([{'text': source_label_vi(code), 'callback_data': f'cf:{prediction_id}:s:{code}'} for code in pair])
    return {'inline_keyboard': rows}


def number_prompt_keyboard(prediction_id: str) -> dict[str, Any]:
    return {
        'inline_keyboard': [
            [{'text': '⬅️ Quay lại nút chọn nhanh', 'callback_data': f'cf:{prediction_id}:back'}],
        ]
    }


def format_answer_vi(answer: bool | int | str, *, kind: QuestionKind | None = None) -> str:
    if isinstance(answer, bool):
        return 'Có' if answer else 'Không'
    if isinstance(answer, int):
        return f'{answer} người' if kind == 'occupancy' else str(answer)
    if answer == 'unknown':
        return 'Không rõ'
    for raw, label in _RANGE_OPTIONS:
        if answer == raw:
            return label
    if answer in SOURCE_LABELS_VI:
        return source_label_vi(answer)
    return answer


def format_followup_question_text(item: PendingQuestion) -> str:
    lines = [
        f'🤖 Hệ thống cần bạn xác nhận thêm ({item.home_id} / {item.room_id})',
        f'• Thời điểm: {format_vn_time(item.as_of)}',
    ]
    if item.ml_candidate:
        lines.append(f'• Gợi ý ban đầu: {source_label_vi(item.ml_candidate)}')
    if item.explanation:
        lines.append(f'• Nhận định: {item.explanation}')
    lines.append(f'\n❓ {item.question}')
    return '\n'.join(lines)


def format_confirmation_saved_text(
    item: PendingQuestion | None,
    answer: bool | int | str,
    *,
    already_confirmed: bool = False,
) -> str:
    kind = item.kind if item is not None else None
    ans_txt = format_answer_vi(answer, kind=kind)
    header = (
        'ℹ️ Câu hỏi này đã được thành viên khác xác nhận trước đó.'
        if already_confirmed
        else '✅ Đã ghi nhận phản hồi xác nhận của bạn!'
    )
    lines = [header]
    if item is not None:
        lines.append(f'• Câu hỏi: {item.question}')
    lines.append(f'• Câu trả lời: {ans_txt}')
    return '\n'.join(lines)


def build_confirmation_payload(
    item: PendingQuestion | None,
    action: str,
    raw_value: str,
) -> tuple[bool | int | str, str | None, dict[str, Any] | None] | None:
    """Parse callback action into (answer, confirmed_source_label, context_patch)."""
    if action == 'n' and raw_value.isdigit():
        num = int(raw_value)
        ctx = {'occupancy': num} if (item is None or item.kind == 'occupancy') else None
        return num, None, ctx
    if action == 'r' and raw_value in {'1-3', '4-6', '7-10', '>10', 'unknown'}:
        return raw_value, None, None
    if action == 'b' and raw_value in {'0', '1'}:
        ans_bool = raw_value == '1'
        confirmed = item.ml_candidate if (ans_bool and item is not None and item.ml_candidate in _YES_NO_CANDIDATES) else None
        ctx: dict[str, Any] | None = None
        if item is not None:
            q_low = item.question.lower()
            if 'cửa sổ' in q_low and 'cửa ra vào' not in q_low:
                ctx = {'window_open': ans_bool}
            elif not ans_bool and 'cửa sổ' in q_low and 'cửa ra vào' in q_low:
                ctx = {'window_open': False, 'door_open': False}
        return ans_bool, confirmed, ctx
    if action == 's' and raw_value in MAIN_EMISSION_SOURCES:
        return raw_value, raw_value, None
    return None


class FollowUpTracker:
    """Polls Backend /api/v1/events for unanswered LLM follow-up questions and dispatches them once."""

    def __init__(self, settings: Settings, api: BackendApiClient) -> None:
        self._settings = settings
        self._api = api
        self._notified: set[str] = set()
        self.pending: dict[str, PendingQuestion] = {}

    def _chats_by_room(self) -> dict[tuple[str, str], list[str]]:
        grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
        for chat_id, target in self._settings.telegram_chat_homes.items():
            grouped[(target.home_id, target.room_id)].append(chat_id)
        return grouped

    def find_unanswered_for_room(self, home_id: str, room_id: str, *, include_notified: bool = False) -> list[PendingQuestion]:
        events = self._api.list_events(home_id=home_id, room_id=room_id, limit=10)
        found: list[PendingQuestion] = []
        for summary in reversed(events):
            event_id = summary.get('event_id')
            if not event_id:
                continue
            detail = self._api.get_event(event_id)
            preds = detail.get('predictions') or []
            by_id = {p.get('prediction_id'): p for p in preds if p.get('prediction_id')}
            for pred in preds:
                pred_id = pred.get('prediction_id')
                question = pred.get('follow_up_question')
                if pred.get('method') != 'llm' or not pred_id or not isinstance(question, str) or not question.strip():
                    continue
                if not include_notified and pred_id in self._notified:
                    continue
                conf_resp = self._api.get_prediction_confirmation(pred_id)
                if conf_resp.get('confirmation') is not None:
                    self._notified.add(pred_id)
                    self.pending.pop(pred_id, None)
                    continue
                orig = by_id.get(pred.get('review_of_prediction_id'))
                ml_cand = orig.get('source_label') if isinstance(orig, dict) else None
                item = PendingQuestion(
                    prediction_id=pred_id,
                    event_id=event_id,
                    home_id=detail['home_id'],
                    room_id=detail['room_id'],
                    as_of=pred['as_of'],
                    question=question.strip(),
                    explanation=pred.get('explanation'),
                    ml_candidate=ml_cand,
                    kind=classify_question(question, ml_cand),
                )
                self.pending[pred_id] = item
                found.append(item)
        found.sort(key=lambda item: (item.as_of, item.prediction_id))
        return found

    def dispatch_all(self, send_fn: Any) -> int:
        sent_count = 0
        for (home_id, room_id), chat_ids in self._chats_by_room().items():
            try:
                items = self.find_unanswered_for_room(home_id, room_id, include_notified=False)
            except BackendApiError as exc:
                logger.warning('Failed polling follow-up questions for %s/%s: %s', home_id, room_id, exc.message)
                continue
            for item in items:
                text = format_followup_question_text(item)
                markup = followup_question_keyboard(item.prediction_id, item.kind)
                delivered = False
                for chat_id in chat_ids:
                    try:
                        send_fn(chat_id, text, reply_markup=markup)
                        delivered = True
                        sent_count += 1
                    except Exception:
                        logger.exception('Failed sending follow-up question pred=%s', item.prediction_id)
                if delivered:
                    self._notified.add(item.prediction_id)
        return sent_count

    def mark_answered(self, prediction_id: str) -> None:
        self._notified.add(prediction_id)
        self.pending.pop(prediction_id, None)

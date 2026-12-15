"""Command and inline-keyboard callback router for Telegram Bot (F3)."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from backend.app.core.config import Settings, TelegramChatTarget
from backend.app.core.db import now_utc_iso
from backend.bot.api_client import BackendApiClient, BackendApiError
from backend.bot.confirmations import (
    FollowUpTracker,
    build_confirmation_payload,
    followup_question_keyboard,
    format_confirmation_saved_text,
    format_followup_question_text,
    number_prompt_keyboard,
)
from backend.bot.keyboards import (
    SELECTABLE_SOURCES,
    LabelDraft,
    active_sessions_keyboard,
    context_draft_keyboard,
    draft_occupancy_keyboard,
    draft_occupancy_number_keyboard,
    format_active_list_text,
    format_context_summary,
    format_draft_text,
    format_duration,
    format_history_list_text,
    format_session_detail_text,
    format_status_text,
    format_vn_time,
    history_edit_keyboard,
    history_list_keyboard,
    main_menu_keyboard,
    session_actions_keyboard,
    source_label_vi,
    source_picker_keyboard,
)

_BOOL_FIELDS = frozenset({'door_open', 'window_open', 'fan_on', 'hood_on'})
_MAX_OCCUPANCY = 1000


class TelegramSender(Protocol):
    def send_message(self, chat_id: str, text: str, reply_markup: dict[str, Any] | None = None) -> None: ...

    def edit_message_text(
        self, chat_id: str, message_id: int, text: str, reply_markup: dict[str, Any] | None = None
    ) -> None: ...

    def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None: ...


def _next_tri(val: bool | None) -> bool | None:
    return True if val is None else (False if val is True else None)


class BotRouter:
    """Stateful-per-chat router handling Telegram updates against Backend /api/v1."""

    def __init__(
        self,
        settings: Settings,
        api: BackendApiClient,
        tg: TelegramSender,
        *,
        now_fn: Callable[[], str] | None = None,
    ) -> None:
        self._settings = settings
        self._api = api
        self._tg = tg
        self._now_utc = now_fn or now_utc_iso
        self._drafts: dict[str, LabelDraft] = {}
        self._followups = FollowUpTracker(settings, api)
        self._awaiting_number: dict[str, tuple[str, int | None]] = {}
        self._awaiting_draft_occ: dict[str, int | None] = {}

    def dispatch_pending_followups(self) -> int:
        return self._followups.dispatch_all(self._tg.send_message)

    def _reply(
        self, chat_id: str, text: str, reply_markup: dict[str, Any] | None = None, *, message_id: int | None = None
    ) -> None:
        if message_id is not None:
            self._tg.edit_message_text(chat_id, message_id, text, reply_markup=reply_markup)
        else:
            self._tg.send_message(chat_id, text, reply_markup=reply_markup)

    def _reply_error(self, chat_id: str, prefix: str, exc: BackendApiError, message_id: int | None) -> None:
        self._reply(chat_id, f'❌ {prefix}: {exc.message}', reply_markup=main_menu_keyboard(), message_id=message_id)

    def _refresh_draft(
        self, chat_id: str, target: TelegramChatTarget, draft: LabelDraft, message_id: int | None
    ) -> None:
        self._reply(
            chat_id,
            format_draft_text(target, draft),
            reply_markup=context_draft_keyboard(draft),
            message_id=message_id,
        )

    def _deny_unauthorized(self, chat_id: str) -> None:
        self._tg.send_message(
            chat_id,
            f'🔒 Tài khoản Telegram này chưa được cấp quyền gắn với phòng nào.\n'
            f'Mã chat_id của bạn: {chat_id}\n'
            'Vui lòng thêm vào cấu hình TELEGRAM_CHAT_HOMES_JSON trong file .env rồi khởi động lại Bot.',
        )

    def handle_update(self, update: dict[str, Any]) -> None:
        if 'callback_query' in update:
            self._handle_callback(update['callback_query'])
        elif 'message' in update:
            self._handle_message(update['message'])

    def _handle_message(self, msg: dict[str, Any]) -> None:
        chat = msg.get('chat') or {}
        if 'id' not in chat:
            return
        chat_id = str(chat['id'])
        target = self._settings.telegram_chat_homes.get(chat_id)
        if target is None:
            self._deny_unauthorized(chat_id)
            return

        text = str(msg.get('text') or '').strip()
        cmd = text.split()[0].split('@')[0].lower() if text.startswith('/') else ''
        if cmd:
            self._awaiting_number.pop(chat_id, None)
            self._awaiting_draft_occ.pop(chat_id, None)
        elif chat_id in self._awaiting_draft_occ:
            self._handle_draft_occ_reply(chat_id, target, text)
            return
        elif chat_id in self._awaiting_number:
            self._handle_number_reply(chat_id, msg, text)
            return

        if cmd in {'/start', '/help'}:
            welcome = (
                f'👋 Xin chào! Bot gán nhãn chất lượng không khí ({target.home_id} / {target.room_id}).\n'
                '• /new — Bắt đầu ghi nhận hoạt động mới\n'
                '• /active — Xem & kết thúc các phiên đang mở\n'
                '• /history — Xem 5 phiên gần nhất & sửa nhãn\n'
                '• /questions — Xem câu hỏi xác nhận đang chờ từ hệ thống\n'
                '• /status — Xem trạng thái nút ESP32 & số đo mới nhất'
            )
            self._tg.send_message(chat_id, welcome, reply_markup=main_menu_keyboard())
        elif cmd == '/new':
            self._open_new_picker(chat_id, target)
        elif cmd == '/active':
            self._show_active(chat_id, target)
        elif cmd == '/history':
            self._show_history(chat_id, target)
        elif cmd == '/questions':
            self._show_pending_questions(chat_id, target)
        elif cmd == '/status':
            self._show_status(chat_id, target)
        else:
            self._tg.send_message(
                chat_id,
                'Vui lòng chọn thao tác bên dưới hoặc dùng /new, /active, /history, /questions, /status.',
                reply_markup=main_menu_keyboard(),
            )

    def _open_new_picker(self, chat_id: str, target: TelegramChatTarget, *, message_id: int | None = None) -> None:
        self._drafts.pop(chat_id, None)
        self._awaiting_draft_occ.pop(chat_id, None)
        self._reply(
            chat_id,
            f'📌 Chọn nguồn phát thải đang diễn ra tại {target.home_id} / {target.room_id}:',
            reply_markup=source_picker_keyboard(),
            message_id=message_id,
        )

    def _handle_callback(self, cb: dict[str, Any]) -> None:
        cb_id = str(cb.get('id', ''))
        msg = cb.get('message') or {}
        chat = msg.get('chat') or {}
        if 'id' not in chat:
            return
        chat_id = str(chat['id'])
        message_id: int | None = msg.get('message_id')
        data = str(cb.get('data') or '')
        self._tg.answer_callback_query(cb_id)

        target = self._settings.telegram_chat_homes.get(chat_id)
        if target is None:
            self._deny_unauthorized(chat_id)
            return

        if data == 'menu:new':
            self._open_new_picker(chat_id, target, message_id=message_id)
        elif data == 'menu:active':
            self._show_active(chat_id, target, message_id=message_id)
        elif data == 'menu:history':
            self._show_history(chat_id, target, message_id=message_id)
        elif data == 'menu:status':
            self._show_status(chat_id, target, message_id=message_id)
        elif data.startswith('new_src:'):
            code = data.split(':', 1)[1]
            if code in SELECTABLE_SOURCES:
                self._drafts[chat_id] = LabelDraft(source_label=code)
                self._refresh_draft(chat_id, target, self._drafts[chat_id], message_id)
        elif data.startswith('draft:'):
            self._handle_draft_action(chat_id, target, data, cb_id, message_id)
        elif data.startswith(('end:', 'can:')):
            parts = data.split(':', 2)
            if len(parts) == 3 and parts[2].isdigit():
                self._finish_session(chat_id, target, parts[0], parts[1], int(parts[2]), message_id)
        elif data.startswith(('his:', 'hsrc:', 'esrc:', 'hqual:')):
            self._handle_history_callback(chat_id, target, data, message_id)
        elif data.startswith('cf:'):
            self._handle_confirmation_callback(chat_id, data, cb_id, message_id)

    def _handle_draft_action(
        self, chat_id: str, target: TelegramChatTarget, data: str, cb_id: str, message_id: int | None
    ) -> None:
        if data == 'draft:cancel':
            self._drafts.pop(chat_id, None)
            self._awaiting_draft_occ.pop(chat_id, None)
            self._reply(chat_id, '❌ Đã hủy thao tác tạo phiên nhãn.', reply_markup=main_menu_keyboard(), message_id=message_id)
            return
        draft = self._drafts.get(chat_id)
        if draft is None:
            self._awaiting_draft_occ.pop(chat_id, None)
            self._reply(
                chat_id, '⚠️ Phiên nháp đã kết thúc hoặc hết hạn. Bấm /new để tạo mới.', reply_markup=main_menu_keyboard(), message_id=message_id
            )
            return
        if data.startswith('draft:toggle:'):
            self._awaiting_draft_occ.pop(chat_id, None)
            field = data.split(':', 2)[2]
            if field in _BOOL_FIELDS:
                setattr(draft, field, _next_tri(getattr(draft, field)))
            self._refresh_draft(chat_id, target, draft, message_id)
        elif data == 'draft:occ':
            self._awaiting_draft_occ.pop(chat_id, None)
            cur = 'chưa rõ' if draft.occupancy is None else f'{draft.occupancy} người'
            self._reply(
                chat_id,
                f'👥 Chọn số người trong phòng ({target.home_id} / {target.room_id}) — hiện tại: {cur}.\n'
                'Chọn nhanh bên dưới hoặc bấm "Nhập số cụ thể":',
                reply_markup=draft_occupancy_keyboard(),
                message_id=message_id,
            )
        elif data == 'draft:occ:back':
            self._awaiting_draft_occ.pop(chat_id, None)
            self._refresh_draft(chat_id, target, draft, message_id)
        elif data == 'draft:occ:none':
            self._awaiting_draft_occ.pop(chat_id, None)
            draft.occupancy = None
            self._refresh_draft(chat_id, target, draft, message_id)
        elif data == 'draft:occ:asknum':
            self._awaiting_number.pop(chat_id, None)
            self._awaiting_draft_occ[chat_id] = message_id
            self._reply(
                chat_id,
                '⌨️ Nhập số người trong phòng (số nguyên từ 0 đến 1000, ví dụ: 7) và gửi lại trong khung chat:',
                reply_markup=draft_occupancy_number_keyboard(),
                message_id=message_id,
            )
        elif data.startswith('draft:occ:'):
            raw_num = data.split(':', 2)[2]
            if raw_num.isdigit() and int(raw_num) <= _MAX_OCCUPANCY:
                self._awaiting_draft_occ.pop(chat_id, None)
                draft.occupancy = int(raw_num)
                self._refresh_draft(chat_id, target, draft, message_id)
        elif data == 'draft:qual':
            self._awaiting_draft_occ.pop(chat_id, None)
            draft.label_quality = 'uncertain' if draft.label_quality == 'confirmed' else 'confirmed'
            self._refresh_draft(chat_id, target, draft, message_id)
        elif data == 'draft:confirm':
            self._awaiting_draft_occ.pop(chat_id, None)
            self._confirm_draft(chat_id, target, draft, cb_id, message_id)

    def _handle_draft_occ_reply(self, chat_id: str, target: TelegramChatTarget, text: str) -> None:
        draft = self._drafts.get(chat_id)
        if draft is None:
            self._awaiting_draft_occ.pop(chat_id, None)
            self._tg.send_message(
                chat_id,
                '⚠️ Phiên nháp đã kết thúc hoặc hết hạn. Bấm /new để tạo mới.',
                reply_markup=main_menu_keyboard(),
            )
            return
        if not text.isdigit() or int(text) > _MAX_OCCUPANCY:
            self._tg.send_message(
                chat_id,
                '⚠️ Vui lòng nhập một số nguyên từ 0 đến 1000 (ví dụ: 7), hoặc bấm nút bên dưới để chọn nhanh.',
                reply_markup=draft_occupancy_number_keyboard(),
            )
            return
        draft.occupancy = int(text)
        self._awaiting_draft_occ.pop(chat_id, None)
        self._refresh_draft(chat_id, target, draft, None)

    def _confirm_draft(
        self, chat_id: str, target: TelegramChatTarget, draft: LabelDraft, cb_id: str, message_id: int | None
    ) -> None:
        try:
            created = self._api.create_label(
                home_id=target.home_id,
                room_id=target.room_id,
                source_label=draft.source_label,
                start_at=self._now_utc(),
                context=draft.to_context_dict(),
                label_quality=draft.label_quality,
                idempotency_key=f'tg-cb-{cb_id}' if cb_id else None,
            )
        except BackendApiError as exc:
            self._reply_error(chat_id, 'Không thể tạo phiên nhãn', exc, message_id)
            return
        self._drafts.pop(chat_id, None)
        text = (
            f"✅ Đã bắt đầu phiên: {source_label_vi(created['source_label'])}\n"
            f"• Phòng: {created['home_id']} / {created['room_id']}\n"
            f"• Bắt đầu lúc: {format_vn_time(created['start_at'])}\n"
            f"• Ngữ cảnh: {format_context_summary(created.get('context') or {})}"
        )
        self._reply(chat_id, text, reply_markup=session_actions_keyboard(created['label_id'], created['revision']), message_id=message_id)

    def _finish_session(
        self, chat_id: str, target: TelegramChatTarget, action: str, label_id: str, revision: int, message_id: int | None
    ) -> None:
        try:
            if action == 'end':
                updated = self._api.patch_label(label_id, revision, state='completed', end_at=self._now_utc())
                dur = format_duration(updated['start_at'], updated['end_at'])
                msg = (
                    f"⏹ Đã kết thúc phiên: {source_label_vi(updated['source_label'])}\n"
                    f"• Thời gian: {format_vn_time(updated['start_at'])} → {format_vn_time(updated['end_at'])} ({dur})"
                )
            else:
                updated = self._api.patch_label(label_id, revision, state='cancelled')
                msg = f"🗑 Đã hủy phiên: {source_label_vi(updated['source_label'])} (mã {label_id})."
        except BackendApiError as exc:
            if exc.code == 'CONFLICT':
                self._show_active(
                    chat_id,
                    target,
                    message_id=message_id,
                    notice='⚠️ Phiên nhãn đã thay đổi ở nơi khác, đã tải lại danh sách mới nhất:\n',
                )
                return
            self._reply_error(chat_id, 'Không thể cập nhật phiên nhãn', exc, message_id)
            return
        self._reply(chat_id, msg, reply_markup=main_menu_keyboard(), message_id=message_id)

    def _show_active(
        self, chat_id: str, target: TelegramChatTarget, *, message_id: int | None = None, notice: str = ''
    ) -> None:
        try:
            labels = self._api.list_labels(home_id=target.home_id, room_id=target.room_id, limit=100)
        except BackendApiError as exc:
            self._reply_error(chat_id, 'Không lấy được danh sách phiên đang mở', exc, message_id)
            return
        active = [item for item in labels if item.get('state') == 'active']
        self._reply(
            chat_id, notice + format_active_list_text(target, active), reply_markup=active_sessions_keyboard(active), message_id=message_id
        )

    def _show_history(
        self, chat_id: str, target: TelegramChatTarget, *, message_id: int | None = None, notice: str = ''
    ) -> None:
        try:
            labels = self._api.list_labels(home_id=target.home_id, room_id=target.room_id, limit=5)
        except BackendApiError as exc:
            self._reply_error(chat_id, 'Không lấy được lịch sử phiên nhãn', exc, message_id)
            return
        self._reply(
            chat_id, notice + format_history_list_text(target, labels), reply_markup=history_list_keyboard(labels), message_id=message_id
        )

    def _handle_history_callback(
        self, chat_id: str, target: TelegramChatTarget, data: str, message_id: int | None
    ) -> None:
        parts = data.split(':')
        if parts[0] == 'his' and len(parts) == 2:
            try:
                labels = self._api.list_labels(home_id=target.home_id, room_id=target.room_id, limit=50)
            except BackendApiError as exc:
                self._reply_error(chat_id, 'Không tải được chi tiết phiên', exc, message_id)
                return
            found = next((x for x in labels if x.get('label_id') == parts[1]), None)
            if found is None:
                self._show_history(chat_id, target, message_id=message_id, notice='⚠️ Không tìm thấy phiên này (có thể đã bị hủy):\n')
                return
            self._reply(chat_id, format_session_detail_text(found), reply_markup=history_edit_keyboard(found), message_id=message_id)
        elif parts[0] == 'hsrc' and len(parts) == 3 and parts[2].isdigit():
            lid, rev = parts[1], parts[2]
            self._reply(
                chat_id,
                '🔄 Chọn loại nguồn mới để cập nhật cho phiên nhãn này:',
                reply_markup=source_picker_keyboard(prefix=f'esrc:{lid}:{rev}', cancel_cb=f'his:{lid}'),
                message_id=message_id,
            )
        elif parts[0] == 'esrc' and len(parts) == 4 and parts[2].isdigit() and parts[3] in SELECTABLE_SOURCES:
            self._apply_history_patch(chat_id, target, parts[1], int(parts[2]), {'source_label': parts[3]}, message_id)
        elif parts[0] == 'hqual' and len(parts) == 4 and parts[2].isdigit() and parts[3] in {'c', 'u'}:
            qual = 'confirmed' if parts[3] == 'c' else 'uncertain'
            self._apply_history_patch(chat_id, target, parts[1], int(parts[2]), {'label_quality': qual}, message_id)

    def _apply_history_patch(
        self, chat_id: str, target: TelegramChatTarget, label_id: str, revision: int, updates: dict[str, Any], message_id: int | None
    ) -> None:
        try:
            updated = self._api.patch_label(label_id, revision, **updates)
        except BackendApiError as exc:
            if exc.code == 'CONFLICT':
                self._show_history(
                    chat_id, target, message_id=message_id, notice='⚠️ Phiên nhãn đã thay đổi ở nơi khác (revision cũ), đã tải lại lịch sử:\n'
                )
                return
            self._reply_error(chat_id, 'Không thể sửa phiên nhãn', exc, message_id)
            return
        self._reply(
            chat_id, '✅ Đã cập nhật phiên nhãn!\n\n' + format_session_detail_text(updated), reply_markup=history_edit_keyboard(updated), message_id=message_id
        )

    def _show_status(self, chat_id: str, target: TelegramChatTarget, *, message_id: int | None = None) -> None:
        try:
            nodes = self._api.list_nodes(home_id=target.home_id)
            scoped = [n for n in nodes if n.get('room_id') == target.room_id] or nodes
            cards = [(self._api.get_node_status(n['node_id']), self._api.get_node_latest(n['node_id'])) for n in scoped]
        except BackendApiError as exc:
            self._reply_error(chat_id, 'Không lấy được trạng thái cảm biến', exc, message_id)
            return
        self._reply(chat_id, format_status_text(target, cards), reply_markup=main_menu_keyboard(), message_id=message_id)

    def _show_pending_questions(self, chat_id: str, target: TelegramChatTarget) -> None:
        try:
            items = self._followups.find_unanswered_for_room(target.home_id, target.room_id, include_notified=True)
        except BackendApiError as exc:
            self._reply_error(chat_id, 'Không tải được câu hỏi chờ xác nhận', exc, None)
            return
        if not items:
            self._tg.send_message(
                chat_id,
                f'✅ Hiện không có câu hỏi xác nhận nào đang chờ tại {target.home_id} / {target.room_id}.',
                reply_markup=main_menu_keyboard(),
            )
            return
        for item in items:
            self._tg.send_message(
                chat_id,
                format_followup_question_text(item),
                reply_markup=followup_question_keyboard(item.prediction_id, item.kind),
            )

    def _handle_confirmation_callback(
        self, chat_id: str, data: str, cb_id: str, message_id: int | None
    ) -> None:
        parts = data.split(':')
        if len(parts) < 3 or parts[0] != 'cf':
            return
        pred_id, action = parts[1], parts[2]
        item = self._followups.pending.get(pred_id)

        if item is None:
            try:
                existing = self._api.get_prediction_confirmation(pred_id).get('confirmation')
            except BackendApiError:
                existing = None
            if existing is not None:
                self._reply(
                    chat_id, format_confirmation_saved_text(None, existing['answer'], already_confirmed=True),
                    message_id=message_id,
                )
                return
            self._reply(chat_id, 'Câu hỏi chưa được tải hoặc đã trả lời. Gửi /questions để xem câu hỏi đang chờ.')
            return

        legacy_range = action == 'r' and len(parts) == 4 and parts[3] in {'1-3', '4-6', '7-10', '>10'}
        if (action == 'asknum' or legacy_range) and item.kind == 'occupancy':
            self._awaiting_draft_occ.pop(chat_id, None)
            self._awaiting_number[chat_id] = (pred_id, message_id)
            q_line = f'\n❓ {item.question}\n' if item is not None else '\n'
            self._reply(
                chat_id,
                f'⌨️ Nhập số nguyên cụ thể (ví dụ: 4) và gửi lại trong khung chat:{q_line}',
                reply_markup=number_prompt_keyboard(pred_id),
                message_id=message_id,
            )
            return

        if action == 'back':
            self._awaiting_number.pop(chat_id, None)
            if item is not None:
                self._reply(
                    chat_id,
                    format_followup_question_text(item),
                    reply_markup=followup_question_keyboard(pred_id, item.kind),
                    message_id=message_id,
                )
            else:
                self._reply(chat_id, 'Đã quay lại menu chính.', reply_markup=main_menu_keyboard(), message_id=message_id)
            return

        if len(parts) != 4:
            return
        parsed = build_confirmation_payload(item, action, parts[3])
        if parsed is None:
            self._reply(
                chat_id, 'Vui lòng dùng các lựa chọn đúng với câu hỏi:\n' + format_followup_question_text(item),
                reply_markup=followup_question_keyboard(pred_id, item.kind), message_id=message_id,
            )
            return
        answer, confirmed_label, ctx_patch = parsed
        self._submit_confirmation(
            chat_id,
            pred_id,
            answer=answer,
            confirmed_source_label=confirmed_label,
            context_patch=ctx_patch,
            idempotency_key=f'tg-cb-{cb_id}' if cb_id else None,
            message_id=message_id,
        )

    def _handle_number_reply(self, chat_id: str, msg: dict[str, Any], text: str) -> None:
        pred_id, _prompt_msg_id = self._awaiting_number[chat_id]
        if not text.isdigit() or int(text) > 1000:
            self._tg.send_message(
                chat_id,
                '⚠️ Vui lòng nhập một số nguyên từ 0 đến 1000 (ví dụ: 4), không nhập khoảng.',
                reply_markup=number_prompt_keyboard(pred_id),
            )
            return
        num = int(text)
        msg_id = msg.get('message_id')
        idem = f'tg-msg-{chat_id}-{msg_id}' if msg_id is not None else None
        self._submit_confirmation(
            chat_id,
            pred_id,
            answer=num,
            confirmed_source_label=None,
            context_patch={'occupancy': num},
            idempotency_key=idem,
            message_id=None,
        )

    def _submit_confirmation(
        self,
        chat_id: str,
        prediction_id: str,
        *,
        answer: bool | int | str,
        confirmed_source_label: str | None,
        context_patch: dict[str, Any] | None,
        idempotency_key: str | None,
        message_id: int | None,
    ) -> None:
        item = self._followups.pending.get(prediction_id)
        try:
            self._api.submit_prediction_confirmation(
                prediction_id,
                answer=answer,
                confirmed_source_label=confirmed_source_label,
                context_patch=context_patch,
                answered_at=self._now_utc(),
                idempotency_key=idempotency_key,
            )
        except BackendApiError as exc:
            if exc.code == 'CONFLICT':
                self._awaiting_number.pop(chat_id, None)
                self._followups.mark_answered(prediction_id)
                existing_ans: bool | int | str = answer
                try:
                    existing = self._api.get_prediction_confirmation(prediction_id).get('confirmation')
                    if isinstance(existing, dict) and 'answer' in existing:
                        existing_ans = existing['answer']
                except BackendApiError:
                    pass
                self._reply(
                    chat_id,
                    format_confirmation_saved_text(item, existing_ans, already_confirmed=True),
                    message_id=message_id,
                )
                return
            self._reply_error(chat_id, 'Không thể lưu phản hồi xác nhận', exc, message_id)
            return
        self._awaiting_number.pop(chat_id, None)
        self._followups.mark_answered(prediction_id)
        self._reply(chat_id, format_confirmation_saved_text(item, answer), message_id=message_id)

"""Vietnamese label mappings, time formatting (UTC+7), and Telegram inline keyboards."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from backend.app.core.config import TelegramChatTarget
from backend.app.core.db import parse_utc

VN_TZ = ZoneInfo('Asia/Ho_Chi_Minh')

SOURCE_LABELS_VI: dict[str, str] = {
    'incense': '🕯️ Thắp hương',
    'frying': '🍳 Chiên xào',
    'boiling': '🍲 Nấu canh / luộc',
    'mosquito_incense': '🦟 Hương muỗi',
    'cleaning': '🧼 Hóa chất tẩy rửa',
    'occupied_room': '👥 Đông người / bí phòng',
    'outdoor_inflow': '🌬️ Ngoài trời tràn vào',
    'background': '🍃 Mức nền',
    'unknown': '❓ Không chắc chắn',
    'mixed': '🔀 Nhiều nguồn đồng thời',
}

SELECTABLE_SOURCES: tuple[str, ...] = tuple(code for code in SOURCE_LABELS_VI if code != 'mixed')

_FLAG_VI: dict[str, str] = {
    'ok': '✅ OK',
    'warming_up': '⏳ Khởi động',
    'stale': '⚠️ Cũ',
    'error': '❌ Lỗi',
}


@dataclass
class LabelDraft:
    source_label: str
    door_open: bool | None = None
    window_open: bool | None = None
    fan_on: bool | None = None
    hood_on: bool | None = None
    occupancy: int | None = None
    label_quality: str = 'confirmed'

    def to_context_dict(self) -> dict[str, Any]:
        fields = ('door_open', 'window_open', 'fan_on', 'hood_on', 'occupancy')
        return {k: getattr(self, k) for k in fields if getattr(self, k) is not None}


def source_label_vi(code: str) -> str:
    return SOURCE_LABELS_VI.get(code, code)


def format_vn_time(iso_utc: str | None) -> str:
    if not iso_utc:
        return '—'
    dt_vn = parse_utc(iso_utc).astimezone(VN_TZ)
    return dt_vn.strftime('%H:%M:%S %d/%m')


def format_duration(start_iso: str, end_iso: str) -> str:
    total_s = max(0, int((parse_utc(end_iso) - parse_utc(start_iso)).total_seconds()))
    mins, secs = divmod(total_s, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f'{hours} giờ {mins} phút'
    if mins > 0:
        return f'{mins} phút {secs} giây'
    return f'{secs} giây'


def _tri_state(val: bool | None, true_txt: str, false_txt: str) -> str:
    return 'chưa rõ' if val is None else (true_txt if val else false_txt)


_CTX_BOOL_LABELS: tuple[tuple[str, str, str, str], ...] = (
    ('door_open', 'Cửa chính', 'mở', 'đóng'),
    ('window_open', 'Cửa sổ', 'mở', 'đóng'),
    ('fan_on', 'Quạt', 'bật', 'tắt'),
    ('hood_on', 'Hút mùi', 'bật', 'tắt'),
)


def format_context_summary(context: dict[str, Any]) -> str:
    parts = [
        f'{label}: {yes if context[key] else no}'
        for key, label, yes, no in _CTX_BOOL_LABELS
        if context.get(key) is not None
    ]
    if context.get('occupancy') is not None:
        parts.append(f"Số người: {context['occupancy']}")
    return ', '.join(parts) if parts else 'chưa chọn'


def main_menu_keyboard() -> dict[str, Any]:
    return {
        'inline_keyboard': [
            [{'text': '➕ Bắt đầu hoạt động', 'callback_data': 'menu:new'}],
            [
                {'text': '📋 Phiên đang mở', 'callback_data': 'menu:active'},
                {'text': '🕒 Lịch sử & Sửa', 'callback_data': 'menu:history'},
            ],
            [{'text': '📡 Trạng thái cảm biến', 'callback_data': 'menu:status'}],
        ]
    }


def source_picker_keyboard(prefix: str = 'new_src', cancel_cb: str = 'draft:cancel') -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    for idx in range(0, len(SELECTABLE_SOURCES), 2):
        pair = SELECTABLE_SOURCES[idx : idx + 2]
        rows.append([{'text': source_label_vi(code), 'callback_data': f'{prefix}:{code}'} for code in pair])
    rows.append([{'text': '❌ Hủy / Quay lại', 'callback_data': cancel_cb}])
    return {'inline_keyboard': rows}


def context_draft_keyboard(draft: LabelDraft) -> dict[str, Any]:
    occ_txt = 'chưa rõ' if draft.occupancy is None else str(draft.occupancy)
    qual_txt = '✅ Chắc chắn' if draft.label_quality == 'confirmed' else '⚠️ Chưa chắc'
    return {
        'inline_keyboard': [
            [
                {'text': f"🚪 Cửa chính: {_tri_state(draft.door_open, 'Mở', 'Đóng')}", 'callback_data': 'draft:toggle:door_open'},
                {'text': f"🪟 Cửa sổ: {_tri_state(draft.window_open, 'Mở', 'Đóng')}", 'callback_data': 'draft:toggle:window_open'},
            ],
            [
                {'text': f"🌀 Quạt: {_tri_state(draft.fan_on, 'Bật', 'Tắt')}", 'callback_data': 'draft:toggle:fan_on'},
                {'text': f"💨 Hút mùi: {_tri_state(draft.hood_on, 'Bật', 'Tắt')}", 'callback_data': 'draft:toggle:hood_on'},
            ],
            [
                {'text': f'👥 Số người: {occ_txt}', 'callback_data': 'draft:occ'},
                {'text': f'Độ tin cậy: {qual_txt}', 'callback_data': 'draft:qual'},
            ],
            [
                {'text': '✅ Xác nhận bắt đầu', 'callback_data': 'draft:confirm'},
                {'text': '❌ Hủy', 'callback_data': 'draft:cancel'},
            ],
        ]
    }


def draft_occupancy_keyboard() -> dict[str, Any]:
    """Quick-pick buttons plus custom-number option for label draft occupancy."""
    return {
        'inline_keyboard': [
            [{'text': str(n), 'callback_data': f'draft:occ:{n}'} for n in (0, 1, 2, 3, 4)],
            [{'text': str(n), 'callback_data': f'draft:occ:{n}'} for n in (5, 6, 8, 10)],
            [
                {'text': '⌨️ Nhập số cụ thể', 'callback_data': 'draft:occ:asknum'},
                {'text': '❓ Chưa rõ', 'callback_data': 'draft:occ:none'},
            ],
            [{'text': '⬅️ Quay lại', 'callback_data': 'draft:occ:back'}],
        ]
    }


def draft_occupancy_number_keyboard() -> dict[str, Any]:
    return {
        'inline_keyboard': [
            [{'text': '⬅️ Quay lại chọn nhanh', 'callback_data': 'draft:occ'}],
        ]
    }


def session_actions_keyboard(label_id: str, revision: int) -> dict[str, Any]:
    return {
        'inline_keyboard': [
            [
                {'text': '⏹ Kết thúc ngay', 'callback_data': f'end:{label_id}:{revision}'},
                {'text': '🗑 Hủy phiên', 'callback_data': f'can:{label_id}:{revision}'},
            ],
            [
                {'text': '📋 Phiên đang mở', 'callback_data': 'menu:active'},
                {'text': '➕ Thêm mới', 'callback_data': 'menu:new'},
            ],
        ]
    }


def active_sessions_keyboard(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [
        [
            {'text': f"⏹ Kết thúc: {source_label_vi(item['source_label'])}", 'callback_data': f"end:{item['label_id']}:{item['revision']}"},
            {'text': '🗑 Hủy', 'callback_data': f"can:{item['label_id']}:{item['revision']}"},
        ]
        for item in sessions[:8]
    ]
    rows.append([
        {'text': '➕ Thêm hoạt động mới', 'callback_data': 'menu:new'},
        {'text': '🔄 Làm mới', 'callback_data': 'menu:active'},
    ])
    return {'inline_keyboard': rows}


def history_list_keyboard(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [
        [{'text': f"✏️ {source_label_vi(s['source_label'])} ({format_vn_time(s['start_at'])})", 'callback_data': f"his:{s['label_id']}"}]
        for s in sessions[:5]
    ]
    rows.append([
        {'text': '🔄 Tải lại', 'callback_data': 'menu:history'},
        {'text': '📋 Phiên đang mở', 'callback_data': 'menu:active'},
    ])
    return {'inline_keyboard': rows}


def history_edit_keyboard(session: dict[str, Any]) -> dict[str, Any]:
    lid = session['label_id']
    rev = session['revision']
    next_q = 'u' if session.get('label_quality') == 'confirmed' else 'c'
    next_q_txt = '⚠️ Đổi thành Chưa chắc' if next_q == 'u' else '✅ Đổi thành Chắc chắn'
    rows: list[list[dict[str, str]]] = [
        [{'text': '🔄 Đổi loại nguồn phát thải', 'callback_data': f'hsrc:{lid}:{rev}'}],
        [{'text': next_q_txt, 'callback_data': f'hqual:{lid}:{rev}:{next_q}'}],
    ]
    if session.get('state') == 'active':
        rows.append([{'text': '⏹ Kết thúc ngay', 'callback_data': f'end:{lid}:{rev}'}])
    rows.append([
        {'text': '🗑 Hủy phiên này', 'callback_data': f'can:{lid}:{rev}'},
        {'text': '⬅️ Quay lại lịch sử', 'callback_data': 'menu:history'},
    ])
    return {'inline_keyboard': rows}


def format_draft_text(target: TelegramChatTarget, draft: LabelDraft) -> str:
    qual_vi = 'Chắc chắn' if draft.label_quality == 'confirmed' else 'Chưa chắc chắn'
    return (
        f'📝 Chuẩn bị bắt đầu hoạt động ({target.home_id} / {target.room_id})\n'
        f'• Nguồn: {source_label_vi(draft.source_label)}\n'
        f'• Ngữ cảnh: {format_context_summary(draft.to_context_dict())}\n'
        f'• Độ tin cậy nhãn: {qual_vi}\n\n'
        'Bấm các nút bên dưới để chỉnh ngữ cảnh (tùy chọn), rồi bấm "Xác nhận bắt đầu".'
    )


def format_active_list_text(target: TelegramChatTarget, sessions: list[dict[str, Any]]) -> str:
    if not sessions:
        return f'📋 Phòng {target.home_id} / {target.room_id} hiện không có phiên hoạt động nào đang mở.'
    lines = [f'📋 Các phiên đang mở ({target.home_id} / {target.room_id}):']
    for idx, item in enumerate(sessions[:8], start=1):
        ctx = format_context_summary(item.get('context') or {})
        lines.append(
            f"{idx}. {source_label_vi(item['source_label'])} — từ {format_vn_time(item['start_at'])}\n"
            f"   Ngữ cảnh: {ctx} (rev {item['revision']})"
        )
    return '\n'.join(lines)


def format_history_list_text(target: TelegramChatTarget, sessions: list[dict[str, Any]]) -> str:
    if not sessions:
        return f'🕒 Phòng {target.home_id} / {target.room_id} chưa có phiên nhãn nào.'
    lines = [f'🕒 5 phiên nhãn gần nhất ({target.home_id} / {target.room_id}) — bấm vào phiên để sửa:']
    for idx, item in enumerate(sessions[:5], start=1):
        st = '🟢 Đang mở' if item.get('state') == 'active' else '✅ Hoàn tất'
        end_txt = f" → {format_vn_time(item.get('end_at'))}" if item.get('end_at') else ''
        lines.append(f"{idx}. {source_label_vi(item['source_label'])} [{st}] {format_vn_time(item['start_at'])}{end_txt}")
    return '\n'.join(lines)


def format_session_detail_text(session: dict[str, Any]) -> str:
    st = '🟢 Đang diễn ra' if session.get('state') == 'active' else '✅ Đã kết thúc'
    qual = 'Chắc chắn' if session.get('label_quality') == 'confirmed' else 'Chưa chắc chắn'
    end_txt = format_vn_time(session.get('end_at')) if session.get('end_at') else 'chưa kết thúc'
    return (
        f"✏️ Chi tiết phiên nhãn ({session['home_id']} / {session['room_id']})\n"
        f"• Nguồn: {source_label_vi(session['source_label'])}\n"
        f'• Trạng thái: {st} (rev {session["revision"]})\n'
        f"• Bắt đầu: {format_vn_time(session['start_at'])} | Kết thúc: {end_txt}\n"
        f"• Ngữ cảnh: {format_context_summary(session.get('context') or {})}\n"
        f'• Độ tin cậy: {qual}'
    )


def _fmt_metric(val: Any, unit: str = '') -> str:
    if val is None:
        return '—'
    return f'{val:g}{unit}' if isinstance(val, float) else f'{val}{unit}'


def format_status_text(
    target: TelegramChatTarget,
    node_cards: list[tuple[dict[str, Any], dict[str, Any] | None]],
) -> str:
    if not node_cards:
        return f'📡 Chưa có nút cảm biến nào được đăng ký cho {target.home_id}.'
    lines = [f'📡 Trạng thái cảm biến ({target.home_id} / {target.room_id}):']
    for status, latest in node_cards:
        state_txt = '🟢 Trực tuyến' if status.get('online') else '🔴 Ngoại tuyến'
        flags = status.get('sensor_flags') or {}
        flag_str = (
            ' | '.join(f"{k.upper()}: {_FLAG_VI.get(flags.get(k, ''), '—')}" for k in ('sds011', 'sgp40', 'scd40'))
            if flags
            else 'chưa có dữ liệu'
        )
        lines.append(
            f"\n• Nút {status['node_id']} ({status['room_id']}): {state_txt}\n"
            f"  Lần cuối: {format_vn_time(status.get('last_seen_at'))} | Gói thiếu: {status.get('missing_packets', 0)}\n"
            f'  Cảm biến: {flag_str}'
        )
        if latest is None:
            lines.append('  Số đo mới nhất: chưa có bản ghi hợp lệ.')
        else:
            lines.append(
                f"  Lúc {format_vn_time(latest.get('timestamp'))}: "
                f"PM2.5={_fmt_metric(latest.get('pm25'), ' µg/m³')} | "
                f"PM10={_fmt_metric(latest.get('pm10'), ' µg/m³')} | "
                f"CO₂={_fmt_metric(latest.get('co2'), ' ppm')} | "
                f"Nhiệt={_fmt_metric(latest.get('temperature'), '°C')} | "
                f"Ẩm={_fmt_metric(latest.get('humidity'), '%')} | "
                f"VOC={_fmt_metric(latest.get('voc_raw'))}"
            )
    return '\n'.join(lines)

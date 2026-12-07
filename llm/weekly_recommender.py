"""Diễn đạt khuyến nghị báo cáo tuần từ thống kê đã tính (R1, mục 2.4 Contract v1).

Hàm `recommend(stats)` khớp chữ ký `recommender(stats_dict) -> list[str]` của
`backend/reports/weekly_calculator.py`. Đầu vào là payload đã ẩn danh (không có
`home_id`, `room_id`). Bản này viết theo mẫu câu cố định nên không cần mạng hay API
key: chỉ diễn đạt lại số đã có trong `stats`, không bịa số và không chẩn đoán sức khỏe.
"""
from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any

from llm.labels import LABEL_NAMES

MODEL_VERSION = 'weekly-template-v1'
MAX_LINES = 5
MAX_LINE_CHARS = 200
# Tỷ lệ thời gian sự kiện chưa rõ nguồn từ mức này trở lên thì nhắc người dùng trả lời Bot.
UNKNOWN_SHARE_NOTE = 0.3
FULL_COVERAGE = 0.9

# Gợi ý hành động cho từng nguồn chính. Chỉ là thói quen thông gió, không phải lời khuyên y tế.
SOURCE_TIPS = {
    'frying': 'Khi chiên xào, nên bật máy hút mùi hoặc mở cửa sổ bếp trong lúc nấu và vài phút sau đó.',
    'boiling': 'Khi nấu canh hay luộc lâu, nên bật máy hút mùi hoặc mở hé cửa để hơi nước thoát ra.',
    'incense': 'Khi thắp hương, nên thắp ít nén hơn và mở cửa cho thoáng trong lúc hương cháy.',
    'mosquito_incense': 'Có thể thay hương muỗi bằng màn hoặc vợt muỗi, hoặc chỉ đốt ở nơi thoáng gió.',
    'cleaning': 'Khi dùng hóa chất tẩy rửa hay bình xịt, nên mở cửa sổ và tránh xịt nhiều lần liên tiếp.',
    'occupied_room': 'Khi phòng đông người, nên mở cửa hoặc bật quạt hút để thay không khí.',
    'outdoor_inflow': 'Khi không khí ngoài trời xấu, nên đóng cửa sổ và chỉ mở lại khi ngoài trời đã đỡ.',
}


def _name(label: str) -> str:
    return LABEL_NAMES.get(label, label)


def _minutes(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f'{minutes} phút' if minutes >= 1 else 'dưới 1 phút'


def _percent(part: float, total: float) -> str:
    return f'{round(100 * part / total)}%'


def _clean_rows(stats: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = stats.get('by_source') or []
    return [r for r in rows if isinstance(r, Mapping) and r.get('event_count', 0) > 0]


def _coverage_line(coverage: float | None) -> str | None:
    if coverage is None:
        return 'Chưa có lịch thu mẫu nên chưa tính được độ phủ dữ liệu; các số liệu chỉ phản ánh khoảng thời gian đã đo.'
    if coverage < FULL_COVERAGE:
        return (
            f'Dữ liệu tuần này phủ khoảng {round(coverage * 100)}% thời gian dự kiến; '
            'giữ thiết bị cắm điện và kết nối Wi-Fi để báo cáo đầy đủ hơn.'
        )
    return None


def recommend(stats: Mapping[str, Any]) -> list[str]:
    """Trả tối đa `MAX_LINES` câu tiếng Việt diễn đạt thống kê tuần; dữ liệu lỗi thì trả []."""
    if not isinstance(stats, Mapping):
        return []
    rows = _clean_rows(stats)
    coverage_note = _coverage_line(stats.get('coverage_ratio'))
    if not rows:
        lines = ['Tuần này chưa ghi nhận sự kiện phát thải nào trong khoảng thời gian có dữ liệu.']
        return [*lines, coverage_note] if coverage_note else lines

    total_pm = sum(r.get('pm25_integral_ug_min_m3', 0) for r in rows)
    total_s = sum(r.get('duration_s', 0) for r in rows)
    named = [r for r in rows if r['source_label'] in SOURCE_TIPS]
    lines: list[str] = []

    if named:
        # Contract sắp `by_source` giảm dần theo tích phân PM2.5, nhưng vẫn sắp lại cho chắc.
        top = max(named, key=lambda r: (r.get('pm25_integral_ug_min_m3', 0), r.get('duration_s', 0)))
        share = f', chiếm {_percent(top["pm25_integral_ug_min_m3"], total_pm)} tổng PM2.5 tích lũy trong các sự kiện' if total_pm > 0 else ''
        lines.append(
            f'Nguồn đóng góp PM2.5 nhiều nhất tuần là {_name(top["source_label"])}: '
            f'{top["event_count"]} sự kiện, tổng {_minutes(top.get("duration_s", 0))}{share}.'
        )
        lines.append(SOURCE_TIPS[top['source_label']])
        others = [r for r in named if r is not top][:2]
        if others:
            parts = [f'{_name(r["source_label"])} ({r["event_count"]} sự kiện)' for r in others]
            lines.append(f'Ngoài ra còn ghi nhận {", ".join(parts)}.')

    unknown_s = stats.get('unclassified_duration_s') or 0
    if unknown_s > 0 and total_s > 0 and unknown_s / total_s >= UNKNOWN_SHARE_NOTE:
        lines.append(
            f'Còn {_minutes(unknown_s)} sự kiện chưa xác định được nguồn; trả lời câu hỏi của Bot '
            'hoặc ghi nhãn khi nấu ăn, thắp hương giúp hệ thống nhận diện tốt hơn.'
        )
    mixed = next((r for r in rows if r['source_label'] == 'mixed'), None)
    if mixed and mixed.get('duration_s', 0) > 0:
        lines.append(
            f'Có {_minutes(mixed["duration_s"])} nhiều nguồn xảy ra cùng lúc; phần này được tính riêng '
            'vào nhóm "nhiều nguồn đồng thời" để không đếm hai lần.'
        )
    if coverage_note:
        lines.append(coverage_note)
    return [line[:MAX_LINE_CHARS] for line in lines[:MAX_LINES]]


def main() -> int:
    """Đọc stats JSON từ stdin, in khuyến nghị: `python -m llm.weekly_recommender < stats.json`."""
    stats = json.load(sys.stdin)
    print(json.dumps({'model_version': MODEL_VERSION, 'recommendations': recommend(stats)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Mã lớp dùng chung cho reviewer giả lập và prompt LLM (mục 3, docs/Data_API_Contract.md)."""
from __future__ import annotations

# Tên hiển thị theo contract. Không có `background`: review chỉ áp dụng cho sự kiện đã phát hiện.
LABEL_NAMES = {
    'incense': 'thắp hương',
    'frying': 'chiên xào',
    'boiling': 'nấu canh / luộc',
    'mosquito_incense': 'hương muỗi',
    'cleaning': 'hóa chất tẩy rửa',
    'occupied_room': 'đông người / bí phòng',
    'outdoor_inflow': 'ô nhiễm ngoài trời tràn vào',
    'unknown': 'không xác định',
    'mixed': 'nhiều nguồn đồng thời',
}
REVIEW_LABELS = tuple(LABEL_NAMES)
ALLOWED_LABELS = frozenset(REVIEW_LABELS)
DECISION_STATUSES = ('accepted', 'uncertain', 'mixed')

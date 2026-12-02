"""Reviewer giả lập (L1): luật cố định, không gọi mạng, cùng chữ ký với reviewer LLM thật.

Backend gọi ``mock_review(payload)`` với payload đã ẩn danh do
``backend.app.services.llm_review.build_anonymized_review_payload`` tạo ra và nhận
dict đúng ``LlmReviewResponse`` của contract v1. Dùng cho test, demo khi không có
API key và làm mốc so sánh với LLM thật.

Nguyên tắc giống LLM thật: chỉ chọn mã lớp hợp lệ, thiếu bằng chứng thì trả
``unknown`` + ``uncertain`` kèm câu hỏi xác nhận, không thêm số liệu, không nói về
sức khỏe và không ghi đè kết quả ML (backend lưu kết quả này thành prediction riêng).
"""
from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

MODEL_VERSION = 'mock-review-v1'
MIN_VALID_SAMPLE_RATIO = 0.8
NOT_ENOUGH_INFO = 'Chưa đủ thông tin để xác nhận nguồn.'
FIXTURE_PATH = Path(__file__).resolve().parents[1] / 'contracts' / 'fixtures' / 'event_flow.json'

# Tên hiển thị theo mục 3 của docs/Data_API_Contract.md. Không có `background`:
# review chỉ áp dụng cho sự kiện đã phát hiện.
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
ALLOWED_LABELS = frozenset(LABEL_NAMES)

# Câu hỏi xác nhận gửi qua Bot khi thiếu ngữ cảnh cho nhãn ứng viên cao nhất.
FOLLOW_UP_QUESTIONS = {
    'incense': 'Lúc đó trong nhà có thắp hương không?',
    'frying': 'Lúc đó có ai đang chiên xào không?',
    'boiling': 'Lúc đó có ai đang nấu canh hoặc luộc đồ ăn không?',
    'mosquito_incense': 'Lúc đó có đốt hương muỗi không?',
    'cleaning': 'Lúc đó có ai đang lau dọn bằng nước tẩy rửa không?',
    'occupied_room': 'Lúc đó có bao nhiêu người trong phòng?',
    'outdoor_inflow': 'Lúc đó cửa sổ hoặc cửa ra vào có mở không?',
}
GENERIC_QUESTION = 'Lúc đó trong phòng đang có hoạt động gì?'

# Kiểm tra ngữ cảnh: True = ủng hộ nhãn, False = mâu thuẫn, None = chưa đủ thông tin.
ContextCheck = Callable[[Mapping[str, Any]], 'bool | None']


def _check_occupancy(ctx: Mapping[str, Any]) -> bool | None:
    occupancy = ctx.get('occupancy')
    if occupancy is None:
        return None
    return occupancy >= 2


def _check_opening(ctx: Mapping[str, Any]) -> bool | None:
    states = [ctx.get('window_open'), ctx.get('door_open')]
    if any(s is True for s in states):
        return True
    if all(s is False for s in states):
        return False
    return None


CONTEXT_CHECKS: dict[str, ContextCheck] = {
    'occupied_room': _check_occupancy,
    'outdoor_inflow': _check_opening,
}


def _rank(candidates: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    valid = [c for c in candidates if c.get('source_label') in ALLOWED_LABELS]
    return sorted(valid, key=lambda c: c.get('confidence') or 0.0, reverse=True)


def _result(label: str, status: str, explanation: str, question: str | None) -> dict[str, Any]:
    return {
        'source_label': label,
        'decision_status': status,
        'explanation': explanation,
        'follow_up_question': question,
        'model_version': MODEL_VERSION,
    }


def mock_review(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Trả kết quả review theo luật cố định cho payload đã ẩn danh."""
    values = (payload.get('features') or {}).get('values') or {}
    context = payload.get('context') or {}
    ranked = _rank(payload.get('top_candidates') or [])

    ratio = values.get('valid_sample_ratio')
    if ratio is not None and ratio < MIN_VALID_SAMPLE_RATIO:
        return _result('unknown', 'uncertain', 'Dữ liệu cảm biến trong khoảng này bị thiếu nhiều, chưa đủ để kết luận.', None)

    if not ranked or ranked[0]['source_label'] in {'unknown', 'mixed'}:
        return _result('unknown', 'uncertain', NOT_ENOUGH_INFO, GENERIC_QUESTION)

    top = ranked[0]['source_label']
    name = LABEL_NAMES[top]
    check = CONTEXT_CHECKS.get(top)
    verdict = check(context) if check else None

    if verdict is True:
        return _result(top, 'accepted', f'Ngữ cảnh ghi nhận phù hợp với nguồn {name}.', None)
    if verdict is False:
        return _result(
            'unknown', 'uncertain', f'Ngữ cảnh ghi nhận không khớp với nguồn {name}.', FOLLOW_UP_QUESTIONS[top]
        )
    return _result('unknown', 'uncertain', NOT_ENOUGH_INFO, FOLLOW_UP_QUESTIONS[top])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Chạy reviewer giả lập trên llm_review_request của fixture.')
    parser.add_argument('--input', type=Path, default=FIXTURE_PATH, help='File JSON chứa llm_review_request')
    args = parser.parse_args(argv)

    data = json.loads(args.input.read_text(encoding='utf-8'))
    request = data.get('llm_review_request', data)
    print(json.dumps(mock_review(request), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

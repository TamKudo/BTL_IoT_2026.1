"""Prompt tiếng Việt cho LLM review (L2), không phụ thuộc nhà cung cấp.

``build_messages(payload)`` nhận payload đã ẩn danh mà backend chuyển cho reviewer và trả
danh sách tin nhắn ``[{"role": "system"|"user", "content": str}]``. ``RESPONSE_JSON_SCHEMA``
mô tả 4 trường LLM phải trả; ``model_version`` do code gắn sau, không để LLM tự đặt.
Phần gọi nhà cung cấp và kiểm tra đầu ra nằm ở L3.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from llm.labels import DECISION_STATUSES, LABEL_NAMES, REVIEW_LABELS
from llm.questions import ALLOWED_QUESTIONS

PROMPT_VERSION = 'review-prompt-v2'
MAX_EXPLANATION_CHARS = 300
MAX_QUESTION_CHARS = 150

# Khóa định danh không bao giờ được đi vào prompt (đã bị backend bỏ khi ẩn danh).
FORBIDDEN_KEYS = frozenset({'event_id', 'review_of_prediction_id', 'home_id', 'room_id', 'node_id', 'chat_id'})

# Phạm vi lấy từ mục 3 của contract. Phần "dấu hiệu" là gợi ý ban đầu, chưa đối chiếu
# với dữ liệu thật của nhóm; cập nhật khi Thành có kết quả phân tích.
LABEL_GUIDE = {
    'incense': ('Hoạt động thắp hương thông thường', 'PM2.5 tăng rõ, PM2.5 chiếm phần lớn PM10, VOC tăng'),
    'frying': ('Nấu ăn bằng dầu/mỡ', 'PM2.5 và VOC tăng nhanh, có thể kèm nhiệt độ tăng'),
    'boiling': ('Nấu ăn có hơi nước', 'Độ ẩm tăng rõ, bụi tăng ít hơn chiên xào'),
    'mosquito_incense': ('Hoạt động sử dụng thông thường', 'Giống thắp hương nhưng thường kéo dài hơn'),
    'cleaning': ('Hoạt động vệ sinh thông thường', 'VOC tăng mạnh trong khi bụi tăng ít'),
    'occupied_room': (
        'Nhiều người trong phòng, thông khí hạn chế được ghi nhận tự nhiên',
        'CO2 tăng dần, bụi và VOC ít thay đổi',
    ),
    'outdoor_inflow': (
        'Sự kiện có ngữ cảnh phù hợp, cần xác nhận nếu có thể',
        'Bụi tăng khi cửa sổ hoặc cửa mở; không kết luận chỉ từ cảm biến trong nhà',
    ),
    'unknown': ('Không đủ bằng chứng để chọn một lớp', ''),
    'mixed': ('Có nhiều nguồn hoặc nhãn chồng lấn', ''),
}

# Ý nghĩa đặc trưng features_v1 theo mục 2 của contract.
FEATURE_GUIDE = {
    'pm25_peak': 'đỉnh PM2.5 trong cửa sổ (µg/m³)',
    'pm25_delta': 'PM2.5 hợp lệ cuối trừ mức nền trước sự kiện (µg/m³)',
    'pm25_slope': 'độ dốc PM2.5 theo thời gian (µg/m³/giây)',
    'pm10_peak': 'đỉnh PM10 trong cửa sổ (µg/m³)',
    'pm25_pm10_ratio': 'tỷ lệ đỉnh PM2.5 trên đỉnh PM10',
    'voc_raw_delta': (
        'min VOC raw hợp lệ trong cửa sổ trừ trung vị nền 300 giây trước start_at '
        '(ticks của SGP40, không phải ppb); raw giảm khi VOC tăng, nên delta âm là VOC tăng '
        '(ví dụ -380 ticks), không phải VOC giảm'
    ),
    'co2_delta': 'max CO2 hợp lệ trong cửa sổ trừ trung vị nền 300 giây trước start_at (ppm)',
    'temperature_delta': 'max nhiệt độ hợp lệ trong cửa sổ trừ trung vị nền 300 giây trước start_at (°C)',
    'humidity_delta': 'max độ ẩm hợp lệ trong cửa sổ trừ trung vị nền 300 giây trước start_at (%RH)',
    'duration_s': 'thời gian đã quan sát từ lúc bắt đầu sự kiện (giây)',
    'valid_sample_ratio': 'tỷ lệ giây có PM2.5 hợp lệ trong cửa sổ (0–1)',
}

CONTEXT_GUIDE = {
    'door_open': 'cửa ra vào mở',
    'window_open': 'cửa sổ mở',
    'fan_on': 'quạt bật',
    'hood_on': 'máy hút mùi bật',
    'occupancy': 'số người trong phòng',
}

RULES = (
    'Chỉ chọn source_label trong danh sách mã ở trên. Không dùng background.',
    'Chỉ dựa vào đặc trưng, ứng viên và ngữ cảnh được cung cấp. Giá trị null nghĩa là thiếu dữ liệu, không phải bằng 0.',
    'Thiếu bằng chứng hoặc các ứng viên mâu thuẫn thì trả source_label = unknown và decision_status = uncertain.',
    'Chỉ trả accepted khi bằng chứng và ngữ cảnh cùng ủng hộ một nhãn. mixed chỉ dùng khi có dấu hiệu nhiều nguồn cùng lúc.',
    'Nếu valid_sample_ratio dưới 0,8 thì không kết luận nguồn.',
    'Không tự thêm con số, đơn vị hay số liệu không có trong dữ liệu. Không đưa lời khuyên hay chẩn đoán sức khỏe.',
    f'explanation: tiếng Việt, tối đa {MAX_EXPLANATION_CHARS} ký tự, nói lý do bằng lời, không lặp lại số liệu.',
    (
        f'follow_up_question: một câu hỏi tiếng Việt ngắn (tối đa {MAX_QUESTION_CHARS} ký tự) để người dùng xác nhận '
        'qua Telegram khi chưa chắc chắn; null khi đã accepted.'
    ),
    'Mỗi câu hỏi chỉ hỏi một thông tin. Không ghép số người, cửa, quạt hoặc máy hút mùi trong cùng câu.',
    'Chỉ chọn nguyên văn một câu trong danh sách câu hỏi bên dưới. Không hỏi chung chung có thể cung cấp thêm ngữ cảnh không.',
    'Số người cần là số nguyên cụ thể. Có mở cửa hoặc bật quạt không tự chứng minh một nguồn phát thải.',
    'Chỉ trả về một object JSON đúng schema, không kèm chữ nào khác.',
)

RESPONSE_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'properties': {
        'source_label': {'type': 'string', 'enum': list(REVIEW_LABELS)},
        'decision_status': {'type': 'string', 'enum': list(DECISION_STATUSES)},
        'explanation': {'type': 'string', 'minLength': 1, 'maxLength': MAX_EXPLANATION_CHARS},
        'follow_up_question': {
            'anyOf': [{'type': 'string', 'minLength': 1, 'maxLength': MAX_QUESTION_CHARS}, {'type': 'null'}]
        },
    },
    'required': ['source_label', 'decision_status', 'explanation', 'follow_up_question'],
    'additionalProperties': False,
}


def build_system_prompt() -> str:
    labels = '\n'.join(
        f'- {code} ({LABEL_NAMES[code]}): {scope}' + (f'. Dấu hiệu thường gặp: {hint}' if hint else '')
        for code, (scope, hint) in LABEL_GUIDE.items()
    )
    features = '\n'.join(f'- {key}: {meaning}' for key, meaning in FEATURE_GUIDE.items())
    context = '\n'.join(f'- {key}: {meaning}' for key, meaning in CONTEXT_GUIDE.items())
    rules = '\n'.join(f'{i}. {rule}' for i, rule in enumerate(RULES, start=1))
    questions = '\n'.join(f'- {question}' for question in ALLOWED_QUESTIONS)
    return (
        'Bạn rà soát kết quả nhận diện nguồn phát thải trong nhà từ một nút cảm biến '
        '(SDS011 đo bụi, SGP40 đo VOC raw, SCD40 đo CO2, nhiệt độ, độ ẩm). '
        'Mô hình ML đã đưa ra các ứng viên nhưng chưa chắc chắn. Nhiệm vụ của bạn là '
        'chọn nhãn phù hợp nhất hoặc nói rõ là chưa đủ thông tin, và đặt câu hỏi xác nhận khi cần.\n\n'
        f'Mã nhãn được phép:\n{labels}\n\n'
        'Dấu hiệu thường gặp chỉ là gợi ý ban đầu, không phải quy tắc chắc chắn.\n\n'
        f'Đặc trưng (features_v1):\n{features}\n\n'
        f'Ngữ cảnh do người dùng ghi (có thể thiếu):\n{context}\n\n'
        f'Quy tắc:\n{rules}\n\n'
        f'Câu hỏi Telegram được hỗ trợ (chọn một câu hoặc null):\n{questions}\n\n'
        f'Schema đầu ra:\n{json.dumps(RESPONSE_JSON_SCHEMA, ensure_ascii=False)}'
    )


def build_user_message(payload: Mapping[str, Any]) -> str:
    leaked = FORBIDDEN_KEYS.intersection(payload)
    if leaked:
        raise ValueError(f'Payload còn khóa định danh, không được gửi cho LLM: {sorted(leaked)}')
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)
    return (
        'Dữ liệu sự kiện cần rà soát (đã ẩn danh). top_candidates là ứng viên của mô hình ML, '
        'confidence null nghĩa là chưa có xác suất. Thiếu trường context nghĩa là người dùng chưa ghi ngữ cảnh.\n\n'
        f'{data}'
    )


def build_messages(payload: Mapping[str, Any]) -> list[dict[str, str]]:
    return [
        {'role': 'system', 'content': build_system_prompt()},
        {'role': 'user', 'content': build_user_message(payload)},
    ]

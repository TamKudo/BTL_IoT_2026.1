# LLM review và diễn đạt báo cáo

Phúc phụ trách giao diện review được Backend gọi và phần diễn đạt số liệu tuần. Dùng `llm_review_request` và `llm_review_response` trong [fixture](../contracts/fixtures/event_flow.json) để phát triển bằng phản hồi giả lập. Khi nối thật, Backend ghép kết quả về đúng prediction gốc, chịu trách nhiệm lưu và chuyển câu hỏi qua Bot.

Giữ số liệu do Backend tính và chỉ dùng ngữ cảnh đã ẩn danh theo [contract](../docs/Data_API_Contract.md).

## Reviewer giả lập (L1)

`llm/mock_reviewer.py` có hàm `mock_review(payload) -> dict`, cùng chữ ký với reviewer mà backend nhận qua `create_app(llm_reviewer=...)`. Đầu vào là payload đã ẩn danh (không có `event_id`, `home_id`, `node_id`); đầu ra đúng `LlmReviewResponse` của contract v1. Không gọi mạng, kết quả cố định, dùng cho test, demo khi không có API key và làm mốc so sánh với LLM thật.

Luật quyết định:

| Tình huống | Kết quả | Câu hỏi xác nhận |
|---|---|---|
| `valid_sample_ratio` dưới 0,8 | `unknown` / `uncertain` | Không hỏi (lỗi dữ liệu, không phải lỗi ngữ cảnh) |
| Không có ứng viên hợp lệ, hoặc ứng viên cao nhất là `unknown`/`mixed` | `unknown` / `uncertain` | "Lúc đó trong phòng đang có hoạt động gì?" |
| Ngữ cảnh ủng hộ ứng viên cao nhất (`occupied_room` có `occupancy` ≥ 2; `outdoor_inflow` có cửa sổ hoặc cửa mở) | Giữ nhãn đó / `accepted` | Không hỏi |
| Ngữ cảnh mâu thuẫn (`occupancy` ≤ 1; cửa sổ và cửa đều đóng) | `unknown` / `uncertain` | Câu hỏi riêng của nhãn đó |
| Thiếu ngữ cảnh | `unknown` / `uncertain` | Câu hỏi riêng của nhãn đó, ví dụ "Lúc đó có bao nhiêu người trong phòng?" |

Reviewer không bao giờ trả `background`, không thêm con số vào lời giải thích và không nói về sức khỏe.

Chạy thử trên fixture:

```powershell
python -m llm.mock_reviewer
```

Cắm vào backend khi chạy local (Thuỷ duyệt trước khi sửa entry point chung):

```python
from backend.app.api.main import create_app
from llm.mock_reviewer import mock_review

app = create_app(llm_reviewer=mock_review)
```

## Kiểm thử

```powershell
python -m unittest tests.test_llm_mock_reviewer -v
```

Test gồm khớp fixture chung, đầu ra hợp lệ theo schema backend cho cả 7 lớp chính, không chứa ID nội bộ, và một vòng HTTP thật qua `/internal/v1/llm/review`.

## Tiến độ

- [x] L1 Reviewer giả lập
- [ ] L2 Prompt tiếng Việt
- [ ] L3 Gọi nhà cung cấp LLM thật, kiểm tra đầu ra
- [ ] L4 Nối vào backend khi khởi động
- [ ] L5 Script chạy review cho một sự kiện
- [ ] L6 So sánh có/không LLM

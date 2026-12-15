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

## Prompt (L2)

`llm/prompt.py` dựng prompt tiếng Việt, không phụ thuộc nhà cung cấp:

- `build_messages(payload)` trả `[{"role": "system", ...}, {"role": "user", ...}]`. System prompt gồm mã nhãn kèm phạm vi theo mục 3 của contract, ý nghĩa và đơn vị của 11 đặc trưng `features_v1`, ngữ cảnh người dùng và 9 quy tắc (chỉ chọn mã hợp lệ, thiếu bằng chứng thì `unknown`, `null` là thiếu dữ liệu, không thêm số liệu, không nói về sức khỏe, chỉ trả JSON).
- User message là payload đã ẩn danh dạng JSON. Nếu payload còn `event_id`, `home_id`, `node_id`, `room_id` hay `chat_id` thì báo lỗi, không gửi.
- `RESPONSE_JSON_SCHEMA` là schema 4 trường LLM phải trả (`source_label`, `decision_status`, `explanation` ≤ 300 ký tự, `follow_up_question` ≤ 150 ký tự hoặc null). `model_version` do code gắn, không để LLM tự đặt.
- Phần "dấu hiệu thường gặp" của từng nhãn là gợi ý ban đầu, chưa đối chiếu dữ liệu thật; cần cập nhật khi Thành có kết quả phân tích.

Mã nhãn dùng chung nằm ở `llm/labels.py` để reviewer giả lập và prompt không lệch nhau.

Prompt v2 dùng danh sách câu hỏi một ý trong `llm/questions.py`. Reviewer kiểm tra
lại câu hỏi trước khi chuyển sang Bot; câu hỏi ghép nhiều ý hoặc hỏi chung chung
được thay bằng câu hỏi hỗ trợ nút trả lời rõ nghĩa. Kết luận và giải thích LLM vẫn
được giữ riêng với RF. Câu hỏi về cửa/quạt chỉ cập nhật ngữ cảnh, không tự xác nhận
nguồn dự đoán. Số người dùng số nguyên cụ thể; nút khoảng cũ yêu cầu nhập lại số.
Bot tự gửi một lần cho cùng câu hỏi trong cùng event, gộp các mốc dự đoán trùng
câu hỏi và bỏ qua câu đã có phản hồi. `/questions` vẫn xem được câu đang chờ.

Sau khi cập nhật code, khởi động lại backend và Bot trước lượt replay mới.
Các câu trả lời đã lưu từ code cũ giữ nguyên; không tự sửa lịch sử. Phản hồi mới
chỉ bổ sung ngữ cảnh cho mốc review tiếp theo khi đã sẵn có tại mốc đó, không
ghi đè prediction cũ hoặc tự tạo nhãn hoạt động.

Xem prompt:

```powershell
python -c "from llm.prompt import build_system_prompt; print(build_system_prompt())"
```

## Reviewer gọi OpenAI (L3)

`llm/reviewer.py` có hàm `review(payload) -> dict`, cùng chữ ký với `mock_review`. Backend tự dùng hàm này khi đặt `LLM_REVIEW_MODE=real` (xem `backend/app/services/llm_review.py`).

- Dùng prompt L2, gọi `POST {OPENAI_BASE_URL}/chat/completions` với Structured Outputs (`response_format` kiểu `json_schema`, `strict: true`), nên mô hình chỉ trả 4 trường và nhãn nằm trong danh sách cho phép. Ràng buộc độ dài được kiểm tra lại trong code: lời giải thích quá 300 ký tự hay câu hỏi quá 150 ký tự sẽ bị cắt.
- `model_version` do code gắn, dạng `openai-gpt-4o-mini`.
- Thiếu API key, lỗi mạng, HTTP khác 200, JSON sai hay nhãn lạ đều ném `ReviewerError`. Backend bắt lỗi, trả 503 và giữ nguyên dự đoán ML. Không thử lại vì backend chỉ chờ `LLM_TIMEOUT_S` giây.
- Thông báo lỗi chỉ ghi mã HTTP, không ghi nội dung trả về, để key và thông tin tài khoản không lọt vào log.
- Chỉ dùng `httpx` và `python-dotenv` đã có trong `backend/requirements.txt`, không cần cài thêm thư viện.

Cấu hình trong `.env` (không commit file này):

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `LLM_REVIEW_MODE` | `off` | Đặt `real` để backend gọi OpenAI |
| `OPENAI_API_KEY` | (trống) | Key tạo ở platform.openai.com |
| `OPENAI_MODEL` | `gpt-4o-mini` | Mô hình hỗ trợ Structured Outputs |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Đổi nếu dùng cổng tương thích OpenAI khác |
| `OPENAI_TIMEOUT_S` | `8` | Nên nhỏ hơn `LLM_TIMEOUT_S` (mặc định 10) |

Gọi thử một lần để kiểm tra key (mặc định dùng payload trong fixture contract):

```powershell
python -m llm.reviewer
python -m llm.reviewer --input payload.json
```

## Khuyến nghị báo cáo tuần (R1)

`llm/weekly_recommender.py` có hàm `recommend(stats) -> list[str]`, cùng chữ ký `recommender` mà `backend/reports/weekly_calculator.py` nhận (`calculate_weekly_reports(..., recommender=recommend)`). Đầu vào là thống kê tuần đã ẩn danh (không có `home_id`, `room_id`). Bản này viết theo mẫu câu cố định, không gọi mạng: chỉ diễn đạt lại số đã có (nguồn đóng góp PM2.5 nhiều nhất, số sự kiện, thời lượng, tỷ trọng), kèm một gợi ý thông gió cho nguồn đó, nhắc khi nhiều thời gian chưa rõ nguồn hoặc có nhiều nguồn cùng lúc, và nhắc độ phủ dữ liệu. Tối đa 5 câu, mỗi câu tối đa 200 ký tự; không chẩn đoán hay cảnh báo sức khỏe. Backend vẫn tự trả `[]` khi độ phủ dưới 70%, khi hàm lỗi hoặc quá thời gian.

```powershell
python -m llm.weekly_recommender < stats.json
```

## Kiểm thử

```powershell
python -m unittest tests.test_llm_mock_reviewer tests.test_llm_prompt tests.test_llm_reviewer tests.test_llm_weekly_recommender -v
```

Test prompt kiểm tra danh sách đặc trưng, ngữ cảnh và mã nhãn khớp với schema backend và contract, prompt không chứa ID nội bộ, và đầu ra của fixture lẫn reviewer giả lập đều đúng schema. Test reviewer giả lập gồm khớp fixture chung, đầu ra hợp lệ theo schema backend cho cả 7 lớp chính, không chứa ID nội bộ, và một vòng HTTP thật qua `/internal/v1/llm/review`. Test reviewer OpenAI không gọi mạng: dùng `httpx.MockTransport` để giả lập phản hồi thành công, lỗi HTTP, quá thời gian, JSON sai, nhãn lạ, từ chối trả lời, và chạy qua `/internal/v1/llm/review` để kiểm tra lỗi thành 503.

## Tiến độ

- [x] L1 Reviewer giả lập
- [x] L2 Prompt tiếng Việt
- [x] L3 Gọi OpenAI thật, kiểm tra đầu ra (chưa chạy với key thật)
- [x] L4 Nối vào backend khi khởi động (Thuỷ làm, `LLM_REVIEW_MODE=real`)
- [x] L5 Script gọi thử một payload: `python -m llm.reviewer`
- [ ] L6 So sánh có/không LLM
- [x] R1 Khuyến nghị báo cáo tuần theo mẫu câu (chờ Thuỷ nối vào `weekly_calculator`)

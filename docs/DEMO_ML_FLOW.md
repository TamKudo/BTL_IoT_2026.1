# Demo RF: ba sự kiện rõ và một sự kiện mập mờ

`pilot_demo` hiện phát **800 mẫu giả lập trong khoảng 13 phút 20 giây**, lần lượt
đun sôi → chiên/xào → đông người → ca mập mờ. Mỗi đoạn gồm 90 giây nền,
80 giây hoạt động và 30 giây hồi phục. Đây là dữ liệu chọn để minh họa luồng với
**synthetic v0.4 / RF realtime v2**, không phải tập kiểm tra độ chính xác.
Không gắn sẵn nhãn hoặc điểm vào gói MQTT; detector và RF xử lý dữ liệu như thường.

## Chuẩn bị

- Giữ Mosquitto chạy với `local/mosquitto-pilot.conf`, backend, frontend và Bot.
- Demo firmware trước, sau đó **rút ESP32 N01** để không trộn hai nguồn dữ liệu.
- Dừng rồi khởi động lại backend trước lượt replay để detector học lại nền sạch.
- MQTT hiện cấp quyền phát cho **H01/N01**, Bot dùng phòng **R01**. Không đổi sang N03/R02.
- Model phải là `local/ml09/synthetic-h01-v0.4-rf-realtime-v2`.

Nếu cần danh sách chỉ có bốn event của lượt này, dùng một DB mới thay vì xóa DB
đang thu. Chạy một lần tại gốc repo, đổi tên file nếu tên này đã dùng:

```powershell
@'
from backend.app.core.db import Database
from backend.app.services.ingest import register_home, register_node
db = Database('local/demo-ml-flow-v04.db')
db.init_schema()
register_home(db, 'H01', 'Demo H01')
register_node(db, 'N01', 'H01', 'R01')
db.close()
'@ | .\.venv\Scripts\python.exe -X utf8 -
```

Trong terminal backend, chạy lại với model và reviewer thật đã cấu hình key:

```powershell
$env:DB_PATH = 'local/demo-ml-flow-v04.db'
$env:MQTT_ENABLED = 'true'
$env:ML_PIPELINE_MODE = 'model'
$env:ML_MODEL_PATH = 'local/ml09/synthetic-h01-v0.4-rf-realtime-v2'
$env:LLM_REVIEW_MODE = 'real'
.\.venv\Scripts\python.exe -X utf8 -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

Có thể dùng DB hiện tại bằng cách giữ `DB_PATH` đang dùng; các event cũ vẫn còn.
Bot chạy ở terminal riêng: `.\.venv\Scripts\python.exe -X utf8 -m backend.bot.main`.
Không chạy hai backend hoặc hai Bot đồng thời.

## Phát replay

Chạy ở gốc repo sau khi backend kết nối broker:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.scripts.replay_demo --scenario pilot_demo --speed 1 --send-lwt
```

Mặc định H01/N01/R01, đọc thông tin MQTT từ `.env`. Đầu lệnh phải báo **800 telemetry,
802 gói MQTT, khoảng 799 giây**. Dùng tốc độ 1 để snapshot nhận đủ dữ liệu đúng lúc.
Replay bù thời gian chờ gửi MQTT theo lịch phát để tránh trễ cộng dồn giữa các mẫu.

## Quan sát dashboard và Telegram

Thời gian dưới đây tính từ khi bắt đầu phát; có thể trễ thêm thời gian xử lý:

| Event | RF 30 giây / 60 giây / đóng event | Kết quả mong đợi | Điểm RF đã kiểm tra |
|---|---|---|---|
| Đun sôi | 2:02 / 2:32 / 2:59 | `boiling`, cả ba `accepted`, không review LLM | 0,780 / 0,726 / 0,807 |
| Chiên/xào | 5:22 / 5:52 / 6:19 | `frying`, cả ba `accepted`, không review LLM | 0,779 / 0,793 / 0,857 |
| Đông người | 8:50 / 9:20 / 9:40 | `occupied_room`, cả ba `accepted`, không review LLM | 0,987 / 0,990 / 0,940 |
| Mập mờ | 12:02 / 12:32 / 12:59 | RF `uncertain` → gọi LLM | 0,382 / 0,290 / 0,490 |

Trong trang **Sự kiện**, chọn R01, mở từng event và xem các bản ghi `method=rf`.
Ba event đầu không có bản ghi `method=llm`. Bot hiện gửi câu hỏi cần xác nhận;
không có câu hỏi Telegram cho ba event được RF chấp nhận là đúng luồng hiện tại.

Event thứ tư có ứng viên RF chiên/xào ở 30/60 giây và nhang muỗi ở cuối, nhưng
điểm và khoảng cách giữa các ứng viên chưa đủ. Backend gọi reviewer cho các mốc
này: **một event cần review có thể có ba lượt gọi LLM**. Khi LLM trả câu hỏi,
dashboard hiện câu hỏi, Bot gửi sang Telegram; nội dung và kết luận của OpenAI
thật có thể khác mock. Nếu provider lỗi/timeout, giữ RF và xem log backend.

Để minh họa phản hồi, trả lời đúng câu hỏi Bot gửi rồi kiểm tra phần phản hồi
trong chi tiết event. Phản hồi lưu riêng với RF và ground truth; phần tự kết
luận lại event sau xác nhận chưa nằm trong lượt demo này.

Các event ngắn nên có mốc 30/60 giây và cuối, **không có mốc 120 giây**.
Kết thúc `--send-lwt` đưa N01 về offline; bốn event đã đóng vẫn được lưu.

Điểm hiển thị là xác suất `predict_proba` của RF chưa hiệu chỉnh. Chính sách hiện
chấp nhận khi điểm cao nhất ≥ 0,70 và hơn điểm thứ hai ≥ 0,15, kèm đủ dữ liệu PM.
Đây không phải xác suất đã được kiểm chứng rằng sự kiện thực tế đúng.

## Kiểm chứng và báo cáo tuần

Đã kiểm tra toàn luồng dữ liệu qua ingest → detector/features → RF thật → DB/API,
dùng reviewer mock để đếm đúng nhánh gọi: **4 event, 12 dự đoán RF, 9 accepted,
3 uncertain; cả 3 lượt review thuộc event thứ tư**. Không gọi OpenAI hoặc Telegram
thật trong kiểm tra tự động này. Chạy lại kiểm tra artifact trên máy:

```powershell
$env:ML_DEMO_TEST_MODEL = 'local/ml09/synthetic-h01-v0.4-rf-realtime-v2'
.\.venv\Scripts\python.exe -X utf8 -m unittest backend.tests.test_replay_demo -v
```

Báo cáo tuần dùng cùng DB, chọn tuần hiện tại trên dashboard. Ví dụ tuần demo
ngày 15/12/2026 bắt đầu vào 14/12/2026:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.reports.weekly_calculator --db local/demo-ml-flow-v04.db --home H01 --room R01 --week-start 2026-12-14 --expected-seconds 800
```

Mẫu số 800 chỉ dành cho **đúng một lượt replay này trong DB mới**, không phải độ
phủ thu cả tuần. Khi có dữ liệu firmware hoặc nhiều lượt phát, dùng lịch thu phù hợp.
Kịch bản ba event cũ còn dưới tên `pilot_demo_legacy`, không phải demo RF này.

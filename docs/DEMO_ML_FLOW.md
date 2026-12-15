# Demo RF: thắp hương và một sự kiện mập mờ

`pilot_demo` hiện phát **290 mẫu giả lập trong khoảng 4 phút 49 giây**, lần lượt
thắp hương → ca mập mờ. Mỗi đoạn gồm 45 giây nền,
75 giây hoạt động và 25 giây hồi phục. Đây là dữ liệu chọn để minh họa luồng với
**synthetic v0.4 / RF realtime v2**, không phải tập kiểm tra độ chính xác.
Không gắn sẵn nhãn hoặc điểm vào gói MQTT; detector và RF xử lý dữ liệu như thường.
PM và VOC biến động mỗi giây; CO₂, nhiệt độ và độ ẩm biến động theo từng mẫu SCD40
mới mỗi 5 giây. Tín hiệu tăng dần, dao động khi hoạt động và giảm khi kết thúc;
SCD40 vẫn giữ cùng mẫu trong 5 giây theo nhịp firmware. Nền cũng có dao động nhỏ.

## Chuẩn bị

- Giữ Mosquitto chạy với `local/mosquitto-pilot.conf`, backend, frontend và Bot.
- Demo firmware trước, sau đó **rút ESP32 N01** để không trộn hai nguồn dữ liệu.
- Dừng rồi khởi động lại backend trước lượt replay để detector học lại nền sạch.
- MQTT hiện cấp quyền phát cho **H01/N01**, Bot dùng phòng **R01**. Không đổi sang N03/R02.
- Model phải là `local/ml09/synthetic-h01-v0.4-rf-realtime-v2`.

Nếu cần danh sách chỉ có hai event của lượt này, dùng một DB mới thay vì xóa DB
đang thu. Chạy một lần tại gốc repo, đổi tên file nếu tên này đã dùng:

```powershell
@'
from backend.app.core.db import Database
from backend.app.services.ingest import register_home, register_node
db = Database('local/demo-ml-incense.db')
db.init_schema()
register_home(db, 'H01', 'Demo H01')
register_node(db, 'N01', 'H01', 'R01')
db.close()
'@ | .\.venv\Scripts\python.exe -X utf8 -
```

Trong terminal backend, chạy lại với model và reviewer thật đã cấu hình key:

```powershell
$env:DB_PATH = 'local/demo-ml-incense.db'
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

Mặc định H01/N01/R01, đọc thông tin MQTT từ `.env`. Đầu lệnh phải báo **290 telemetry,
292 gói MQTT, khoảng 289 giây**. Dùng tốc độ 1 để snapshot nhận đủ dữ liệu đúng lúc.
Replay bù thời gian chờ gửi MQTT theo lịch phát để tránh trễ cộng dồn giữa các mẫu.

## Quan sát dashboard và Telegram

Thời gian dưới đây tính từ khi bắt đầu phát; có thể trễ thêm thời gian xử lý:

| Event | RF 30 giây / 60 giây / đóng event | Kết quả mong đợi | Điểm RF đã kiểm tra |
|---|---|---|---|
| Thắp hương | 1:17 / 1:47 / 2:09 | `incense`, cả ba `accepted`, không review LLM | khoảng 0,713 / 0,724 / 0,726 |
| Mập mờ | 3:42 / 4:12 / 4:33 | RF `uncertain` → gọi LLM | dưới ngưỡng chấp nhận |

Trong trang **Sự kiện**, chọn R01, mở từng event và xem các bản ghi `method=rf`.
Event thắp hương không có bản ghi `method=llm`. Bot hiện gửi câu hỏi cần xác nhận;
không có câu hỏi Telegram cho event được RF chấp nhận là đúng luồng hiện tại.

Event thứ hai có ứng viên RF chiên/xào ở 30/60 giây và nhang muỗi ở cuối, nhưng
điểm và khoảng cách giữa các ứng viên chưa đủ. Backend gọi reviewer cho các mốc
này: **một event cần review có thể có ba lượt gọi LLM**. Khi LLM trả câu hỏi,
dashboard hiện câu hỏi, Bot gửi sang Telegram; nội dung và kết luận của OpenAI
thật có thể khác mock. Nếu provider lỗi/timeout, giữ RF và xem log backend.

Để minh họa phản hồi, trả lời đúng câu hỏi Bot gửi rồi kiểm tra phần phản hồi
trong chi tiết event. Phản hồi lưu riêng với RF và ground truth; phần tự kết
luận lại event sau xác nhận chưa nằm trong lượt demo này.
Nếu LLM lặp lại cùng câu hỏi ở mốc khác trong event, web hiện phản hồi đã lưu
kèm mốc đã trả lời và ẩn form trùng. Nếu chưa trả lời, chỉ mốc mới nhất có form.
Bot cũng gộp các câu hỏi trùng; `/questions` chỉ liệt kê câu hỏi còn chờ.

Các event ngắn nên có mốc 30/60 giây và cuối, **không có mốc 120 giây**.
Kết thúc `--send-lwt` đưa N01 về offline; hai event đã đóng vẫn được lưu.

Điểm hiển thị là xác suất `predict_proba` của RF chưa hiệu chỉnh. Chính sách hiện
chấp nhận khi điểm cao nhất ≥ 0,70 và hơn điểm thứ hai ≥ 0,15, kèm đủ dữ liệu PM.
Đây không phải xác suất đã được kiểm chứng rằng sự kiện thực tế đúng.

## Kiểm chứng và báo cáo tuần

Đã kiểm tra toàn luồng dữ liệu qua ingest → detector/features → RF thật → DB/API,
dùng reviewer mock để đếm đúng nhánh gọi: **2 event, 6 dự đoán RF, 3 accepted,
3 uncertain; cả 3 lượt review thuộc event thứ hai**. Không gọi OpenAI hoặc Telegram
thật trong kiểm tra tự động này. Chạy lại kiểm tra artifact trên máy:

```powershell
$env:ML_DEMO_TEST_MODEL = 'local/ml09/synthetic-h01-v0.4-rf-realtime-v2'
.\.venv\Scripts\python.exe -X utf8 -m unittest backend.tests.test_replay_demo -v
```

Báo cáo tuần dùng cùng DB, **không cần chạy terminal tính báo cáo riêng**.
`.env` trên máy đã bật:

```dotenv
WEEKLY_REPORTS_ENABLED=true
WEEKLY_REPORTS_INTERVAL_S=60
```

Khởi động lại backend một lần sau khi đổi cấu hình. Backend tạo/cập nhật báo cáo
ngay khi khởi động và mỗi 60 giây cho tuần hiện tại và tuần trước, theo múi giờ
từng hộ, gồm từng phòng và cả nhà. Sau replay, đợi khoảng 60 giây rồi mở tab
Báo cáo tuần. Web mặc định chọn tuần hiện tại và tự tải lại mỗi 15 giây;
có thể bấm Tải lại để đọc sớm hơn. Tuần hiện tại là số liệu tạm tính.

Ngày demo 15/12/2026 thuộc tuần bắt đầu 14/12/2026. Nếu DB đã có nhiều lượt demo,
báo cáo gồm tất cả dữ liệu trong tuần, không chỉ hai event vừa phát. Chưa có lịch
thu thì độ phủ là `null`, không tự coi 290 mẫu là thu đủ tuần. R1 dùng mẫu câu từ
thống kê, không gọi OpenAI. Các tuần cũ hơn tuần trước vẫn có thể tính bằng CLI.
Nếu dùng CLI với lịch thu riêng (`--expected-seconds`), tắt worker tự động trước
để lần cập nhật nền không thay báo cáo đó bằng báo cáo chưa khai báo lịch thu.
Kịch bản ba event cũ còn dưới tên `pilot_demo_legacy`, không phải demo RF này.

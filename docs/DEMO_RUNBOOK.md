# Kịch bản chạy và demo toàn dự án

**Demo RF v0.4 hiện tại:** dùng [DEMO_ML_FLOW.md](DEMO_ML_FLOW.md) cho một event
thắp hương được RF chấp nhận và một event cần LLM. Các lệnh model v0.3/N03/R02 bên dưới
là kịch bản tích hợp cũ; `pilot_demo` nay là chuỗi hai event có dao động, dài gần 5 phút.

Áp dụng cho máy Windows hiện tại: `D:\Documents\BTL_IoT_2026.1`.
Mỗi khối terminal dưới đây chạy trong **PowerShell riêng**, giữ các tiến trình
broker/backend/frontend/Bot đang chạy trong lúc demo. Python dùng thẳng `.venv`
và `-X utf8`, không cần activate hoặc thay ExecutionPolicy.

## 1. Mức độ sẵn sàng

| Phần | Đã xác minh | Còn cần nghiệm thu |
|---|---|---|
| Tâm: ESP32/cảm biến | Build `sensor-node` và `esp32dev`, test protocol và bộ đệm pass | Chạy trên board thật, cấu hình Wi-Fi/broker, thử mất mạng/reset |
| Thuỷ: MQTT/DB/API/Bot | Broker thật → DB/API; client Bot tạo/kết thúc nhãn qua HTTP; test Bot pass | Telegram long polling và người dùng thật chưa thử trong lượt kiểm tra |
| Thành: ML | ML01–ML09, RF realtime, prediction 30/60/120 giây và cuối, confidence null | Đánh giá lại với dữ liệu thu thật; model hiện dùng dữ liệu synthetic |
| Phúc: Dashboard/LLM/báo cáo | 126 test frontend và build pass; client gọi API thật; LLM mock và báo cáo tuần đã tích hợp | OpenAI thật và toàn bộ giao diện với người dùng thật cần diễn tập |

**Đủ để demo tích hợp bằng replay và LLM mock. Chưa thể tuyên bố toàn bộ hệ thống
đã nghiệm thu trên thiết bị/dịch vụ thật.** Kịch bản mock bên dưới không cần
OpenAI key; khi chạy reviewer thật, dùng key riêng trong `.env` theo bước 10.

## 2. Chuẩn bị một lần

Chạy tại gốc repo. Máy hiện tại đã có dependency, model RF và cấu hình frontend;
không cần cài hoặc train lại trước mỗi lần demo. Không copy đè `.env` đang có.

```powershell
cd D:\Documents\BTL_IoT_2026.1
Test-Path .venv\Scripts\python.exe
Test-Path local\ml09\synthetic-h01-v0.3-rf-realtime-v1\model.joblib
Test-Path frontend\.env.local
```

Cả ba kết quả cần là `True`. Nếu mất artifact model nhưng export/dataset vẫn có:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m ml.runtime_model --input local/ml06/synthetic-h01-v0.3 --export exports/synthetic-h01-v0.3 --out local/ml09/synthetic-h01-v0.3-rf-realtime-v1
```

Chọn thư mục mới nếu bộ artifact cũ khác code/dữ liệu. Không ghi đè dataset đã khóa.

Tạo **DB demo riêng**, chỉ đăng ký hộ/nút, không nạp reading hoặc sự kiện mẫu cũ:

```powershell
@'
from backend.app.core.db import Database
from backend.app.services.ingest import register_home, register_node
db = Database('local/demo-presentation.db')
db.init_schema()
register_home(db, 'H01', 'Demo H01')
register_node(db, 'N01', 'H01', 'R01')
register_node(db, 'N03', 'H01', 'R02')
db.close()
print('Demo DB ready: N01/R01 = ESP32, N03/R02 = replay')
'@ | .\.venv\Scripts\python.exe -X utf8 -
```

Lệnh đăng ký có thể chạy lại. DB giữ dữ liệu các lượt demo trước; chọn tên DB
khác nếu muốn một buổi demo mới. Các lệnh backend và báo cáo bên dưới phải cùng
trỏ tới DB này. DB thu thật `indoor_v1.db` không dùng cho kịch bản này.

## 3. Terminal 1 — Mosquitto

Nếu broker đã chạy ở cổng 1883 thì dùng broker đó, không bật thêm một bản trùng
cổng. Khi chưa có broker và chỉ demo replay trên laptop:

```powershell
& 'C:\Program Files\mosquitto\mosquitto.exe' -v
```

Để ESP32 qua Wi-Fi cũng kết nối được, dùng cấu hình LAN riêng. Ví dụ cho mạng
demo nội bộ không dùng MQTT authentication:

```powershell
cd D:\Documents\BTL_IoT_2026.1
@'
listener 1883
allow_anonymous true
'@ | Set-Content -Encoding ascii local\mosquitto-demo-lan.conf
& 'C:\Program Files\mosquitto\mosquitto.exe' -c .\local\mosquitto-demo-lan.conf -v
```

Chỉ chạy **một** trong hai lệnh bật broker. Nếu broker của nhóm có user/password,
dùng cấu hình broker đó và giá trị tương ứng trong `.env`/`firmware/src/config.h`.
ESP32 dùng IP LAN của laptop làm `MQTT_HOST`, không dùng `127.0.0.1`; máy cần cho
phép kết nối tới cổng MQTT qua mạng demo.

## 4. Terminal 2 — Backend, MQTT ingest, RF và LLM mock

```powershell
cd D:\Documents\BTL_IoT_2026.1
$env:DB_PATH = 'local/demo-presentation.db'
$env:MQTT_ENABLED = 'true'
$env:ML_PIPELINE_MODE = 'model'
$env:ML_MODEL_PATH = 'local/ml09/synthetic-h01-v0.3-rf-realtime-v1'
$env:LLM_REVIEW_MODE = 'mock'
.\.venv\Scripts\python.exe -X utf8 -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

Đợi backend khởi động và broker nhận subscriber. Không dùng `--reload` khi bật
MQTT. Mở `http://127.0.0.1:8000/health` (mong đợi `{"ok":true}`), Swagger ở
`http://127.0.0.1:8000/docs`. Nếu đã có backend ở cổng 8000, dừng bản đó bằng
Ctrl+C trước khi chạy bản demo trỏ đúng DB; không chạy hai backend chung client ID.

## 5. Terminal 3 — Dashboard

```powershell
cd D:\Documents\BTL_IoT_2026.1\frontend
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Mở **http://127.0.0.1:5173**. Header phải ghi backend thật, không phải
`Dữ liệu mẫu (fixture)`. File `.env.local` hiện đã được cấu hình API/token user
H01. Nếu đổi file đó, khởi động lại Vite.

Trình tự trình bày giao diện: Tổng quan → Lịch sử → Sự kiện → Báo cáo tuần.

## 6. Terminal 4 — Demo phát thải bằng replay

Chạy sau khi broker và backend đã kết nối:

```powershell
cd D:\Documents\BTL_IoT_2026.1
.\.venv\Scripts\python.exe -X utf8 -m backend.scripts.replay_demo --scenario frying --node N03 --room R02 --speed 1 --send-lwt
```

Kịch bản khoảng **3 phút 20 giây**. N03/R02 dành cho replay; ESP32 thật giữ
N01/R01 nên hai nguồn không trộn vào cùng detector. Không replay vào N01 trong
lúc ESP32 N01 đang phát dữ liệu.

| Thời gian xấp xỉ từ khi phát | Điều cần quan sát |
|---|---|
| 0–60 giây | N03 online, readings nền xuất hiện, detector học nền |
| 62 giây | Event mở |
| 92 / 122 / 182 giây | Prediction ở 30/60/120 giây tính từ `detected_at` |
| 194 giây | Event đóng và có prediction cuối |
| Kết thúc | `--send-lwt` đưa N03 offline; event/prediction vẫn đọc được |

Trong tab Sự kiện, chọn phòng **R02**, mở event mới nhất, xem các prediction
`rf`, `confidence=null`, trạng thái `uncertain` và các lượt `llm` riêng. LLM đang
là mock; đây không phải phản hồi OpenAI thật. Trong tab Lịch sử, chọn N03 và bấm
tải lại để thấy đỉnh PM2.5 cùng vùng event.

Không tăng tốc 5× để chứng minh nhận diện sớm: reading gửi lại muộn không được
dùng cho snapshot ở mốc quá khứ. Dùng `--speed 1` cho kịch bản chính.

Nếu muốn thêm kịch bản, chạy **lần lượt**, không đồng thời trên N03:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.scripts.replay_demo --scenario occupied_room --node N03 --room R02 --speed 1 --send-lwt
.\.venv\Scripts\python.exe -X utf8 -m backend.scripts.replay_demo --scenario pilot_demo --node N03 --room R02 --speed 1 --send-lwt
```

## 7. Terminal 5 — Demo Telegram Bot

Máy hiện có token Bot và mapping chat trong `.env`; chưa nghiệm thu tài khoản
thật trong các lượt kiểm tra tự động. Chạy khi backend demo đã bật:

```powershell
cd D:\Documents\BTL_IoT_2026.1
.\.venv\Scripts\python.exe -X utf8 -m backend.bot.main
```

Trong Telegram, gửi trực tiếp cho Bot:

```text
/start
/status
/new
/active
/history
/questions
```

Dùng `/new` rồi chọn nguồn để bắt đầu nhãn; `/active` để kết thúc; `/history`
để xem/sửa; `/questions` để trả lời câu hỏi LLM. Câu trả lời được lưu riêng với
prediction và không tự trở thành ground truth đánh giá.

Mapping chat có thể đang trỏ R01. Nếu muốn gán nhãn/nhận câu hỏi cho replay ở
R02, sửa `room_id` của **chính chat đã cấu hình** trong `TELEGRAM_CHAT_HOMES_JSON`
thành R02 rồi khởi động lại Bot. Giữ token/chat ID trong `.env`, không đưa vào
tài liệu hoặc source. Sau demo có thể trả mapping về R01 cho ESP32 thật.

## 8. Báo cáo tuần và khuyến nghị

Hiện có worker tự động trong backend: bật `WEEKLY_REPORTS_ENABLED=true` trong
`.env`, khởi động lại backend. Báo cáo tuần hiện tại và tuần trước được tạo lúc
khởi động, cập nhật mặc định mỗi 60 giây; web mở tuần hiện tại và tự đọc mỗi
15 giây. Xem [hướng dẫn hiện tại](DEMO_ML_FLOW.md#kiểm-chứng-và-báo-cáo-tuần).
Các lệnh CLI dưới đây dành cho chạy thủ công hoặc tính các tuần cũ hơn. Tắt
worker tự động nếu muốn giữ báo cáo CLI có lịch thu riêng.

Sau khi replay xong, lấy ngày thứ Hai của tuần demo theo giờ Việt Nam:

```powershell
cd D:\Documents\BTL_IoT_2026.1
$demoWeekStart = .\.venv\Scripts\python.exe -X utf8 -c "from datetime import datetime,timedelta; from zoneinfo import ZoneInfo; d=datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date(); print((d-timedelta(days=d.weekday())).isoformat())"
.\.venv\Scripts\python.exe -X utf8 -m backend.reports.weekly_calculator --db local/demo-presentation.db --home H01 --week-start $demoWeekStart
```

Tab Báo cáo tuần mặc định chọn **tuần hiện tại**. Chưa khai báo lịch thu thì độ
phủ chưa xác định; nếu đặt mẫu số cả tuần, vài phút demo sẽ có độ phủ thấp nên
có thể không có khuyến nghị.

Để trình diễn nhánh khuyến nghị với **lịch thu demo 200 giây của R02**, chỉ dùng
sau đúng một lượt `frying` 200 mẫu trong DB demo mới:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.reports.weekly_calculator --db local/demo-presentation.db --home H01 --room R02 --week-start $demoWeekStart --expected-seconds 200
```

Chọn phòng R02 trên dashboard và tải lại. Nói rõ đây là độ phủ theo lịch thu
200 giây để demo; không gọi đó là thu đủ cả tuần. R1 hiện diễn đạt theo mẫu câu
từ thống kê backend, không gọi OpenAI. Không dùng mẫu số 200 cho đợt thu thật.

## 9. Demo phần cứng của Tâm

Theo [SENSOR_NODE.md](../firmware/SENSOR_NODE.md) để kiểm tra đấu nối và cấu hình
Wi-Fi/broker trong `firmware/src/config.h`. Nút thật dùng H01/N01/R01.

```powershell
cd D:\Documents\BTL_IoT_2026.1
$demoPio = Join-Path $env:USERPROFILE '.platformio\penv\Scripts\pio.exe'
& $demoPio device list
& $demoPio run --project-dir firmware --environment sensor-node
```

Sau khi xác định cổng, ví dụ COM5, nạp và mở Serial Monitor:

```powershell
& $demoPio run --project-dir firmware --environment sensor-node --target upload --upload-port COM5
& $demoPio device monitor --port COM5 --baud 115200
```

COM5 chỉ là ví dụ; thay bằng cổng vừa liệt kê. Đợi đồng bộ giờ, kiểm tra cờ cảm
biến và N01 online/readings trên dashboard. Broker LAN và backend phải chạy
trước. Không mở hai chương trình cùng giữ cổng Serial.

Có thể xem gói MQTT trong terminal khác:

```powershell
& 'C:\Program Files\mosquitto\mosquitto_sub.exe' -h 127.0.0.1 -p 1883 -t 'iot/v1/H01/N01/#' -v
```

## 10. Nếu muốn demo OpenAI thật

Điền key hợp lệ vào `OPENAI_API_KEY` trong `.env` riêng. Nếu đã điền thì giữ
nguyên và kiểm tra kết nối bằng:

```powershell
cd D:\Documents\BTL_IoT_2026.1
.\.venv\Scripts\python.exe -X utf8 -m llm.reviewer
```

Sau khi lệnh trên thành công, dừng backend mock, giữ các thiết lập ở Terminal 2
và đổi biến trong **terminal backend** trước khi chạy lại uvicorn:

```powershell
$env:LLM_REVIEW_MODE = 'real'
.\.venv\Scripts\python.exe -X utf8 -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
```

Backend tự gọi reviewer khi RF uncertain. Timeout/lỗi provider giữ nguyên RF.
Nếu chỉ cần kịch bản đã kiểm chứng, dùng mock và giới thiệu đúng là mock.

## 11. Demo riêng phần ML, kiểm tra API và chạy test

Không cần train lại trong lúc trình bày luồng tích hợp. Nếu muốn minh hoạ các bước:

```powershell
cd D:\Documents\BTL_IoT_2026.1
.\.venv\Scripts\python.exe -X utf8 -m ml.readings
.\.venv\Scripts\python.exe -X utf8 -m ml.replay --baseline
$demoRunTag = Get-Date -Format 'yyyyMMdd-HHmmss'
.\.venv\Scripts\python.exe -X utf8 -m ml.train --input local/ml06/synthetic-h01-v0.3 --out "local/demo-ml07-$demoRunTag"
.\.venv\Scripts\python.exe -X utf8 -m ml.evaluate --input local/ml06/synthetic-h01-v0.3 --export exports/synthetic-h01-v0.3 --out "local/demo-ml08-$demoRunTag"
```

ML08 dùng mốc từ nhãn thật; backend dùng artifact ML09 theo mốc phát hiện.
Giới thiệu đây là kết quả trên synthetic một hộ, không khẳng định độ chính xác
trên dữ liệu thu thật. Báo cáo: [ML07](../ml/ML07_RESULTS.md),
[ML08](../ml/ML08_RESULTS.md), [ML09](../ml/ML09_RESULTS.md).

Xem event replay qua API bằng token demo đã có trên máy:

```powershell
curl.exe -s http://127.0.0.1:8000/health
$demoHeaders = @{ Authorization = 'Bearer dev-home-h01' }
$demoEvents = Invoke-RestMethod -Headers $demoHeaders -Uri 'http://127.0.0.1:8000/api/v1/events?home_id=H01&room_id=R02&limit=5'
$demoEvents.items | Select-Object event_id, status, start_at, end_at
$demoEventId = $demoEvents.items[0].event_id
$demoDetail = Invoke-RestMethod -Headers $demoHeaders -Uri "http://127.0.0.1:8000/api/v1/events/$demoEventId"
$demoDetail.predictions | Format-Table window_s, method, source_label, confidence, decision_status
```

Token trên là giá trị demo của dự án; nếu cấu hình đã đổi, dùng user token H01
tương ứng. Swagger cũng cho phép xem các endpoint sau khi Authorize.

Các lệnh kiểm tra trước buổi trình bày:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend/tests -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
.\.venv\Scripts\ruff.exe check backend/app backend/tests
.\.venv\Scripts\python.exe -X utf8 contracts/check_fixtures.py
cd frontend
npm.cmd test
npm.cmd run build
```

## 12. Thứ tự trình bày và kết thúc

1. Tổng quan kiến trúc và trạng thái N01 thật, nếu có board.
2. Bật replay N03, quan sát readings, event và các mốc RF.
3. Mở event để phân biệt RF gốc, LLM mock và confidence null.
4. Dùng Bot tạo/kết thúc nhãn hoặc trả lời câu hỏi ở đúng phòng đã mapping.
5. Tính báo cáo tuần, giải thích độ phủ và khuyến nghị R1.
6. Trình bày metric ML07/ML08 và giới hạn dữ liệu giả lập.

Kết thúc replay trước, rồi Ctrl+C Bot, frontend, backend; dừng broker sau cùng
nếu chính bạn vừa bật cho demo. Không xóa DB để làm lại; dùng một tên DB demo
mới và sửa các lệnh liên quan cho khớp.

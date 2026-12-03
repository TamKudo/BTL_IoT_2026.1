# Hướng dẫn phát triển prototype

Tài liệu này mô tả giao diện prototype đang chạy. Công việc mới dùng [contract v1](Data_API_Contract.md), [fixture chung](../contracts/README.md) và [phân công thư mục](TEAM_WORKFLOW.md).

Cấu hình phần cứng đã chọn dùng Nova SDS011 và SGP40. Mô tả telemetry bên dưới phản ánh prototype PMS5003 và SGP41 trong repository. Xem [kế hoạch phần cứng](../PLAN.md#3-hardware-cần-chuẩn-bị) cho cấu hình mới.

## 1. Cấu trúc và hiện trạng

- `firmware/`: PlatformIO, Arduino C++ cho `esp32dev`. `src/main.cpp` đọc PMS5003, SGP41 và SCD40, tạo JSON và gửi MQTT. `src/config.example.h` là cấu hình mẫu. Chưa xác nhận build/nạp trên board thật.
- `backend/server.py`: HTTP API localhost, SQLite, lưu nhãn và detector PM2.5. Backend HTTP và các bài kiểm thử dùng thư viện chuẩn Python.
- `backend/mqtt_ingest.py`: MQTT subscriber dùng `paho-mqtt`, kiểm tra ID trên topic rồi chuyển dữ liệu vào `Store`.
- `backend/simulate.py`: gửi 100 bản ghi tổng hợp để kiểm tra luồng HTTP → DB → detector.
- `tests/test_pipeline.py`: kiểm thử lưu mẫu, chống trùng, detector, nhãn và đầu vào không hợp lệ.
- `docs/`: context và hướng dẫn chung. `PLAN.md` tại thư mục gốc giữ kế hoạch chi tiết.

Các thư mục `ml/`, `llm/`, `frontend/` đã có hướng dẫn bắt đầu. Telegram, feature extraction, mô hình phân loại, LLM, báo cáo tuần và frontend đang ở mốc chuẩn bị triển khai.

## 2. Chạy demo trên Windows

Mở terminal tại thư mục gốc repository. Dự án nhắm Python 3.11 trở lên; đợt rà soát này chạy kiểm thử bằng Python 3.12.10.

Terminal 1:

```powershell
python backend/server.py --db .\indoor.db --port 8000
```

Terminal 2, cũng tại thư mục gốc:

```powershell
python backend/simulate.py
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/events
```

Một lần chạy mô phỏng tạo 100 mẫu, một sự kiện có kết thúc, `source=unknown` và `confidence=0`. Chạy lại tạo `boot_id` khác nên thêm dữ liệu mới. Đây là dữ liệu tổng hợp với `home_id=demo`, cần loại khỏi mọi tập đánh giá dữ liệu thực.

Kiểm thử backend, không cần broker hoặc phần cứng:

```powershell
python -m unittest discover -s tests -v
```

## 3. Chạy MQTT ingest

Cần broker chạy riêng; repository chưa kèm cấu hình hay tiến trình broker. Trong terminal worker tại thư mục gốc:

```powershell
python -m pip install -r backend/requirements.txt
$env:MQTT_HOST = '192.168.1.10'
$env:MQTT_PORT = '1883'
$env:DB_PATH = Join-Path (Get-Location).Path 'indoor.db'
python backend/mqtt_ingest.py
```

HTTP server ở mục 2 và worker phải trỏ cùng tệp SQLite. `--db` của server và `DB_PATH` của worker là hai cách cấu hình riêng; file `.env` chưa được tự động đọc.

- Telemetry: `indoor/{home_id}/{node_id}/telemetry`, QoS 1, không retain.
- Status: `indoor/{home_id}/{node_id}/status`, payload chuỗi `online`/`offline`, retained và có LWT phía firmware.
- Worker hiện chỉ subscribe telemetry, chưa ghi trạng thái status/LWT vào DB.
- ID nhà/nút trong telemetry phải khớp topic. Gói sai bị ghi lỗi ra console; chưa có nơi lưu gói bị từ chối (quarantine).
- Chưa có cấu hình tài khoản/TLS trong firmware và worker; bản hiện tại dành cho mạng lab cô lập.

Mỗi tiến trình `Store` có state detector trong RAM riêng. Chỉ dùng một tiến trình nhận dữ liệu cho mỗi node; khi đang ingest node thật qua MQTT, dùng HTTP để truy vấn/ghi nhãn. Gửi telemetry của cùng node vào cả hai tiến trình có thể chia cắt trạng thái phát hiện sự kiện dù DB vẫn chống trùng.

## 4. Giao diện HTTP hiện có

Server bind `127.0.0.1`, mặc định cổng 8000. Chưa có xác thực hoặc dashboard đồ họa.

- `GET /health`: trả `{"ok": true}` khi HTTP server đang trả lời; chưa kiểm tra broker, cảm biến hay toàn bộ pipeline.
- `POST /telemetry`: nhận một object JSON, lưu mẫu và cập nhật detector. Trả `{"duplicate": false}` cho mẫu mới, `{"duplicate": true}` khi khóa mẫu đã tồn tại.
- `GET /samples`: lọc `home`, `node`, `room`, `start`, `end`. Mốc thời gian Unix giây; trả tối đa 2000 dòng mới nhất trong khoảng, sắp xếp giảm dần theo `ts`.
- `POST /labels`: lưu một khoảng nhãn đã có cả đầu và cuối. Trả `{"id": ...}`; chưa có API bắt đầu phiên đang mở, kết thúc phiên hay sửa nhãn.
- `GET /labels`: lọc `home`, `start`, `end`; tối đa 2000 dòng, sắp xếp giảm dần theo `start`.
- `GET /events`: lọc `home`, `node`, `start`, `end`; tối đa 2000 dòng, sắp xếp giảm dần theo `start`.

Với `/events` và `/labels`, bộ lọc thời gian hiện xét thời điểm bắt đầu, chưa phải truy vấn mọi khoảng giao nhau với cửa sổ. Chưa có phân trang/export toàn bộ dataset. Trường `payload` trong kết quả `/samples` và `details` trong `/labels` là **chuỗi JSON** lấy từ DB, cần parse thêm khi sử dụng.

POST nhận tối đa 16 KiB theo `Content-Length`. JSON lỗi, trường bắt buộc thiếu hoặc giá trị được kiểm tra không hợp lệ trả HTTP 400, dạng `{"error": "..."}`. Chưa có mã lỗi chuẩn hóa theo contract.

Ví dụ nhãn thử nghiệm, mốc thời gian cần thay bằng khoảng quan sát thực tế:

```json
{
  "home_id": "home01",
  "source": "incense",
  "start": 1794190000,
  "end": 1794190600,
  "details": {"window": "open", "fan": false, "people": 2}
}
```

`home_id` là chuỗi dài 1–64 ký tự; `start`/`end` là số Unix giây dương, `end > start`; `details` nếu có phải là object. Nhãn hiện hỗ trợ `incense`, `frying`, `boiling`, `mosquito_coil`, `cleaning`, `crowded`, `outdoor`, `unknown`. Chưa có mã riêng hoặc quy trình chuẩn cho nền và nhiều nguồn đồng thời. Có thể ghi chú trong `details`, nhưng chưa coi đó là nhãn đa nguồn dùng được trực tiếp cho ML.

## 5. Telemetry đang sử dụng

Ví dụ hợp lệ cho thử nghiệm phần mềm; chưa biểu diễn tất cả trường firmware:

```json
{
  "schema": 1,
  "home_id": "demo",
  "node_id": "node01",
  "room_id": "kitchen",
  "boot_id": "demo-boot-001",
  "seq": 0,
  "ts": 1794190000,
  "ntp_synced": true,
  "pm25": 5,
  "pms_valid": true
}
```

- Bắt buộc khi ingest: `home_id`, `node_id`, `room_id`, `boot_id` là chuỗi dài 1–64; `seq` là số nguyên từ 0 đến `2^63 - 1`; `ts` là số dương hữu hạn nhỏ hơn `2^63`. Boolean không được chấp nhận thay số.
- Khóa chống trùng SQLite: `(home_id, node_id, boot_id, seq)`. Gói sau cùng khóa bị bỏ qua kể cả khi nội dung khác; chưa có cảnh báo xung đột payload.
- `ts` là Unix giây UTC. DB tự ghi thêm `received` bằng thời gian backend nhận. Firmware có `uptime_ms`; chưa có đầy đủ timestamp riêng cho từng sensor/thời điểm gửi.
- Trường đo có thể vắng mặt khi sensor lỗi hoặc chưa có dữ liệu. Không thay giá trị thiếu bằng 0. Backend kiểm tra kiểu số hữu hạn cho PM, CO₂, VOC/NOx, T/RH; chưa kiểm tra đầy đủ miền vật lý, mảng đếm hạt, cờ chất lượng hoặc tính nhất quán giữa các trường.
- PM `pm1`/`pm25`/`pm10`: µg/m³, firmware đang lấy trường atmospheric của PMS5003. `particles_per_0_1l`: sáu số đếm tích lũy theo các ngưỡng kích thước, không phải sáu bin độc lập.
- `co2` dùng ppm, `temperature` dùng °C, `humidity` dùng %RH. Prototype SGP41 trả `voc_raw` và `nox_raw` theo ticks. SGP40 chỉ cung cấp `voc_raw`. Nếu đưa dữ liệu SGP40 vào HTTP prototype, bỏ trường `nox_raw` vì API cũ chỉ nhận số khi trường này có mặt. Contract v1 đã bỏ trường `nox_raw` và dùng `sensor_flags.sgp40` theo [quy ước chuyển đổi](Data_API_Contract.md#5-chuyển-từ-prototype-hiện-tại).
- Firmware phát gói khoảng 1 Hz. `scd_age_ms` ghi tuổi số đo SCD40 được lặp; không coi mỗi gói là một mẫu CO₂ mới độc lập.
- Firmware prototype còn phát `sgp_conditioning`, `pms_valid`, `scd_valid`, `sgp_valid`. `sgp_conditioning` mô tả trình tự của SGP41. Backend chưa áp dụng đầy đủ các cờ này vào mọi trường đo.
- Chưa có NTP, firmware gửi `ts=null`; backend hiện từ chối và chưa lưu quarantine. Không được thay timestamp đo bằng timestamp nhận khi bổ sung replay.
- Firmware có `schema=1`, nhưng backend hiện chưa kiểm tra phiên bản schema; cần thống nhất chính sách khi có contract.

## 6. Detector đang làm gì

Detector chỉ dùng PM2.5 theo từng `(home_id, node_id)`, bỏ qua mẫu thiếu `pm25` hoặc có `pms_valid=false`.

1. Mẫu đầu làm mức nền; khi chưa có sự kiện và không vượt ngưỡng cao, cập nhật EMA với hệ số 0.02.
2. Ba mẫu liên tiếp cao hơn nền 15 µg/m³ mở sự kiện tại thời điểm mẫu thứ ba.
3. Theo dõi đỉnh; mười mẫu liên tiếp thấp hơn nền 5 µg/m³ kết thúc sự kiện tại mẫu thứ mười.
4. Gap lớn hơn 30 giây khởi tạo lại nền và đóng sự kiện đang theo dõi ở timestamp hợp lệ trước gap. Mẫu đến muộn được lưu nhưng không cập nhật ngược state detector.

Các ngưỡng trên là tham số prototype. Đếm mẫu không bảo đảm tương đương số giây khi nhịp thu thiếu hoặc không đều. Chưa backdate thời điểm bắt đầu, phân biệt đầy đủ các lý do kết thúc, phát hiện đa biến hoặc trích đặc trưng tại 30/60/120 giây.

Mọi sự kiện hiện trả `unknown`, confidence 0; chưa có classifier hay confidence đã hiệu chỉnh. Nhãn người dùng lưu riêng trong `labels`, chưa tự ghép với sự kiện hoặc ghi đè dự đoán.

State detector chưa lưu bền vững. Restart làm mất mức nền và sự kiện đang theo dõi trong RAM; sự kiện mở trong DB có thể còn `end=null`. Cần cơ chế phục hồi/đóng sự kiện có lý do trước thu dữ liệu chính thức.

## 7. Các bước triển khai tiếp

1. Dùng draft và fixture chung để triển khai từng module, rồi thử đường chuyển từ giao diện prototype sang v1 theo [contract](Data_API_Contract.md#5-chuyển-từ-prototype-hiện-tại).
2. Tích hợp parser SDS011 và trình điều khiển SGP40 rồi build/nạp firmware trên đúng board. Kiểm tra từng sensor, nguồn và chu kỳ dữ liệu. Hoàn thiện cờ warm-up, nhận diện mẫu mới, queue offline, PUBACK và health telemetry.
3. Bổ sung quarantine, status/LWT, giám sát seq/gap và phục hồi detector. Chạy thử MQTT → DB → truy vấn trên phần cứng thật.
4. Làm Telegram gán nhãn và pilot; ghi phiên bản firmware, thời gian thu, node/nhà ẩn danh, số mẫu thiếu và nguồn gốc dữ liệu thật/tổng hợp.
5. Xây feature pipeline và rule baseline, rồi RF/XGBoost. Khóa split theo sự kiện/nhà, dùng đặc trưng chỉ có đến thời điểm dự đoán và báo cáo detection latency cùng macro-F1.
6. Hoàn thiện F6–F8: LLM cho ca mơ hồ, báo cáo tuần và dashboard. Giữ riêng nhãn, ML gốc và kết quả LLM; edge ML trên ESP32 là mục tiêu mở rộng.

Xem [PLAN.md](../PLAN.md) để theo dõi mốc 12 tuần và điều kiện nghiệm thu. Bản prototype hiện đủ thử luồng phần mềm; cần hoàn thiện các bước thu/lưu dữ liệu trước khi dùng cho đợt thu chính thức.

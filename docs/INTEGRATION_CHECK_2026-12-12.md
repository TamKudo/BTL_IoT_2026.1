# Kiểm tra tích hợp toàn dự án · 12/12/2026

Đã commit riêng ML-08: **`da3f274`** (`feat(ml): evaluate early recognition and
detector metrics for ML08`). Commit gồm evaluator, test, báo cáo ML-08 và tài
liệu ML liên quan. Bộ sinh synthetic v0.3 đã sửa ở lượt trước vẫn là thay đổi
backend chưa commit; log người dùng đang stage không nằm trong commit ML-08.

## Cập nhật sau khi khắc phục ML-09

Các phát hiện dưới đây là biên bản **trước sửa**. Những vấn đề phần mềm và cấu
hình đã được xử lý trong [bàn giao ML09](../ml/ML09_RESULTS.md):

| Phát hiện | Trạng thái sau sửa |
|---|---|
| Reading nhận sau `as_of` lọt vào snapshot | Giữ `received_at`, lọc đúng giờ nhận; ca đỉnh 999 đã trả đúng 80 |
| RF chưa nối backend | Có `ml.pipeline`, artifact `rf-realtime-v1` theo đồng hồ `detected_at` và mode `model` |
| `.venv` thiếu dependency ML | Đã cài đủ gói từ `ml/requirements.txt` sau xác nhận, `pip check` pass |
| Local ML/LLM tắt | Đã chọn `model` + `mock`, cấu hình đường dẫn artifact |
| Frontend chỉ mock | Đã cấu hình `.env.local` dùng API thật với user token hiện có |

Đã chạy lại luồng MQTT thật với đoạn sự kiện đúng nhịp 1 Hz: 1 event đóng,
4 prediction RF ở 30/60/120 giây và cuối, 4 review LLM mock, client frontend/Bot
đọc/ghi thành công. Các giới hạn phần cứng và provider thật ở mục 6 vẫn còn;
chúng chưa được thay thế bằng kết quả mô phỏng.

Phần tiếp theo giữ chi tiết kiểm tra trước sửa trên code tích hợp của Tâm,
Thuỷ, Thành và Phúc để đối chiếu nguyên nhân và cách tái hiện.

## 1. Lỗi đã tái hiện: snapshot dùng reading nhận sau `as_of`

**Ưu tiên cao khi đánh giá nhận diện sớm hoặc xử lý gói đến chậm.**

[`RealtimeMlOrchestrator.process_reading`](../backend/app/workers/ml_orchestrator.py)
bỏ `received_at` trước khi đưa reading sang adapter. Khi đến mốc dự đoán, adapter
truyền bộ đệm đã mất giờ nhận sang `ml.features.extract_features`. Hàm trích đặc
trưng vì vậy chỉ còn lọc theo giờ đo và có thể dùng gói chưa sẵn có tại `as_of`.

Ca tái hiện bằng code ML/backend thật, không mock detector/classifier:

| Trường | Giá trị |
|---|---|
| Event `start_at` | `2026-12-12T00:00:40.000Z` |
| `detected_at` | `2026-12-12T00:00:42.000Z` |
| Prediction 30 s, `as_of` | `2026-12-12T00:01:12.000Z` |
| Reading đo tại `as_of`, PM2.5 | `999` |
| `received_at` của reading đó | `2026-12-12T00:01:15.000Z` |
| Đỉnh PM2.5 backend lưu trong prediction | **999** |
| Đỉnh khi gọi `extract_features` với giờ nhận đầy đủ | **80** |

Reading đến sau mốc 3 giây vẫn làm thay đổi snapshot được gắn `as_of` trước đó.
Điều này không khớp [contract mục 1.4](Data_API_Contract.md), yêu cầu dữ liệu đã
sẵn có tới mốc dự đoán. ML-06/ML-08 giữ giờ nhận khi dựng snapshot, nên cũng có
khác biệt giữa đường đánh giá offline và orchestrator realtime.

Test hiện tại trong `backend/tests/test_ml_orchestrator.py` lại yêu cầu bỏ
`received_at` để hỗ trợ replay lịch sử. Cần thống nhất sửa đường realtime và cách
giả lập đồng hồ replay, thay vì bỏ điều kiện giờ nhận cho mọi trường hợp. Chưa
thay đổi logic này trong lượt kiểm tra.

Tái hiện riêng lỗi, không chạy broker:

```powershell
python -c "import runpy; m=runpy.run_path('local/project-audit-20261212/smoke_check.py'); print(m['late_sample_repro']())"
```

## 2. RF chưa được nối vào backend realtime

`resolve_ml_pipeline('model')` cố import `ml.pipeline.create_pipeline`, nhưng
repo hiện chưa có `ml/pipeline.py`. Kết quả đã kiểm tra là **`None`**, kèm warning
rằng điều phối ML bị tắt. Backend vẫn khởi động và ingest MQTT, nhưng đặt
`ML_PIPELINE_MODE=model` hiện chưa tạo được event/prediction RF.

Pipeline `rule` đã chạy được end-to-end. Các model ML-07/ML-08 là artifact
offline; adapter realtime và việc chọn đúng đồng hồ/cửa sổ vẫn thuộc ML-09.
Không tự dùng RF cuối event của ML-07 cho các mốc sớm.

## 3. Môi trường và cấu hình local

| Mục kiểm tra | Trạng thái xác minh |
|---|---|
| `.venv` chạy toàn bộ `tests/` | Fail import 2 module test ML-07/ML-08: thiếu `joblib`; môi trường này cũng chưa có NumPy/scikit-learn |
| `.venv` chạy `backend/tests/` | Pass 91 test; lỗi môi trường nằm ở phần dependency ML tùy chọn |
| Python hệ thống chạy `tests/` | Pass 142 test, có đủ dependency ML |
| `pip check` ở cả hai môi trường | Pass; lệnh này không phát hiện gói tùy chọn chưa được cài |
| `.env`: `MQTT_ENABLED` | `true` |
| `.env`: `ML_PIPELINE_MODE` | `off` — ingest hoạt động nhưng không gọi detector/classifier |
| `.env`: `LLM_REVIEW_MODE` | `off` — review LLM chưa được bật |
| `frontend/.env.local` | Chưa có; theo `src/config.js`, thiếu token thì dashboard dùng fixture mock |

Để demo baseline tích hợp, chọn `ML_PIPELINE_MODE=rule`,
`LLM_REVIEW_MODE=mock` theo [backend README](../backend/README.md) và cấu hình
frontend đọc API thật theo [frontend README](../frontend/README.md). Thiết lập
`.env` hiện tại có thể phù hợp cho thu readings riêng, nhưng chưa bật luồng
event/prediction/dashboard thật. Không ghi token hoặc thay cấu hình local trong
lượt kiểm tra này.

Nếu dùng `.venv` cho huấn luyện/đánh giá, cần bổ sung dependency trong
[`ml/requirements.txt`](../ml/requirements.txt) vào môi trường đó. Lượt kiểm tra
không cài thêm thư viện.

## 4. Các kiểm tra đã pass

| Phần | Lệnh/kiểm tra | Kết quả |
|---|---|---|
| Backend, MQTT bridge, DB, Bot, ML adapter | `python -m unittest discover -s backend/tests -v` | **91 pass** |
| ML, LLM và 6 kịch bản tích hợp v1 | `python -m unittest discover -s tests -v` | **142 pass** bằng Python hệ thống |
| Frontend | `npm test` tại `frontend/` | **16 file, 126 test pass** |
| Frontend production | `npm run build` | Pass |
| Firmware serial→MQTT | `python -m unittest discover -s firmware/tests -v` | **2 pass** |
| Protocol SDS011/CRC | Biên dịch và chạy `sensor_protocol_test.cpp` bằng g++ | Pass |
| Bộ đệm telemetry | Biên dịch và chạy `telemetry_spool_test.cpp` bằng g++ | Pass |
| ESP32 | `pio run --project-dir firmware --environment sensor-node --environment esp32dev` | **Cả hai build pass**, không upload |
| Backend lint | `ruff check backend/app backend/tests` | Pass |
| Contract | `python contracts/check_fixtures.py` | Cả 3 fixture pass |
| Cú pháp Python | `python -m compileall -q backend/app backend/bot backend/scripts backend/reports ml llm firmware/scripts` | Pass |

Tổng: **361 test Python/JavaScript pass**, cộng 2 chương trình test C++ và
2 environment build firmware. Firmware `sensor-node`: RAM 47.192/327.680 byte
(14,4%), flash 890.001/1.310.720 byte (67,9%).

PlatformIO cần quyền ghi cache trong thư mục người dùng; đã chạy build với quyền
đó sau khi sandbox chặn. Đây là giới hạn quyền chạy công cụ, không phải lỗi compile.

## 5. Smoke test mạng thật, môi trường tách riêng

Đã khởi động Mosquitto trên loopback với cổng tạm và FastAPI/Uvicorn trên cổng
HTTP tạm; dùng SQLite mới trong `local/`. Không dùng DB thu thật, broker đang chạy
của người dùng, API key thật hoặc gửi tin Telegram tới người khác.

Đã kiểm tra:

1. Publish replay giả lập `frying` qua MQTT QoS 1: **200 reading duy nhất** được lưu.
2. Publish lại gói đầu: số reading có giờ vẫn là 200, không tạo bản sao.
3. Publish một gói chưa đồng bộ giờ: lưu riêng; không vào luồng ML/readings có giờ.
4. Pipeline `rule` mở rồi đóng **1 event**, lưu đủ **4 prediction** ở 30/60/120 giây
   từ `detected_at` và kết quả cuối.
5. LLM mock tạo **4 prediction review riêng**, giữ nguyên prediction rule.
6. `BackendApiClient` của Bot tạo và kết thúc nhãn qua HTTP thật.
7. Tính/lưu được **2 báo cáo tuần** (phòng và cả hộ) với recommender của LLM module.
8. API client thật của frontend, nạp qua Vite SSR, đọc được node, 60 reading gần
   nhất, event chi tiết với 8 prediction, nhãn và báo cáo tuần.
9. Kiểm tra 401 khi thiếu token, 403 khi truy cập hộ khác, CORS cho dashboard,
   status offline và response event đúng JSON Schema.

Smoke test dùng replay tăng tốc để kiểm tra dây nối các module; kết quả này không
thay thế kiểm tra độ chính xác theo thời gian thực hoặc nghiệm thu cảm biến.
Broker và HTTP server tạm đã được dừng sau khi kiểm tra.

Artifact local (không nằm trong Git):

- [Kết quả smoke và ca lỗi thời gian](../local/project-audit-20261212/smoke-results.json).
- [Script tái hiện](../local/project-audit-20261212/smoke_check.py).
- [Log kiểm tra](../local/project-audit-20261212/).

## 6. Phần chưa thể xác nhận

- Chưa flash/chạy trên ESP32 thật, chưa xác minh tín hiệu cảm biến, mất Wi-Fi,
  mất broker, reset/mất điện và phục hồi LittleFS trên phần cứng.
- Đã build hai environment chính; chưa build ba environment thử cảm biến riêng
  `scd40-test`, `scd40-mqtt`, `sgp40-test` trong lượt này.
- Telegram được kiểm thử bằng test giả lập và HTTP client thật tới backend;
  chưa chạy long polling với tài khoản thật hoặc gửi tin người dùng.
- OpenAI được kiểm thử bằng mock transport và luồng LLM mock tích hợp;
  chưa gọi provider bằng API key thật.
- Frontend đã test component, build và gọi API thật; chưa thao tác trực tiếp
  toàn bộ giao diện trong trình duyệt.

Vì vậy các test/build pass không đồng nghĩa mọi tình huống vận hành đã được
nghiệm thu. Các bước phần mềm đã khắc phục được ghi ở đầu tài liệu; bước tiếp
theo là diễn tập trên phần cứng và các dịch vụ thật của nhóm.

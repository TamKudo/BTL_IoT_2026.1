# Roadmap đọc hiểu và thuyết trình dự án

Cập nhật theo code và cấu hình trên máy ngày **16/12/2026**: synthetic v0.4,
RF `rf-realtime-v2`, LLM review ca mập mờ, Telegram xác nhận, replay hai event
và báo cáo tuần tự động. Mục tiêu là giải thích được một bản ghi đi qua hệ thống
thế nào, vì sao hệ thống đưa ra quyết định và kết quả thử nghiệm chứng minh được gì.

Lộ trình khoảng **7 giờ**, chia hai ngày: ngày 1 học buổi 1–3, ngày 2 học buổi
4–6. Nếu thuyết trình phần Thành, ưu tiên buổi 4. Khi chuẩn bị demo, dùng
[DEMO_ML_FLOW.md](DEMO_ML_FLOW.md); các biên bản cũ và báo cáo v0.3 là lịch sử,
không dùng thay cho trạng thái code/cấu hình hiện tại.

## 0. Nắm trạng thái hiện tại trước khi đọc

| Phần | Hiện tại cần nhớ |
|---|---|
| Phạm vi | Một ESP32, SDS011 + SGP40 + SCD40; backend/ML chạy trên laptop |
| Luồng thật | Cảm biến → ESP32 → Mosquitto → backend → SQLite/API → dashboard |
| ML vận hành | `.env`: `ML_PIPELINE_MODE=model`, `ML_MODEL_PATH=local/ml09/synthetic-h01-v0.4-rf-realtime-v2` |
| Điểm RF | Có `predict_proba`; `accepted` khi đủ dữ liệu và đạt chính sách điểm/khoảng cách |
| LLM | `.env`: `LLM_REVIEW_MODE=real`; backend chỉ review dự đoán `uncertain` |
| Telegram | Tạo/kết thúc nhãn hoạt động và trả lời câu hỏi LLM là hai luồng khác nhau |
| Replay đang demo | `pilot_demo`: thắp hương + một ca mập mờ, 290 telemetry, khoảng 4 phút 49 giây |
| Báo cáo tuần | `.env` đã bật `WEEKLY_REPORTS_ENABLED=true`, chu kỳ 60 giây; cần khởi động lại backend sau khi đổi cấu hình |
| Dashboard báo cáo | Mặc định tuần hiện tại, tự đọc mỗi 15 giây; tuần đang diễn ra là tạm tính |

Các đường dẫn `exports/` và `local/` là dữ liệu/artifact trên máy, thường không
nằm trong Git. Pull code chưa bảo đảm đã có đúng dataset/model. Mặc định trong
code có thể khác `.env`; kiểm tra cấu hình đang dùng trước khi nói về model.

## Bản đồ hệ thống cần tự vẽ được

```mermaid
flowchart TD
    S["SDS011: PM2.5/PM10<br/>SGP40: VOC raw<br/>SCD40: CO2/nhiệt độ/độ ẩm"] --> E[ESP32]
    E -->|MQTT telemetry và status| M[Mosquitto: xác thực và ACL]
    RP[Dữ liệu replay mô phỏng] -->|MQTT cùng schema| M
    M --> I[Backend kiểm tra schema, ID và chống trùng]
    I --> D[(SQLite: số đo và trạng thái)]
    I --> T[Detector mở/đóng event]
    T --> F[Snapshot 11 đặc trưng]
    F --> R[RF phân loại và tính điểm]
    R --> P[(SQLite: event và prediction)]
    R -->|uncertain| L[LLM review dữ liệu đã ẩn danh]
    L -->|Prediction LLM riêng| P
    L -->|Câu hỏi nếu cần| B[Telegram Bot]
    B -->|Nhãn hoạt động / câu trả lời| A[Backend API]
    A --> Q[(label_sessions / user_confirmation_json)]
    D --> W[Worker báo cáo tuần mỗi 60 giây]
    P --> W
    W --> WR[(weekly_reports và khuyến nghị R1)]
    D --> API[REST API]
    P --> API
    Q --> API
    WR --> API
    API --> V[Dashboard polling]
```

Sơ đồ rút gọn không biểu diễn hết bảng và adapter. Bot đọc câu hỏi qua API;
backend không gọi Telegram trực tiếp từ RF. LLM và phản hồi người dùng không
ghi đè số đo, nhãn hoạt động hoặc dự đoán RF gốc.

## Buổi 1 — Hiểu đề tài và phạm vi, 45 phút

**Đọc theo thứ tự:**

1. [README](../README.md) và [bối cảnh dự án](PROJECT_CONTEXT.md).
2. [Phân công nhóm](TEAM_WORKFLOW.md).
3. [Kịch bản demo hiện tại](DEMO_ML_FLOW.md).

**Phải trả lời được:**

- Biết PM2.5 tăng chưa đủ biết nguồn; cần kết hợp dấu hiệu bụi, VOC raw, CO₂,
  nhiệt độ và độ ẩm của cả đợt biến động.
- ESP32 thu/phát dữ liệu; Mosquitto chuyển bản tin; backend chạy detector và ML.
- Bảy lớp: `incense` (thắp hương), `frying` (chiên/xào), `boiling` (nấu/luộc),
  `mosquito_incense` (hương muỗi), `cleaning` (tẩy rửa), `occupied_room`
  (đông người/bí phòng), `outdoor_inflow` (không khí ngoài trời tràn vào).
- `background` là khoảng nền; `unknown` là nhãn chưa xác định;
  `mixed` biểu diễn nhiều nguồn/chồng lấn. Ba mã này không phải ba lớp RF bổ sung.
- Tâm phụ trách firmware; Thuỷ phụ trách backend/DB/Bot; Thành phụ trách ML;
  Phúc phụ trách frontend/LLM và diễn đạt báo cáo.

**Sản phẩm sau buổi:** giới thiệu bài toán trong 60 giây và tự vẽ sơ đồ.

Gợi ý mở đầu: “Nhóm thu bụi, VOC raw và CO₂ trong nhà, phát hiện các đợt biến
động rồi dự đoán nguồn có khả năng gây ra chúng. Với ca chưa đủ chắc chắn,
hệ thống hỏi thêm qua Telegram; người dùng theo dõi trên dashboard và xem
báo cáo tuần. Demo hiện dùng một nút ESP32 và model huấn luyện bằng dữ liệu mô phỏng.”

## Buổi 2 — Theo một bản ghi từ ESP32 đến database, 60 phút

**Đọc theo thứ tự:**

1. [Hướng dẫn nút cảm biến](../firmware/SENSOR_NODE.md).
2. [Fixture telemetry](../contracts/fixtures/telemetry.json): tự giải thích một JSON.
3. [Data/API Contract](Data_API_Contract.md): MQTT, timestamp và sensor flags.
4. [sensor_node.cpp](../firmware/src/sensor_node.cpp): tìm `setup`, `loop`, đọc sensor và publish.
5. [mqtt_client.py](../backend/app/workers/mqtt_client.py)
   → [ingest.py](../backend/app/services/ingest.py).

**Phải trả lời được:**

- SDS011 dùng UART; SGP40/SCD40 dùng I²C. Telemetry khoảng 1 Hz, SCD40 có mẫu
  mới khoảng 5 giây. Lặp mẫu SCD40 trong các gói liên tiếp không phải mẫu độc lập.
- `node_id`, `boot_id`, `seq` nhận diện mẫu; reboot đổi boot ID. QoS 1 có thể
  giao lại nên backend chống trùng bằng khóa mẫu và kiểm tra payload xung đột.
- `timestamp` là giờ đo, `received_at` là giờ nhận, `scd40_sample_at` là giờ mẫu
  SCD40. Chưa đồng bộ NTP thì không tự biến giờ nhận thành giờ đo.
- `null` khác 0. Khi cờ SCD40 khác `ok`, các giá trị SCD40 và
  `scd40_sample_at` phải null theo contract.
- LWT hỗ trợ nhận biết mất kết nối. LittleFS lưu tối đa 1.200 mẫu đang chờ;
  cần phân biệt broker PUBACK với việc backend đã ghi thành công SQLite.
- Quyền publish MQTT không đồng nghĩa quyền đọc. Phải khớp broker/credentials/ACL,
  topic `iot/v1/H01/N01/telemetry` và ID trong payload.

**Sản phẩm sau buổi:** kể được đường đi của một JSON, giải thích gói trùng,
sensor lỗi, mất mạng và vì sao frontend làm mới mỗi 5 giây dù telemetry gửi 1 Hz.

## Buổi 3 — Backend, API, nhãn và xác nhận, 75 phút

**Đọc theo thứ tự:**

1. [Kiến trúc](BACKEND_ARCHITECTURE.md) → [schema DB](DATABASE_SCHEMA.md).
2. [main.py](../backend/app/api/main.py): factory, lifespan, khởi động/dừng các worker.
3. [API readings](../backend/app/api/v1_nodes_readings.py),
   [events/reports](../backend/app/api/v1_events_reports.py),
   [labels](../backend/app/api/v1_labels.py).
4. [Bot main](../backend/bot/main.py) → [handlers](../backend/bot/handlers.py)
   → [labels service](../backend/app/services/labels.py).
5. [confirmations.py](../backend/bot/confirmations.py)
   → [events service](../backend/app/services/events.py).

| Loại dữ liệu | Ý nghĩa | Nơi lưu |
|---|---|---|
| Số đo | Giá trị cảm biến và chất lượng | `sensor_readings` |
| Nhãn hoạt động | Người dùng ghi nhận hoạt động có khoảng bắt đầu/kết thúc | `label_sessions` |
| Event/dự đoán | Detector phát hiện, RF/rule phân loại theo từng mốc | `detected_events`, `predictions` |
| Review/xác nhận | LLM hỗ trợ, người dùng trả lời một câu hỏi | Prediction `method=llm`, `user_confirmation_json` |

**Phải trả lời được:**

- SQLite/WAL phù hợp một laptop; helper DB khóa thao tác trên connection dùng chung.
  MQTT dùng truyền telemetry, REST dùng truy vấn và thao tác; Bearer token giới hạn hộ.
- `/new` tạo phiên nhãn; `/active` chọn kết thúc phiên; `/history` xem lại.
  `/questions` (có chữ **s**) xem câu hỏi xác nhận đang chờ.
- “Có 4 người” cung cấp `context_patch.occupancy=4`, chưa chứng minh duy nhất nguồn
  đông người. “Có mở cửa sổ” bổ sung ngữ cảnh, chưa xác nhận nguồn ngoài trời.
- Trả lời Có cho câu hỏi trực tiếp về chiên/xào có thể lưu nguồn người dùng xác nhận;
  vẫn không sửa điểm/quyết định RF và không tự tạo phiên ground truth.
- Cùng câu hỏi trong cùng event được Bot gộp. Web hiện phản hồi từ mốc đã trả lời,
  ẩn form trùng; nếu chưa trả lời thì chỉ mốc mới nhất có form.
- Ngữ cảnh có cấu trúc đã trả lời trước `as_of` có thể vào lượt review tiếp theo.
  Chưa có bước tự chạy lại toàn bộ event đã đóng để đổi RF thành accepted sau xác nhận.

**Sản phẩm sau buổi:** mở Swagger và chỉ ra endpoint/bảng cho readings, event,
nhãn và phản hồi; phân biệt rõ gán nhãn Telegram với trả lời câu hỏi LLM.

## Buổi 4 — Nắm chắc phần ML của Thành, 120 phút

**Đọc theo luồng:**

| Bước | File | Cần hiểu |
|---|---|---|
| Sinh dữ liệu v0.4 | [build_synthetic_v04_dataset.py](../backend/scripts/build_synthetic_v04_dataset.py) | Giả định tín hiệu, nhãn sinh từ mô phỏng, seed/hash |
| Làm sạch readings | [readings.py](../ml/readings.py) | Đồng hồ, null, chống trùng, guard cảm biến |
| Phát hiện event | [detector.py](../ml/detector.py) | Nền trung vị, ngưỡng và nhiều mẫu xác nhận |
| Trích đặc trưng | [features.py](../ml/features.py) | Snapshot tại `as_of`, chỉ dùng dữ liệu khả dụng |
| Luật tham chiếu | [baseline.py](../ml/baseline.py) | Baseline so sánh với RF |
| Chuẩn bị dataset | [dataset.py](../ml/dataset.py) | Ghép event–nhãn, khóa split và audit ca bỏ sót |
| Huấn luyện cuối | [train.py](../ml/train.py) | RF 200 cây, preprocessing fit trên train |
| Đánh giá sớm | [evaluate.py](../ml/evaluate.py) | 30/60/120 giây từ nhãn, tính cả ca chưa prediction |
| Model realtime | [runtime_model.py](../ml/runtime_model.py) | Bốn classifier theo đồng hồ phát hiện |
| Điểm và quyết định | [confidence.py](../ml/confidence.py), [pipeline.py](../ml/pipeline.py) | `predict_proba`, ngưỡng, nạp artifact đúng phiên bản |
| Tích hợp backend | [ml_orchestrator.py](../backend/app/workers/ml_orchestrator.py) | Buffer, mốc dự đoán, lưu và chỉ gọi LLM khi uncertain |

### 4.1. Detector khác classifier ở đâu?

Detector xác định có đợt biến động và khi nào đợt kết thúc. RF nhận đặc trưng của
đợt đó để phân loại nguồn. Không phải mỗi reading 1 Hz là một mẫu event độc lập.

| Tín hiệu trigger | Nền tối thiểu | Mở event | Đóng event |
|---|---|---|---|
| PM2.5 | 30 mẫu hợp lệ | 3 mẫu vượt nền hơn 15 µg/m³ | 10 mẫu thấp hơn nền + 5 µg/m³ |
| CO₂ | 6 mẫu SCD40 mới | 3 mẫu mới vượt nền hơn 150 ppm | 3 mẫu mới thấp hơn nền + 75 ppm |

Nền lấy trung vị lịch sử; VOC trigger hiện tắt. Mất luồng quá 30 giây làm detector
học lại nền. Các ngưỡng là thiết kế hiện tại, chưa phải ngưỡng tối ưu cho mọi căn phòng.

### 4.2. Đặc trưng, thời gian và chống rò rỉ

11 đặc trưng: `pm25_peak`, `pm25_delta`, `pm25_slope`, `pm10_peak`,
`pm25_pm10_ratio`, `duration_s`, `valid_sample_ratio`, `voc_raw_delta`,
`co2_delta`, `temperature_delta`, `humidity_delta`.

- Snapshot chỉ dùng reading đã đo **và đã nhận** tại `as_of`. VOC raw giảm là
  hướng đáp ứng VOC tăng; không diễn giải raw thành nồng độ VOC đã hiệu chuẩn.
- Chia train/test theo ngày Việt Nam và event; các cửa sổ của cùng event ở cùng
  split. Chọn feature và điền thiếu chỉ fit trên train, không tuning bằng test.
- ML08 đánh giá từ giờ nhãn hoạt động bắt đầu; backend/ML09 dự đoán ở
  `detected_at + 30/60/120 giây` và cuối. Mốc sau khi event đóng không được phát.
- `runtime_model.py` dựng bốn classifier riêng. Rebuild artifact không phải lần
  nào cũng đổi thuật toán; có thể do đổi feature, split, phiên bản hoặc dữ liệu.
  Loader kiểm tra hash/phiên bản/dependency để tránh dùng model không tương thích.

### 4.3. Độ tin cậy hiện tính như thế nào?

RF lấy trung bình phân bố xác suất lớp từ 200 cây: `p(c|x) = mean(p_tree(c|x))`.
Điểm hiển thị là điểm của lớp dẫn đầu, **chưa hiệu chỉnh thành xác suất đúng trên
dữ liệu thực tế**. Ví dụ 72% không phải bằng chứng nguồn thực tế đúng với xác suất 72%.

Chính sách trong `confidence.py` và `pipeline.py`:

1. Có dữ liệu PM dùng được và `valid_sample_ratio >= 0.8` để tính ứng viên.
2. Có ít nhất hai ứng viên; điểm dẫn đầu **≥ 0,70**.
3. Điểm dẫn đầu trừ điểm thứ hai **≥ 0,15**.
4. Đủ điều kiện thì `accepted`; còn lại `uncertain` và backend có thể gọi LLM.

`accepted` là đạt chính sách mô hình, chưa phải người dùng xác nhận hay ground
truth. RF uncertain vẫn có thể có nhãn ứng viên và điểm khác null. `unknown` với
`confidence=null` vẫn đúng khi thiếu dữ liệu/không tính được ứng viên; không phải
trạng thái bắt buộc của mọi dự đoán RF như roadmap cũ.

### 4.4. Số liệu v0.4 cần nhớ và cách nói trước thầy

Đọc [SYNTHETIC_V04_RESULTS.md](../ml/SYNTHETIC_V04_RESULTS.md), đối chiếu
[ML07 report](../local/ml07/synthetic-h01-v0.4-rf-final-v1/report.json),
[ML08 report](../local/ml08/synthetic-h01-v0.4-rf-early-v1/report.json) và
[artifact realtime](../local/ml09/synthetic-h01-v0.4-rf-realtime-v2/report.json).

| Mục | Kết quả hiện tại |
|---|---|
| Dữ liệu | 171.330 readings, 36 phiên thu, một hộ H01; hoàn toàn mô phỏng |
| Nhãn | 288 = 252 phiên nguồn (36/lớp) + 36 phiên nền |
| Chia ngày | Train 01–10/12; test 11–12/12/2026 |
| ML07 | 179 event train, 37 event test đủ điều kiện; macro-F1 rule **0,4524**, RF **0,8600** |
| ML08 | 42 phiên nguồn test, gồm cả ca chưa có prediction |
| ML08 RF | Macro-F1 **0,6400 / 0,7931 / 0,8351** ở 30/60/120 giây từ giờ nhãn |
| Detector test | Phát hiện 37/42, bỏ sót 5; không có báo giả trong khoảng nền test được gán nhãn |
| Runtime v2 | 178 event train ở mỗi mốc 30/60/120; 179 event cuối; cả bốn classifier đủ bảy lớp |

Macro-F1 là trung bình F1 bảy lớp; **không gọi F1 0,8600 là “accuracy 86%”**.
ML07 chỉ tính event đủ điều kiện, còn ML08 gồm 42 phiên nên mẫu số khác nhau.
`no_prediction` là trạng thái đánh giá offline, không phải lớp cảm biến mới.
Nhãn mô phỏng được biết từ quá trình sinh, không phải xác nhận thu thực tế.

Metric ML08 không phải metric của artifact realtime theo đồng hồ khác. Bộ v0.4
đổi phân bố mô phỏng, nên không dùng chênh lệch với v0.3 để khẳng định cải thiện
ngoài thực tế. Chỉ một hộ nên chưa đánh giá được tổng quát hóa sang hộ chưa thấy.
Các báo cáo [ML07 cũ](../ml/ML07_RESULTS.md), [ML08 cũ](../ml/ML08_RESULTS.md),
[ML09 cũ](../ml/ML09_RESULTS.md) giữ vai trò lịch sử, cần đọc kèm phiên bản dữ liệu/model.

**Sản phẩm sau buổi:** trình bày ML trong 3 phút, giải thích được 37 event khác
42 phiên, hai đồng hồ đánh giá/vận hành và cách RF quyết định cần LLM.

## Buổi 5 — LLM, dashboard và báo cáo tự động, 60 phút

**Đọc theo thứ tự:**

1. [LLM README](../llm/README.md) → [prompt](../llm/prompt.py)
   → [reviewer](../llm/reviewer.py) → [questions](../llm/questions.py).
2. [LLM service](../backend/app/services/llm_review.py)
   → [Bot confirmations](../backend/bot/confirmations.py).
3. [Frontend README](../frontend/README.md) → [App](../frontend/src/App.jsx)
   → [API client](../frontend/src/api/client.js) → [Events](../frontend/src/components/Events.jsx)
   và [gộp phản hồi](../frontend/src/lib/events.js).
4. [Worker báo cáo](../backend/app/workers/weekly_reports.py)
   → [weekly calculator](../backend/reports/weekly_calculator.py)
   → [R1 recommender](../llm/weekly_recommender.py)
   → [WeeklyReport](../frontend/src/components/WeeklyReport.jsx).

**Những điểm phải giải thích được:**

- Backend chỉ gọi LLM cho prediction uncertain, không phải mọi event có RF.
  Một event có thể cần review ở 30 giây, 60 giây và cuối: ba lượt review vẫn là
  một event. Câu hỏi trùng được Bot/web gộp, không đồng nghĩa chỉ một lượt gọi model.
- LLM nhận snapshot, top ứng viên và ngữ cảnh có cấu trúc đã có; payload bỏ ID
  hộ/phòng/nút/event. Kết quả được kiểm tra schema và chuẩn hóa câu hỏi một ý.
- LLM là prediction riêng `method=llm`, liên kết bằng `review_of_prediction_id`;
  lỗi/timeout giữ RF gốc. `real` gọi provider; `mock` dùng quy tắc giả lập.
- Trả lời câu hỏi giúp bổ sung ngữ cảnh và lưu xác nhận, không tự làm điểm RF
  tăng lên. Phản hồi sau mốc dự đoán không được đưa ngược vào snapshot quá khứ.
- Dashboard hiện các trang Tổng quan, Thiết bị, Lịch sử, Sự kiện, Báo cáo tuần,
  Nhãn hoạt động và Cài đặt. Cần phân biệt dữ liệu fixture và API thật.
- Worker báo cáo chạy cùng backend, tính lúc khởi động rồi mỗi 60 giây khi bật
  `WEEKLY_REPORTS_ENABLED=true`; chu kỳ cấu hình bằng `WEEKLY_REPORTS_INTERVAL_S`.
  Tính tuần hiện tại và tuần trước theo múi giờ từng hộ, upsert từng phòng/cả nhà.
- Web mở tuần hiện tại và tự đọc mỗi 15 giây. Tuần đang diễn ra là tạm tính;
  sau demo có thể chờ khoảng 60–75 giây để thấy lượt tổng hợp mới.
- Độ phủ = số giây PM2.5 hợp lệ / số giây dự kiến thu theo lịch. Chưa khai báo
  lịch thì `coverage_ratio=null`; không coi vài phút replay là dữ liệu đủ tuần.
- Báo cáo dùng nhãn ML/rule mới nhất, bỏ qua prediction LLM. Nhãn ứng viên của
  ca uncertain vẫn có thể vào thống kê; không nói mọi nguồn trong báo cáo đã được xác nhận.
- R1 hiện diễn đạt từ thống kê bằng mẫu câu, **không gọi OpenAI**. Tích phân PM2.5
  có đơn vị µg·phút/m³, không phải nồng độ trung bình hoặc liều cá nhân.

**Tổng và tỷ trọng trên giao diện:** API báo cáo v1 có số liệu theo `by_source`.
Frontend cộng số event, thời lượng và PM2.5 tích lũy trong cùng báo cáo để hiện
các ô tổng/tỷ trọng; nếu API có `total_*` thì ưu tiên các trường đó. Phần chồng
lấn đã được backend phân bổ vào `mixed`, nên phép cộng không đếm đôi thời lượng
và PM2.5 đó. Việc tính tổng không thay đổi độ phủ; chưa có lịch thu vẫn hiện
Chưa có lịch thu. Không cộng các báo cáo phòng để tự dựng báo cáo cả nhà.

**Sản phẩm sau buổi:** mở một event, chỉ ra RF/LLM/phản hồi/nhãn riêng biệt;
mở báo cáo và giải thích vì sao nó xuất hiện tự động, độ phủ và khuyến nghị.

## Buổi 6 — Diễn tập demo và phản biện, 60 phút

### 6.1. Trình tự demo đang dùng

1. **Firmware thật:** chạy Mosquitto, backend, frontend, Bot; cắm ESP32. Chỉ ra
   N01 online, timestamp/seq tăng, số đo về API/dashboard.
2. **Gán nhãn Telegram:** `/new` tạo hoạt động, `/active` kết thúc; xem lại
   `/history` và trang Nhãn hoạt động. Chỉ ghi nhãn đúng hoạt động thực sự diễn ra.
3. **Tách lượt mô phỏng:** rút ESP32, dừng rồi khởi động lại backend để detector
   học nền sạch. Giữ H01/N01/R01 đúng ACL/mapping Bot trên máy.
4. **Replay RF/LLM:** chạy lệnh dưới đây ở gốc repo. Dữ liệu mô phỏng đi qua
   MQTT/ingest/detector/features/RF thật; không chèn sẵn kết quả prediction.
5. **Xác nhận:** xem câu hỏi LLM của event mập mờ, trả lời trên Telegram,
   kiểm tra phản hồi và cách gộp câu hỏi trùng trên web.
6. **Báo cáo:** chờ lượt cập nhật nền, mở tuần hiện tại, chọn R01/Cả nhà;
   giới thiệu bảng nguồn, khuyến nghị, độ phủ và tính tạm thời của tuần đang thu.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m backend.scripts.replay_demo --scenario pilot_demo --speed 1 --send-lwt
```

| Event | RF 30 giây / 60 giây / cuối tính từ lúc phát | Kết quả với artifact v0.4 đã kiểm tra |
|---|---|---|
| Thắp hương | 1:17 / 1:47 / 2:09 | `incense`, accepted; điểm khoảng 0,713 / 0,724 / 0,726; không gọi LLM |
| Mập mờ | 3:42 / 4:12 / 4:33 | RF uncertain → LLM review; câu hỏi/kết luận thật có thể khác mock |

Toàn lượt khoảng 4:49, 290 telemetry/292 gói MQTT nếu có status đầu và LWT cuối.
PM/VOC biến động mỗi giây, SCD40 có mẫu mới mỗi 5 giây; không phải toàn bộ sensor
phải đổi giá trị ở mọi gói. Event ngắn nên có 30/60/cuối, **không có mốc 120 giây**.
Muốn minh họa đủ mốc 120 phải dùng event dài hơn và kiểm tra riêng kết quả.

Kịch bản này được chọn/điều chỉnh để minh họa hai nhánh với model hiện tại,
**không phải test độc lập để công bố accuracy**. Huấn luyện bảy lớp không có
nghĩa buổi demo hai event đã chứng minh cả bảy nguồn trên cảm biến thật.
Không dùng `--speed 5` để chứng minh nhận diện sớm, vì dữ liệu có thể đến quá
muộn so với cutoff. Kết thúc LWT đưa N01 offline là chủ đích, event vẫn được lưu.

### 6.2. Dàn ý thuyết trình 10 phút

| Thời gian | Nội dung |
|---|---|
| 0–1 phút | Bài toán, phạm vi một nút, vai trò ba cảm biến |
| 1–2 phút | Sơ đồ hệ thống, MQTT/DB/API, phân biệt dữ liệu và nhãn |
| 2–3 phút | Demo số đo thật và gán nhãn Telegram |
| 3–4 phút | Rút ESP32, restart backend, bắt đầu replay và giới thiệu detector |
| 4–6 phút | Giải thích 11 đặc trưng, RF/điểm/margin; quan sát event thắp hương |
| 6–7 phút | ML07/ML08 v0.4, mẫu số và giới hạn synthetic |
| 7–8 phút | Quan sát ca mập mờ, LLM và phản hồi Telegram |
| 8–9 phút | Báo cáo tự động; có thể dùng bản/event đã hoàn tất nếu chưa tới lượt cập nhật |
| 9–10 phút | Giới hạn, phần đã kiểm chứng và hướng thu dữ liệu thật |

### 6.3. Các câu thầy có thể hỏi

| Câu hỏi | Trọng tâm trả lời |
|---|---|
| Khác máy đo chất lượng không khí ở đâu? | Phát hiện đợt biến động, dự đoán nguồn, liên kết nhãn/xác nhận và thống kê |
| Vì sao dùng RF thay deep learning? | Đặc trưng dạng bảng, ít event có nhãn, dễ so với luật và vận hành trên laptop |
| RF 72% là gì? | Điểm `predict_proba` trung bình các cây, chưa hiệu chỉnh thành xác suất đúng thực tế |
| Vì sao RF dự đoán rồi vẫn gọi LLM? | Có ứng viên chưa đồng nghĩa đạt ngưỡng; xem cả điểm top 1, margin và chất lượng mẫu |
| Xác nhận Có thì sao vẫn uncertain? | Phản hồi lưu riêng; chưa có bước hậu xử lý tự đổi RF hoặc chạy lại event đã đóng |
| Vì sao Bot hết câu hỏi mà web vẫn có lịch sử câu hỏi? | Câu hỏi đã trả lời không còn pending; lịch sử LLM vẫn giữ, câu trùng tham chiếu phản hồi đã có |
| Vì sao không chia ngẫu nhiên từng dòng 1 Hz? | Mẫu liền nhau/cửa sổ cùng event tương quan, dễ rò rỉ train–test |
| F1 0,8600 chứng minh gì? | Kết quả cuối trên 37 event synthetic test đủ điều kiện; không phải accuracy thực tế hay điểm tại 30 giây |
| ML08 và model backend có cùng đồng hồ không? | ML08 từ giờ nhãn, realtime từ detected_at; không tráo metric hai phép đánh giá |
| LLM có cải thiện độ chính xác không? | Chưa có thí nghiệm đối chứng để kết luận; đã tích hợp review và hỏi ngữ cảnh |
| Báo cáo có phải chạy tay không? | Khi bật worker, backend tự tạo lúc khởi động và mỗi 60 giây; CLI còn để tính thủ công/tuần cũ |
| Có thu đủ cả tuần không? | Demo chỉ có khoảng đã thu; chưa khai báo lịch thì không biết độ phủ, tuần hiện tại là tạm tính |
| Khuyến nghị tuần có phải GPT tạo không? | Bản R1 hiện tại dùng mẫu câu từ thống kê, không gọi OpenAI |
| Có tách nhiều nguồn đồng thời không? | Có mã mixed và xử lý chồng lấn thống kê; RF chính hiện là bảy lớp nguồn đơn |
| Hạn chế lớn nhất? | Dữ liệu mô phỏng một hộ, detector còn bỏ sót, chưa có đánh giá tổng quát hóa trên hộ thật |

**Tiêu chí hoàn thành:** nói được 10 phút không đọc tài liệu; lần theo một event
từ MQTT tới dashboard; phân biệt kiểm chứng tích hợp với đánh giá độ chính xác;
không đồng nhất RF accepted, LLM accepted, phản hồi người dùng và ground truth.

## Khi chỉ còn 2 giờ

1. 20 phút: sơ đồ hệ thống, bảy nguồn và vai trò cảm biến.
2. 45 phút: detector → features → confidence → pipeline; đọc bảng kết quả v0.4.
3. 20 phút: gán nhãn khác phản hồi, câu hỏi trùng và worker báo cáo tự động.
4. 20 phút: diễn tập replay hai event; chuẩn bị một event đã hoàn tất để đối chiếu.
5. 15 phút: nói theo dàn ý và trả lời câu hỏi phản biện.

## Tự kiểm tra bằng code và bằng chứng

Các kiểm tra dưới đây là lệnh xác minh, không phải bước bắt buộc chạy trước mỗi
lượt demo. Test reviewer mock không thay thế thử OpenAI/Telegram thật trên máy.

```powershell
$env:ML_DEMO_TEST_MODEL = 'local/ml09/synthetic-h01-v0.4-rf-realtime-v2'
.\.venv\Scripts\python.exe -X utf8 -m unittest backend.tests.test_replay_demo backend.tests.test_weekly_report_worker -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s backend/tests -v
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
.\.venv\Scripts\ruff.exe check backend/app backend/tests
.\.venv\Scripts\python.exe -X utf8 contracts/check_fixtures.py
```

Frontend: Node phù hợp theo [README frontend](../frontend/README.md), chạy
`npm.cmd test` và `npm.cmd run build` tại `frontend/`. Không cần train lại trong
buổi thuyết trình nếu artifact tương thích đã có. Giữ API key, mật khẩu và chat ID
trong cấu hình riêng; khi chụp minh chứng hoặc chiếu màn hình không để lộ chúng.

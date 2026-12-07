# Machine Learning

Thành phụ trách phát hiện sự kiện, trích đặc trưng, phân loại và đánh giá. Bắt đầu bằng đọc mẫu từ `contracts/fixtures/telemetry.json`, chỉ dùng bản ghi có timestamp hợp lệ theo contract. Dùng `event_flow.json` làm mẫu đầu ra trước khi nối Backend.

Giữ pipeline tính đặc trưng dùng chung cho huấn luyện và suy luận. Tách dữ liệu theo sự kiện/hộ và đánh giá sớm từ thời điểm bắt đầu theo nhãn. Mốc vận hành realtime tính từ `detected_at`. Xem [contract](../docs/Data_API_Contract.md).

Nhóm đã chọn cấu hình phần cứng **Nova SDS011 + SGP40 + SCD40**. Schema v1, fixture chung, bộ đọc ML-01 và bộ replay giả lập đều đã đồng bộ sang cờ cảm biến `sensor_flags.sds011`, `sensor_flags.sgp40`, `sensor_flags.scd40`, chỉ giữ `pm25`, `pm10`, `voc_raw` và 11 đặc trưng `features_v1` (không còn `pm1`, `particles_gt_*`, `nox_raw`, `nox_raw_delta`). Xem [contract v1](../contracts/README.md).

## ML-01 · Đọc và làm sạch readings

Chạy từ thư mục gốc bằng Python 3.11 trở lên, chỉ dùng thư viện chuẩn:

```powershell
python -m ml.readings
```

Kết quả trên fixture chung: **5 gói telemetry = 3 bản ghi hợp lệ cho replay + 1 gói trùng + 1 gói chưa có giờ**. Hai bản tin `status_online`/`status_lwt` được bỏ qua riêng, không tính là readings. Node `N01` có 3 bản ghi đầu ra; không có xung đột payload trong fixture.

Xuất dữ liệu đã làm sạch để dùng cho bước ML tiếp theo:

```powershell
python -m ml.readings --input contracts/fixtures/telemetry.json --output local/ml01_readings.json
```

File đầu ra chứa `summary` (bộ đếm), `by_node` (danh sách readings theo `node_id`) và `conflicts` (cùng khóa nhưng khác payload, giữ cả bản đầu và bản bị bỏ để đối chiếu). `local/` đã được Git bỏ qua. Không thay đổi fixture gốc.

Quy tắc xử lý trong [readings.py](readings.py):

- Đọc object ánh xạ tên kịch bản sang payload; phân biệt status bằng trường `online` và không có `seq`.
- Chống trùng theo đúng `(node_id, boot_id, seq)`, giữ bản đầu theo thứ tự đầu vào **trước khi sắp thời gian**. Node ID là duy nhất toàn hệ thống theo contract; reboot đổi `boot_id` nên có thể dùng lại `seq`.
- Các gói giao lại đều tính vào `duplicates`; gói cùng khóa khác payload còn được ghi vào `conflicts`. Số chưa có giờ chỉ đếm ở lần đầu của mỗi khóa. Vì vậy `total_readings = valid_readings + duplicates + without_timestamp`.
- Loại gói có `timestamp=null` hoặc thiếu timestamp khỏi đầu vào ML. Không suy ra giờ từ `received_at`, uptime hay gói sau. Timestamp sai định dạng/ngày giờ, khóa mẫu sai hoặc có timestamp nhưng `time_synced` khác `true` sẽ báo lỗi và dừng.
- Trong mỗi node, replay tăng dần theo `(timestamp, boot_id, seq)`. So sánh timestamp sau khi parse UTC để xử lý đúng cả dạng giây và mili giây. Giữ nguyên timestamp gốc trong đầu ra.
- Giữ `null` và số 0 thật; trường đo vắng mặt được điền `null`. Không nội suy, điền 0 hay loại cả dòng vì sensor lỗi. `sensor_unavailable` vẫn là một bản ghi có giờ hợp lệ, với các số đo `null`. Giữ `sensor_flags` và `scd40_sample_at` để bước sau xử lý chất lượng/tuổi mẫu.

`valid_readings` là số dòng duy nhất có giờ dùng cho replay, không có nghĩa mọi sensor đều có số đo hợp lệ. `clean_readings()` nhận iterable telemetry v1 để tái sử dụng khi tích hợp; kiểm tra khóa mẫu và thời gian, không thay thế bước xác thực toàn bộ schema ở Backend. ML-01 chỉ xử lý replay offline; chính sách bỏ mẫu realtime đến muộn sẽ nằm ở detector khi tích hợp.

```python
from ml.readings import load_fixture

result = load_fixture()
for node_id, readings in result.by_node.items():
    for reading in readings:
        pass  # Chuyển từng reading theo thời gian vào pipeline ML của node.
```

Kiểm thử ML-01 cùng các kiểm thử backend hiện có:

```powershell
python -m unittest discover -s tests -v
```

Fixture là dữ liệu tổng hợp để kiểm thử pipeline, không dùng làm kết quả huấn luyện/đánh giá thực nghiệm.

## ML-02 · Replay và ML-03 · Phát hiện sự kiện PM2.5

Chạy từ thư mục gốc bằng Python 3.11 trở lên:

```powershell
python -m ml.replay
python -m ml.replay --detect
```

Lệnh đầu in 72 readings JSON Lines từ hai chuỗi ML-02. Lệnh có `--detect` in hai dòng của **cùng một sự kiện** trên `demo-spike`, lần lượt là `ongoing` và `closed`. `demo-stable` có 0 sự kiện. Cả hai dòng giữ `start_at=2026-11-26T01:00:48.000Z` và `detected_at=2026-11-26T01:00:50.000Z`. Khi mở, `end_at=null`. Khi đóng, `end_at=2026-11-26T01:01:09.000Z`.

[Detector](detector.py) khởi tạo nền từ mẫu PM2.5 hợp lệ đầu tiên, giữ riêng trạng thái từng `node_id` và cập nhật nền bằng EMA (`α=0.02`) khi chưa có sự kiện hay chuỗi vượt ngưỡng. Ba mẫu PM2.5 hợp lệ liên tiếp thỏa `PM2.5 > nền + 15 µg/m³` mở sự kiện. `start_at` là mẫu đầu tiên của chuỗi, `detected_at` là mẫu thứ ba. Nền đứng yên khi đang theo dõi sự kiện. Mười mẫu hợp lệ liên tiếp thỏa `PM2.5 < nền + 5 µg/m³` đóng sự kiện tại mẫu thứ mười.

Chỉ mẫu có cờ `sds011=ok` và PM2.5 hữu hạn, không âm được tính. Mẫu thiếu PM2.5 hoặc có lỗi cảm biến bỏ qua bước đếm và cập nhật nền. Mọi bản ghi có giờ hợp lệ vẫn cập nhật mốc thời gian của node để mẫu đến muộn hoặc cùng giờ không ảnh hưởng detector. Khi mẫu PM2.5 hợp lệ kế tiếp cách mẫu hợp lệ trước đó hơn 30 giây, detector đóng sự kiện đang mở tại giờ của mẫu hợp lệ trước đó và lấy mẫu mới làm nền. Replay kết thúc khi đã phát hết dữ liệu. Sự kiện đang mở lúc đó giữ `end_at=null`.

### Giao diện bàn giao Backend

Giữ một instance `PM25Detector` cho luồng xử lý và gọi tuần tự `detector.process(reading)` với dict v1 đã xác thực và chống trùng. Với `ReadingOut` từ callback MQTT, dùng `reading.model_dump(mode='json')`. Với fixture, có thể đưa trực tiếp từng bản ghi đã sắp thứ tự từ `load_fixture().by_node`.

- `None` nghĩa là chưa có chuyển trạng thái.
- `event.status == 'ongoing'` nghĩa là mở sự kiện. `event.create_payload()` tạo body cho `POST /internal/v1/events`.
- `event.status == 'closed'` nghĩa là đóng sự kiện. `event.patch_payload()` tạo body cho `PATCH /internal/v1/events/{event_id}` với `features=null`. Khi tích hợp, caller giữ `event_id` Backend trả về theo `(node_id, start_at)` để gửi PATCH cho đúng sự kiện.

Detector giữ trạng thái trong bộ nhớ. ML-03 được kiểm tra với dữ liệu giả lập. Các ngưỡng kế thừa prototype và cần dữ liệu pilot để đánh giá. Kiểm thử ML-03 bao gồm mẫu thiếu, mẫu đến muộn, chuỗi ổn định, chuỗi tăng và payload event v1:

```powershell
python -m unittest discover -s tests -p test_ml_detector.py -v
```

## ML-04 · Snapshot `features_v1`

```powershell
python -m ml.replay --features
```

Lệnh in hai snapshot JSON Lines của `demo-spike`, tại `detected_at=2026-11-26T01:00:50.000Z` và `end_at=2026-11-26T01:01:09.000Z`. Snapshot đầu có đỉnh PM2.5 là 80, chênh nền 75, độ dốc 0, thời lượng 2 giây và tỷ lệ mẫu hợp lệ 1,0. Replay ML-02 chỉ có số đo PM2.5 nên đặc trưng cần cảm biến khác trả `null`.

Dùng cùng [`extract_features`](features.py) khi dựng mẫu huấn luyện và khi suy luận:

```python
from ml.features import extract_features

snapshot = extract_features(event, accepted_readings, as_of=observed_until)
event_patch = {**event.patch_payload(), 'features': snapshot}
```

- `event` là kết quả detector ML-03. `accepted_readings` chứa readings v1 đã chống trùng, gồm lịch sử trước sự kiện và những mẫu đã được chấp nhận tại mốc quan sát. Giữ lại tới 30 giây trước `start_at` để tính nền của VOC và SCD40. Hàm chọn đúng hộ, phòng và node của sự kiện.
- Cửa sổ sự kiện tính cả `start_at` và `as_of`. Mẫu phải có `timestamp <= as_of` và `received_at <= as_of` nếu bản ghi có giờ nhận. Khi replay giả lập không có giờ nhận, dùng `timestamp` làm đồng hồ phát lại. Để dựng lại dự đoán realtime từ dữ liệu lịch sử, truyền cùng luồng đã lọc theo quy tắc nhận mẫu của Backend, vì lịch sử lưu cả một số mẫu realtime đã bỏ qua.
- Nền PM2.5 lấy từ EMA đã chốt ở ML-03. Nền của từng kênh VOC, CO₂, nhiệt độ và độ ẩm lấy mẫu hợp lệ mới nhất được đo trong 30 giây trước `start_at` và đã nhận trước `start_at`. Mỗi `delta` lấy giá trị hợp lệ cuối trong sự kiện trừ nền của kênh đó. Với SCD40, dùng `scd40_sample_at` để phân biệt mẫu cũ được phát lặp với số đo mới. Thiếu mẫu hoặc nền thì giá trị liên quan là `null`.
- Tính độ dốc hồi quy PM2.5 theo thời gian thực tính bằng giây. Tỷ lệ PM2.5/PM10 dùng hai đỉnh, với `null` khi thiếu đỉnh hoặc đỉnh PM10 bằng 0.
- Slot 1 giây được neo tại `start_at`. Lấy phần nguyên của số giây từ `start_at` đến từng mẫu. Đếm mỗi slot có PM2.5 hợp lệ một lần, chia cho số slot từ 0 đến slot chứa `as_of`. Ví dụ cửa sổ dài 2 giây có 3 slot. Nếu có reading trong cửa sổ mà tất cả đều thiếu PM2.5 hợp lệ thì tỷ lệ là 0. Nếu không có reading nào, tỷ lệ là `null`.

`as_of` phải nằm trong cửa sổ sự kiện. Khi đóng sự kiện, dùng `as_of=end_at`. Khi gọi ở các mốc dự đoán 30/60/120 giây, caller chọn mốc từ `detected_at` theo contract. Snapshot trả đúng hai khóa `as_of` và `values` để dùng với schema v1.

## ML-05 · Baseline theo luật

```powershell
python -m ml.replay --baseline
```

Replay in các body JSON Lines theo tên trong [fixture luồng event](../contracts/fixtures/event_flow.json). Mỗi nhóm bắt đầu bằng `event_create_request` của một sự kiện, tiếp theo là các `prediction_create_request` ở mốc đủ thời gian, `event_patch_request` để đóng và `final_prediction_request`. `demo-stable` có 0 sự kiện. `demo-spike` chỉ có số đo bụi và trả `unknown` ở kết quả cuối. `demo-multisensor` có dữ liệu giả lập ủng hộ `frying` ở các mốc 30/60/120 giây và kết quả cuối.

[`build_rule_prediction`](baseline.py) nhận event và snapshot từ ML-04. Mọi dự đoán có `method='rule'`, `model_version='rule-v1'`, `decision_status='uncertain'` và `confidence=null`. Một mốc sớm phải đúng `detected_at + window_s` và nằm trước lúc đóng. Kết quả cuối dùng `window_s=null` và `as_of=end_at`.

Baseline cần có đỉnh PM2.5 và tỷ lệ mẫu PM2.5 hợp lệ từ 0,8. Độ tăng đỉnh lấy `pm25_peak` trừ nền PM2.5 của detector. Các ngưỡng dưới đây dùng để chạy demo và cần đối chiếu với dữ liệu thật:

- `frying` khi đỉnh PM2.5 tăng từ 30 µg/m³, VOC raw tăng từ 200 ticks và nhiệt độ tăng từ 1 °C.
- `boiling` khi đỉnh PM2.5 tăng dưới 30 µg/m³, độ ẩm tăng từ 3 điểm %RH và nhiệt độ tăng từ 0,5 °C.
- `cleaning` khi đỉnh PM2.5 tăng dưới 30 µg/m³ và VOC raw tăng từ 500 ticks.
- `occupied_room` khi đỉnh PM2.5 tăng dưới 30 µg/m³, CO₂ tăng từ 150 ppm và VOC raw dao động trong ±100 ticks so với nền.

Thiếu tín hiệu bắt buộc, thiếu độ phủ, hoặc có nhiều luật cùng khớp thì trả `unknown`. Các ca thắp hương, hương muỗi và bụi từ ngoài trời cần thêm bằng chứng để phân biệt với các ứng viên khác. Các nhãn gợi ý từ `rule-v1` dùng để thử luồng dự đoán và review.

Khi nối Backend, lấy `event_id` từ response của `POST /internal/v1/events` và truyền qua path của PATCH event và POST prediction. Caller cấp `Idempotency-Key` riêng cho từng thao tác POST và dùng lại khóa khi retry. Lệnh replay xuất body offline cho các sự kiện đã đóng.

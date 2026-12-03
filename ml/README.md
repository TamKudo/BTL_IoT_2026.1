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

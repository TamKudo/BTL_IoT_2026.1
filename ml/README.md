# Machine Learning

Bộ mô phỏng v0.4 đã tạo và train riêng: xem [dữ liệu và kết quả v0.4](SYNTHETIC_V04_RESULTS.md).

## RF realtime v2: điểm dự đoán và chọn ca cần review

`rf-realtime-v2` trả `confidence` bằng `predict_proba` của lớp dẫn đầu khi có
ít nhất hai lớp trong classifier và đủ dữ liệu PM. Đây là điểm RF chưa hiệu
chỉnh, không phải tỷ lệ đúng ngoài thực tế. Chính sách cố định trong
`ml/confidence.py`: điểm ≥ 0,70 và chênh hai lớp đầu ≥ 0,15 thì `accepted`;
còn lại giữ `uncertain` để backend gọi LLM. Dữ liệu không đủ vẫn trả `unknown`
và `confidence=null`. Không chọn ngưỡng theo kết quả test hoặc ép ca demo đúng.
Artifact ghi chính sách và nguồn code; ML07/ML08 đã khóa không bị thay đổi.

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

Lệnh đầu in 312 readings JSON Lines từ hai chuỗi ML-02. Lệnh có `--detect` in hai dòng của **cùng một sự kiện** trên `demo-spike`, lần lượt là `ongoing` và `closed`. `demo-stable` có 0 sự kiện. Cả hai dòng giữ `start_at=2026-11-26T01:04:00.000Z` và `detected_at=2026-11-26T01:04:02.000Z`. Khi mở, `end_at=null`. Khi đóng, `end_at=2026-11-26T01:04:21.000Z`.

[Detector](detector.py) giữ nền trung vị riêng từng node và kênh. PM2.5 giữ tối đa 300 mẫu, cần ít nhất 30 mẫu nền; 3 mẫu vượt nền hơn 15 µg/m³ mở sự kiện, 10 mẫu thấp hơn nền + 5 đóng sự kiện. CO₂ giữ 60 mẫu SCD40 mới, cần ít nhất 6 mẫu nền; 3 mẫu mới vượt nền hơn 150 ppm mở, 3 mẫu mới thấp hơn nền + 75 đóng. Nếu nhiều kênh cùng mở, ưu tiên PM2.5. VOC trigger đã có nhưng `VOC_TRIGGER_ENABLED=False`. Tạo event vẫn cần nền PM2.5, kể cả khi CO₂ kích hoạt.

History là cửa sổ theo số mẫu (khoảng 5 phút ở nhịp chuẩn), thời gian thực có thể dài hơn nếu thiếu mẫu. Nền chỉ cập nhật khi chưa có event và kênh chưa vượt ngưỡng. `start_at` là mẫu đầu chuỗi vượt ngưỡng, `detected_at` là mẫu xác nhận.

Chỉ số đo có cờ sensor `ok`, hữu hạn và đúng phạm vi được dùng. Timestamp đến muộn hoặc bằng mốc đã thấy bị bỏ qua. Gap giữa readings hơn 30 giây đóng event tại reading trước và khởi tạo state mới. Nếu kênh kích hoạt mất mẫu hơn 60 giây, một reading mới sẽ đóng event tại mẫu hợp lệ cuối của kênh. Giới hạn event là 30 phút từ `start_at`, kiểm tra khi có reading mới; timeout xóa history để học nền lại. Replay kết thúc khi đang mở thì `end_at=null`.

`Scd40Guard` tạm bỏ SCD40 và SGP40 khi cờ SCD40 khác `ok`, thêm 60 giây sau reading lỗi cuối. VOC raw từ 65000 trở lên bị loại khỏi tính toán. Dữ liệu thô vẫn giữ nguyên. Sau khi xác minh firmware, rà soát việc bỏ guard và bật trigger VOC bằng đợt thử báo giả riêng.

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

Lệnh in hai snapshot JSON Lines của `demo-spike`, tại `detected_at=2026-11-26T01:04:02.000Z` và `end_at=2026-11-26T01:04:21.000Z`. Snapshot đầu có đỉnh PM2.5 là 80, chênh nền 75, độ dốc 0, thời lượng 2 giây và tỷ lệ mẫu hợp lệ 1,0. Replay ML-02 chỉ có số đo PM2.5 nên đặc trưng cần cảm biến khác trả `null`.

Dùng cùng [`extract_features`](features.py) khi dựng mẫu huấn luyện và khi suy luận:

```python
from ml.features import extract_features

snapshot = extract_features(event, accepted_readings, as_of=observed_until)
event_patch = {**event.patch_payload(), 'features': snapshot}
```

- `event` là kết quả detector ML-03. `accepted_readings` chứa readings v1 đã chống trùng. Giữ 300 giây trước `start_at` để tính nền VOC/SCD40, kèm 60 giây ngữ cảnh phục hồi guard. Backend giữ 420 giây khi chờ để có thêm khoảng xác nhận trigger, sau khi mở giữ từ 360 giây trước `start_at`. Hàm chọn đúng hộ, phòng và node của sự kiện.
- Cửa sổ sự kiện tính cả `start_at` và `as_of`. Mẫu phải có `timestamp <= as_of` và `received_at <= as_of` nếu bản ghi có giờ nhận. Khi replay giả lập không có giờ nhận, dùng `timestamp` làm đồng hồ phát lại. Để dựng lại dự đoán realtime từ dữ liệu lịch sử, truyền cùng luồng đã lọc theo quy tắc nhận mẫu của Backend, vì lịch sử lưu cả một số mẫu realtime đã bỏ qua.
- Nền PM2.5 lấy từ trung vị đã chốt ở ML-03; `pm25_delta` dùng PM2.5 hợp lệ cuối trừ nền đó. Nền VOC/SCD40 là trung vị trong 300 giây trước `start_at`, chỉ dùng mẫu đã nhận trước `start_at`. `voc_raw_delta` lấy raw nhỏ nhất trong sự kiện trừ nền. CO₂, nhiệt độ và độ ẩm lấy giá trị lớn nhất trong sự kiện trừ nền tương ứng. SCD40 dùng mỗi `scd40_sample_at` một lần. Thiếu nền hoặc mẫu thì trả `null`.
- Tính độ dốc hồi quy PM2.5 theo thời gian thực tính bằng giây. Tỷ lệ PM2.5/PM10 dùng hai đỉnh, với `null` khi thiếu đỉnh hoặc đỉnh PM10 bằng 0.
- Slot 1 giây neo tại `start_at`, chỉ số là `floor((offset + 0,5 giây) / 1 giây)` để chịu lệch mili giây. Số slot kỳ vọng dùng cùng phép làm tròn với `as_of` rồi cộng 1. Mỗi slot có PM2.5 hợp lệ chỉ đếm một lần. Cửa sổ 2 giây có 3 slot. Có reading nhưng toàn bộ PM2.5 lỗi thì tỷ lệ bằng 0, không có reading thì bằng `null`.

`as_of` phải nằm trong cửa sổ sự kiện. Khi đóng sự kiện, dùng `as_of=end_at`. Khi gọi ở các mốc dự đoán 30/60/120 giây, caller chọn mốc từ `detected_at` theo contract. Snapshot trả đúng hai khóa `as_of` và `values` để dùng với schema v1.

## ML-05 · Baseline theo luật

```powershell
python -m ml.replay --baseline
```

Replay in các body JSON Lines theo tên trong [fixture luồng event](../contracts/fixtures/event_flow.json). Mỗi nhóm bắt đầu bằng `event_create_request` của một sự kiện, tiếp theo là các `prediction_create_request` ở mốc đủ thời gian, `event_patch_request` để đóng và `final_prediction_request`. `demo-stable` có 0 sự kiện. `demo-spike` chỉ có số đo bụi và trả `unknown` ở kết quả cuối. `demo-multisensor` có dữ liệu giả lập ủng hộ `frying` ở các mốc 30/60/120 giây và kết quả cuối.

[`build_rule_prediction`](baseline.py) nhận event và snapshot từ ML-04. Mọi dự đoán có `method='rule'`, `model_version='rule-v2'`, `decision_status='uncertain'` và `confidence=null`. Một mốc sớm phải đúng `detected_at + window_s` và nằm trước lúc đóng. Kết quả cuối dùng `window_s=null` và `as_of=end_at`.

Baseline cần có đỉnh PM2.5 và tỷ lệ mẫu PM2.5 hợp lệ từ 0,8. Độ tăng đỉnh lấy `pm25_peak` trừ nền PM2.5 của detector. Các ngưỡng dưới đây dùng để chạy demo và cần đối chiếu với dữ liệu thật:

- `frying` khi đỉnh PM2.5 tăng từ 30 µg/m³, VOC raw giảm từ 200 ticks và nhiệt độ tăng từ 1 °C.
- `boiling` khi đỉnh PM2.5 tăng dưới 30 µg/m³, độ ẩm tăng từ 3 điểm %RH và nhiệt độ tăng từ 0,5 °C.
- `cleaning` khi đỉnh PM2.5 tăng dưới 30 µg/m³, VOC raw giảm từ 500 ticks, có CO₂ nền/sự kiện và CO₂ tăng dưới 50 ppm.
- `occupied_room` khi đỉnh PM2.5 tăng dưới 30 µg/m³ và CO₂ tăng từ 150 ppm.

Thiếu tín hiệu bắt buộc, thiếu độ phủ, hoặc có nhiều luật cùng khớp thì trả `unknown`. Các ca thắp hương, hương muỗi và bụi từ ngoài trời cần thêm bằng chứng để phân biệt với các ứng viên khác. Các nhãn gợi ý từ `rule-v2` dùng để thử luồng dự đoán và review.

Khi nối Backend, lấy `event_id` từ response của `POST /internal/v1/events` và truyền qua path của PATCH event và POST prediction. Caller cấp `Idempotency-Key` riêng cho từng thao tác POST và dùng lại khóa khi retry. Lệnh replay xuất body offline cho các sự kiện đã đóng.

## ML-06 · Dựng dataset và khóa train/test

Chạy tại thư mục gốc bằng môi trường backend hiện có (tái sử dụng Pydantic models của backend):

```powershell
python -m ml.dataset --input exports/synthetic-h01-v0.3 --out local/ml06/synthetic-h01-v0.3 --kind synthetic --test-groups 2
```

Thư mục đầu vào chứa `readings.jsonl`, `labels.json`, `manifest.json` do Thuỷ export. CLI lấy `dataset_version` từ manifest. Bản hiện hành là `synthetic-h01-v0.3`, thay thế v0.2 cho các lệnh và kết quả ML-06/ML-07 bên dưới. `--kind` ghi rõ nguồn `synthetic` hoặc `real`. Môi trường Windows cần hỗ trợ timezone `Asia/Ho_Chi_Minh` (đã có `tzdata` trong requirements backend).

Hai file đầu ra nằm trong `local/`:

- `dataset.json` ghi phiên bản dữ liệu, SHA-256 đầu vào/code/đặc trưng đầu ra, danh sách event và label theo train/test, số event theo lớp/hộ, chất lượng readings/nhãn và các ca cần rà soát.
- `samples.jsonl` chứa các snapshot 30/60/120 giây tính từ **giờ bắt đầu nhãn thật**, cùng snapshot cuối tại `end_at`. Mỗi dòng ghi `event_key`, nhãn đích, split và snapshot. Khi huấn luyện, đầu vào là `features.values`; các trường nhãn, ID, split và thời điểm phục vụ ghép dữ liệu/đánh giá.

Loader kiểm tra schema bằng models dùng chung, số dòng, SHA-256 và revision nhãn. Replay chống trùng bằng ML-01, phát theo giờ nhận, bỏ mẫu có timestamp không tăng như luồng realtime. Các mẫu thiếu giữ `null`.

Chỉ ghép nhãn cùng hộ/phòng giao khoảng event. Phiên phải `completed` và `confirmed` để làm ground truth. Event đang mở, thiếu nhãn, giao nhãn chưa chắc, giao nhiều phiên nhãn hoặc thuộc `background`/`unknown`/`mixed` được ghi trong audit và loại khỏi bộ phân loại 7 lớp. Ca đa nhãn cần rà soát và chia đoạn chồng lấn để đánh giá `mixed` riêng. Các phiên nền và nhãn chưa được phát hiện vẫn có ID cùng split trong metadata để ML-08 tính báo giả/bỏ sót.

Có nhiều hộ thì giữ nguyên mỗi hộ trong một tập; `--test-groups` hộ cuối theo thứ tự mã hộ được giữ lại để test. Có một hộ thì giữ lại các ngày cuối theo giờ Việt Nam. Toàn bộ các cửa sổ của cùng event giữ cùng split. Event train có cửa sổ nền/guard dùng chung readings với event test sẽ bị loại và ghi lý do. Cần số nhóm lớn hơn `--test-groups`; kiểm tra `ready_for_training` và cảnh báo lớp thiếu trước ML-07. Việc chọn ngưỡng, tiền xử lý và tuning tiếp theo dùng tập train.

Tại mỗi mốc đánh giá, `not_detected` nghĩa là chưa quan sát được phát hiện, `event_closed` nghĩa là event đã kết thúc; cả hai giữ `features=null` và còn nguyên dòng trong dataset. `available` nghĩa là có snapshot; các cột cảm biến thiếu trong snapshot vẫn có thể là `null`.

Với gói `synthetic-h01-v0.3` hiện tại (73.698 readings, 144 phiên nhãn), mặc định khóa 02–05/12/2026 vào train và 06–07/12/2026 vào test: 62/34 event, tổng 384 dòng theo các cửa sổ. Số event theo lớp không cân bằng; 30 phiên nhãn nguồn chính chưa ghép được event và chưa tham gia huấn luyện. Đây là dataset synthetic một hộ để phát triển ML-07/ML-08. Phần nghiệm thu ML-06 trên dữ liệu thu thật còn cần export readings/nhãn thật của nhóm. Xem [biên bản ML-07](ML07_RESULTS.md) để biết phân bố lớp và giới hạn đánh giá.

Chạy lại lệnh với cùng dữ liệu/code cho kết quả giống nhau. Khi đổi dữ liệu, code hoặc split, chọn thư mục đầu ra mới để giữ bản đã khóa cho việc so sánh. Dùng `python -m unittest discover -s tests -p test_ml_dataset.py -v` để chạy test riêng ML-06.

## ML-07 · Random Forest và so sánh baseline

Môi trường chạy cần các dependency backend, `jsonschema` cho tests và các gói
trong [requirements.txt](requirements.txt). Máy hiện tại đã có các gói ML trong
`python` mặc định; `.venv/Scripts/python.exe` hiện chưa có scikit-learn/NumPy.
Không có thư viện nào được cài thêm trong chặng này.

```powershell
python -m ml.train --input local/ml06/synthetic-h01-v0.3 --out local/ml07/synthetic-h01-v0.3-rf-final-v1
```

[train.py](train.py) dùng **một snapshot cuối tại `end_at` cho mỗi event**,
giữ nguyên train/test của ML-06. Baseline `rule-v2` và RF `rf-final-v1` nhận cùng
snapshot của cùng event test. Không dùng nhãn, ID hộ/phòng/node, timestamp hay
split làm đầu vào mô hình. Đây là phân loại event đã phát hiện và ghép nhãn hợp lệ;
đánh giá sớm, báo giả và bỏ sót thuộc ML-08.

RF gồm 200 cây, `min_samples_leaf=2`, `max_features='sqrt'`,
`class_weight='balanced'`, `random_state=42`, `n_jobs=1`; không tuning trên test.
Pipeline dùng thứ tự 11 khóa `features_v1` lấy từ model schema chung. Cột hoàn toàn
thiếu ở train bị bỏ khỏi estimator và được ghi trong báo cáo; các cột còn lại được
điền bằng trung vị train và bổ sung chỉ báo thiếu. Snapshot/dữ liệu gốc vẫn giữ
`null`; không điền 0 vào dữ liệu cảm biến. Pipeline tiền xử lý được lưu cùng RF.

Thư mục đầu ra chứa:

- `model.joblib`: pipeline đã fit, thứ tự đặc trưng, phiên bản và hash dataset/code.
- `report.json`: macro-F1 trên đủ 7 lớp, precision/recall/F1 từng lớp, ma trận
  7 hàng × 8 cột (thêm cột prediction `unknown`), tỷ lệ unknown, split, tham số,
  phiên bản thư viện và SHA-256 artifact.
- `test_predictions.jsonl`: nhãn thật để đối chiếu và hai body prediction
  `rule`/`rf` cho từng event, đúng schema `predictionCreate`.

Hash/count samples, hash code ML-06, khóa event/label và split được kiểm tra trước
huấn luyện. Mỗi event phải có đúng một snapshot cuối. Lệnh có thể chạy lại với cùng
đầu vào; từ chối ghi đè kết quả khác. Nếu đổi dữ liệu/code/môi trường, chọn thư mục
kết quả mới. Không nạp file joblib từ nguồn không tin cậy.

Ví dụ suy luận độc lập với model vừa tạo:

```python
import joblib
from ml.train import predict_snapshot

model = joblib.load('local/ml07/synthetic-h01-v0.3-rf-final-v1/model.joblib')
source_label = predict_snapshot(model, final_snapshot)
```

`final_snapshot` phải được tính bằng ML-04 ở cuối event và đúng revision code
đặc trưng đã ghi trong report. Mô hình này chưa được đánh giá cho snapshot sớm.
Hàm trả `unknown` nếu toàn bộ cột RF sử dụng đều thiếu. Các prediction RF xuất ra
giữ `confidence=null`, `decision_status='uncertain'` vì chưa hiệu chỉnh xác suất.
Việc thay classifier trong backend được thực hiện riêng ở ML-09.

Kết quả hiện hành trên `synthetic-h01-v0.3`, dữ liệu **synthetic một hộ**:
baseline macro-F1 **0,5000**, RF **0,6613**, với 62 event train và cùng 34 event test. Xem
[biên bản kết quả ML-07](ML07_RESULTS.md) để đọc ma trận nhầm lẫn và giới hạn.
Các số này không chứng minh độ chính xác trên dữ liệu thu thật hoặc hộ khác.

```powershell
python -m unittest discover -s tests -p test_ml_train.py -v
```

## ML-08 · Đánh giá nhận diện sớm

Chạy bằng Python có dependency backend và các gói trong `ml/requirements.txt`:

```powershell
python -m ml.evaluate --input local/ml06/synthetic-h01-v0.3 --export exports/synthetic-h01-v0.3 --out local/ml08/synthetic-h01-v0.3-rf-early-v1-r2
```

[`evaluate.py`](evaluate.py) đối chiếu hash của dataset và export trước khi đọc
nhãn. Mốc 30/60/120 giây tính từ `label.start_at`; snapshot ML-04 chỉ chứa dữ liệu
có sẵn đến `as_of`. Mỗi mốc huấn luyện một RF `rf-early-v1` riêng bằng snapshot
train tại đúng mốc đó. Không dùng model cuối sự kiện của ML-07 cho dự đoán sớm.

Tập đánh giá chính chứa **đủ 42 phiên nhãn nguồn test**, 6 phiên/lớp, kể cả 8 phiên
chưa ghép event. Macro-F1 trung bình trên đủ 7 lớp; `unknown` và chưa có dự đoán
đều tính vào lỗi ở lớp thật. Báo cáo tách tỷ lệ hai trường hợp này, đồng thời ghi
F1 trên các ca có dự đoán để đối chiếu. Không có snapshot khi chưa phát hiện,
event đã đóng hoặc event không đủ điều kiện ghép nhãn. Không mang dự đoán cuối
event đã đóng sang mốc sau.

Artifact gồm `report.json` (từng mốc/lớp/hộ, ma trận 7 × 9, audit detector,
ablation, LOHO, hash/code/dependency), `test_predictions.jsonl` (126 dòng đánh giá
chính) và `model.joblib` (pipeline theo mốc/biến thể). Record đánh giá dùng đồng hồ
nhãn thật và giá trị nội bộ `no_prediction`; đây là dữ liệu offline, không phải
payload `predictionCreate` để gửi vào API realtime.

Audit detector ghép một-một các khoảng cùng hộ/phòng theo thứ tự bắt đầu nhãn,
chọn event chưa ghép có `detected_at` gần giờ bắt đầu nhãn nhất. Độ trễ giữ dấu,
có cả độ trễ theo `detected_at` và giờ event sẵn có tại backend. Báo giả chỉ đếm
trong phiên nền đã xác nhận; event chưa có nhãn hoặc nhãn mơ hồ được ghi riêng.

Ablation bỏ từng nhóm đặc trưng PM/VOC/SCD40 khi fit classifier; giữ detector và
khóa train/test như cũ. Đây chưa phải thử nghiệm tắt cảm biến ở toàn bộ pipeline.
Nếu có ít nhất hai hộ, CLI chạy thêm các fold giữ lại từng hộ, fit lại bằng các hộ
còn lại và báo cáo lớp thiếu. Với v0.3 chỉ có H01, LOHO được ghi `skipped`.

Kết quả RF hiện hành: macro-F1 **0,3078 / 0,5113 / 0,5464** tại 30/60/120 giây.
Detector ghép được 34/42 phiên test, bỏ sót 8 phiên; không ghi nhận báo giả trong
6 phiên nền test. Xem [báo cáo ML-08](ML08_RESULTS.md) để đọc đầy đủ số liệu,
phân bố lớp, độ trễ và giới hạn dữ liệu synthetic một hộ.

```powershell
python -m unittest discover -s tests -p test_ml_evaluate.py -v
```

## ML-09 · RF realtime → backend → dashboard

[`runtime_model.py`](runtime_model.py) huấn luyện artifact `rf-realtime-v1` từ
đúng tập train đã khóa của v0.3, dùng snapshot theo `detected_at + window_s`,
giống backend realtime. Các model ML-08 dùng đồng hồ nhãn thật được giữ để đánh
giá; không dùng chúng thay trực tiếp cho artifact realtime.

```powershell
python -m ml.runtime_model --input local/ml06/synthetic-h01-v0.3 --export exports/synthetic-h01-v0.3 --out local/ml09/synthetic-h01-v0.3-rf-realtime-v1
```

[`pipeline.create_pipeline(model_path=...)`](pipeline.py) nạp artifact đã kiểm
tra hash, revision đặc trưng và dependency, rồi ghép detector ML-03, extractor
ML-04 và RF vào `ThanhMlPipelineAdapter`. Giữ một instance cho luồng MQTT; gọi
`pipeline.process_reading(reading_dict)` với reading đã xác thực, chống trùng,
giữ `received_at`. Kết quả theo giao diện `MlStepResult` hiện có của backend.

RF trả `method='rf'`, `model_version='rf-realtime-v1'`, `confidence=null`,
`decision_status='uncertain'`. Thiếu mô hình ở mốc đó hoặc thiếu độ phủ PM2.5
(dưới 0,8) trả `unknown`. Không dùng xác suất RF chưa hiệu chỉnh làm confidence.
Backend lưu RF gốc và lượt LLM review riêng, dashboard vẫn hiển thị null đúng
quy ước. Xem [kết quả và cách chạy ML09](ML09_RESULTS.md).

Orchestrator hiện giữ giờ nhận và không tạo dự đoán ở mốc xảy ra trước khi event
được phát hiện tại backend. Mẫu nhận sau `as_of` không được tính vào snapshot.
Replay lịch sử/tăng tốc không được coi như dữ liệu đã sẵn có ở các mốc quá khứ;
để kiểm chứng nhận diện sớm trực tiếp, dùng `replay_demo --speed 1`.

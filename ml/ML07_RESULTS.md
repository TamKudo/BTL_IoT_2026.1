# ML-07 · Biên bản chạy Random Forest

Ngày chạy: **12/12/2026**. **Bản kết quả hiện hành dùng `synthetic-h01-v0.3`,
thay thế kết quả v0.2.** Đã chạy huấn luyện/đánh giá offline trên dữ liệu giả lập;
chưa nghiệm thu mô hình trên dữ liệu thu thật.

## Dữ liệu và phiên bản

- Dataset: `synthetic-h01-v0.3`, `dataset_kind=synthetic`, preparation `ml06-v1`.
- Đầu vào: 73.698 readings, 144 phiên nhãn đã xác nhận; một hộ H01.
- Đặc trưng: `features_v1`, 11 khóa, tính bằng ML-04. Report lưu hash code tính
  đặc trưng do ML-06 khóa; không dựng một bộ đặc trưng khác cho RF.
- Model: `rf-final-v1`; baseline: `rule-v2`; evaluation: `ml07-v1`.
- Train: 02–05/12/2026, **62 event**. Test: 06–07/12/2026,
  **34 event**. Chia theo ngày Việt Nam từ ML-06; phân bố lớp ở bảng bên dưới.
- Mỗi event dùng một snapshot cuối `as_of=end_at`, `window_s=null`.
  Mọi snapshot sớm của cùng event giữ nguyên split trong dataset, không được
  đưa thêm vào lượt huấn luyện hoặc báo cáo này.
- Dataset metadata SHA-256:
  `c6fa06a699c55ca75eeeee0a395194d8b77d753150f0493d79c3780aeaf2583f`.
- Samples SHA-256:
  `4b9df9d70315c8c25022f427694c5e34104df083a6b4d3bf7497dd000c969d3b`.

| Lớp | Event train | Event test | Phiên nhãn nguồn chưa ghép event |
|---|---:|---:|---:|
| `boiling` | 3 | 2 | 13 |
| `cleaning` | 2 | 4 | 12 |
| `frying` | 12 | 6 | 0 |
| `incense` | 12 | 6 | 0 |
| `mosquito_incense` | 12 | 6 | 0 |
| `occupied_room` | 11 | 4 | 3 |
| `outdoor_inflow` | 10 | 6 | 2 |
| Tổng | **62** | **34** | **30** |

18 phiên `background` không thuộc bộ phân loại 7 lớp. Có 30/126 phiên nhãn nguồn
chính chưa ghép được event detector, tập trung ở `boiling` và `cleaning`.
ML-06 tạo 384 dòng cửa sổ: 353 `available`, 23 `not_detected`, 8 `event_closed`.
ML-07 chỉ dùng 96 snapshot cuối khả dụng, mỗi event một mẫu; không dùng 384 dòng
làm 384 sự kiện độc lập.

Trước khi dựng ML-06, đã sửa 527 reading có cờ SCD40 khác `ok` bằng cách đặt
`scd40_sample_at=null`, đúng contract; các trường khác và file nhãn giữ nguyên.
Đã cập nhật hash trong manifest. Bản sao trước sửa và audit nằm tại
[`local/ml07/input-backups/synthetic-h01-v0.3-a1745ba3/`](../local/ml07/input-backups/synthetic-h01-v0.3-a1745ba3/).

## Cách tái chạy

Tại gốc repo, dùng Python có dependency backend và các gói ML trong
`ml/requirements.txt`. Lượt này dùng Python 3.12.10, scikit-learn 1.8.0,
NumPy 2.4.4, SciPy 1.17.1, joblib 1.5.3, threadpoolctl 3.6.0.
Lượt train dùng Python hệ thống; `.venv` hiện chưa có scikit-learn/NumPy.

```powershell
python -m ml.dataset --input exports/synthetic-h01-v0.3 --out local/ml06/synthetic-h01-v0.3 --kind synthetic --test-groups 2
python -m ml.train --input local/ml06/synthetic-h01-v0.3 --out local/ml07/synthetic-h01-v0.3-rf-final-v1
```

Mọi artifact nằm trong `local/` đã được Git bỏ qua. `report.json` ghi chính xác
split, danh sách test event, tham số RF, dependency/code hash và hash artifact.
Đổi đầu vào/code thì chọn thư mục đầu ra mới.

- [Dataset ML-06 hiện hành](../local/ml06/synthetic-h01-v0.3/dataset.json).
- [Report ML-07 hiện hành](../local/ml07/synthetic-h01-v0.3-rf-final-v1/report.json).
- [Prediction từng event test](../local/ml07/synthetic-h01-v0.3-rf-final-v1/test_predictions.jsonl).
- [Model đã huấn luyện](../local/ml07/synthetic-h01-v0.3-rf-final-v1/model.joblib).

RF dùng 200 cây, `min_samples_leaf=2`, `max_features='sqrt'`,
`class_weight='balanced'`, seed 42, một luồng. Tiền xử lý và lựa chọn cột chỉ fit
trên train. Không tìm siêu tham số hoặc thay luật theo kết quả test. Đầu vào RF
chỉ là `features.values`; nhãn dùng làm đích huấn luyện và đối chiếu đánh giá.

## Kết quả trên cùng 34 event test

Macro-F1 lấy trung bình đủ 7 lớp chính; prediction `unknown` vẫn tính là lỗi
ở lớp thật và xuất hiện ở cột riêng trong ma trận.

| Phương pháp | Macro-F1 | Đúng / tổng | Unknown |
|---|---:|---:|---:|
| Baseline `rule-v2` | 0,500000 | 12 / 34 | 22 / 34 (64,71%) |
| RF `rf-final-v1` | 0,661348 | 22 / 34 | 0 / 34 |

| Lớp thật | Số event test | F1 baseline | F1 RF |
|---|---:|---:|---:|
| `boiling` | 2 | 1,000000 | 1,000000 |
| `cleaning` | 4 | 1,000000 | 0,400000 |
| `frying` | 6 | 0,500000 | 0,857143 |
| `incense` | 6 | 0,000000 | 0,333333 |
| `mosquito_incense` | 6 | 0,000000 | 0,181818 |
| `occupied_room` | 4 | 1,000000 | 1,000000 |
| `outdoor_inflow` | 6 | 0,000000 | 0,857143 |

Ma trận: hàng là nhãn thật, cột là nhãn dự đoán. Viết tắt: B = `boiling`,
C = `cleaning`, F = `frying`, I = `incense`, M = `mosquito_incense`,
O = `occupied_room`, T = `outdoor_inflow`, U = `unknown`.

Baseline:

| Thật \ Dự đoán | B | C | F | I | M | O | T | U |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| C | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| F | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 4 |
| I | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| M | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |
| O | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 |
| T | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6 |

Random Forest:

| Thật \ Dự đoán | B | C | F | I | M | O | T | U |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| C | 0 | 1 | 0 | 0 | 3 | 0 | 0 | 0 |
| F | 0 | 0 | 6 | 0 | 0 | 0 | 0 | 0 |
| I | 0 | 0 | 1 | 2 | 1 | 0 | 2 | 0 |
| M | 0 | 0 | 1 | 4 | 1 | 0 | 0 | 0 |
| O | 0 | 0 | 0 | 0 | 0 | 4 | 0 | 0 |
| T | 0 | 0 | 0 | 0 | 0 | 0 | 6 | 0 |

RF nhầm 12 event: 3 `cleaning` thành `mosquito_incense`; 4 `incense` lần lượt
thành `frying` (1), `mosquito_incense` (1), `outdoor_inflow` (2); 5
`mosquito_incense` thành `incense` (4) và `frying` (1). `cleaning` chỉ có 2 event
train, còn `boiling` có 3; tập train hiện mất cân bằng rõ rệt.
Baseline trả `unknown` cho 22 event: 4 `frying` và toàn bộ 18 event thuộc ba lớp
`incense`, `mosquito_incense`, `outdoor_inflow`.
Các body prediction giữ `confidence=null`, `decision_status='uncertain'`;
chưa có bước hiệu chỉnh xác suất hay ngưỡng chấp nhận đã được kiểm chứng.

## Phạm vi nghiệm thu còn lại

Đây là kiểm chứng pipeline và đánh giá trên **dữ liệu giả lập**, không phải kết quả
thực nghiệm trên hộ gia đình. Bộ dữ liệu nhỏ, cùng một bộ sinh và một hộ nên chưa
đánh giá được khả năng tổng quát hóa. Chỉ đánh giá event đã phát hiện và có nhãn
hợp lệ; 30 phiên nhãn nguồn chưa ghép event nằm ngoài mẫu tính macro-F1 ở đây,
nên metric không phản ánh bỏ sót hoặc báo giả của detector. Snapshot cuối có thể dùng
thời lượng/đỉnh toàn event, vì vậy kết quả này không đại diện nhận diện sớm.

ML-08 đã có [báo cáo riêng](ML08_RESULTS.md) trên cùng v0.3: đánh giá mốc
30/60/120 giây theo nhãn thật, độ trễ, unknown/chưa dự đoán, báo giả/bỏ sót và
ablation đặc trưng. Cần thêm dữ liệu thật và nhiều hộ để xác minh khả năng tổng
quát hóa. [ML-09](ML09_RESULTS.md) đã nối classifier với backend. XGBoost là phần tùy chọn chưa
thực hiện ở chặng này.

## Kiểm tra đã thực hiện

- `python -m unittest discover -s backend/tests -v`: 87 test pass.
- `python -m unittest discover -s tests -v`: 130 test pass, gồm 9 test mới ML-07.
- `ruff check backend/app backend/tests`: pass.
- `ruff check ml/train.py tests/test_ml_train.py`: pass.
- `python contracts/check_fixtures.py`: cả ba fixture pass.
- Đối chiếu SHA-256 của model và prediction với `report.json`: khớp.
- Validate 68 body prediction của 34 event test theo schema chung; nạp lại model
  và đối chiếu cả 34 dự đoán RF: khớp.
- Đối chiếu bản sao đầu vào: đúng 527 dòng chỉ thay `scd40_sample_at` thành
  `null`; `labels.json` giữ nguyên; export sau sửa qua kiểm tra schema/hash/count.

Trên máy này Ruff nằm ở `.venv/Scripts/ruff.exe`. Khi chuyển hướng output test
backend ra file, đặt `$env:PYTHONIOENCODING = 'utf-8'` để lệnh in tiếng Việt không
gặp lỗi console CP1252. Không thay đổi backend để xử lý cấu hình console này.

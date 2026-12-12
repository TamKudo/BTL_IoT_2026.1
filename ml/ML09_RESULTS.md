# ML-09 · Bàn giao RF realtime và khắc phục tích hợp

Ngày kiểm tra: **12/12/2026**. Dataset hiện hành: `synthetic-h01-v0.3`.
Đã nối classifier RF vào backend, sửa lỗi giờ nhận và kiểm chứng MQTT → SQLite
→ event/prediction → API → client frontend/Bot. Dữ liệu kiểm chứng là giả lập.

## 1. Artifact và giao diện

Model `rf-realtime-v1`, đặc trưng `features_v1`. Giữ nguyên train/test ML-06:
chỉ fit 62 event train, không dùng event test để huấn luyện hoặc chỉnh tham số.
Mỗi mốc có RF và pipeline tiền xử lý riêng:

| Mốc | Đồng hồ snapshot | Event train có snapshot |
|---|---|---:|
| 30 s | `detected_at + 30 s` | 61 |
| 60 s | `detected_at + 60 s` | 59 |
| 120 s | `detected_at + 120 s` | 49 |
| Cuối | `end_at` | 62 |

Các mốc bằng hoặc sau lúc đóng event và mốc trước khi event sẵn có bị loại.
Extractor dùng chung ML-04, giữ giờ nhận và null. RF giữ tham số của ML-07/ML-08
(200 cây, seed 42, `min_samples_leaf=2`, class weight balanced), không tuning
bằng kết quả smoke test. Đây là artifact theo đồng hồ vận hành; không suy ra
độ chính xác thực tế từ việc chạy được luồng tích hợp. Báo cáo ML07/ML08 đã khóa
vẫn giữ kết quả và mẫu số riêng.

```powershell
python -m ml.runtime_model --input local/ml06/synthetic-h01-v0.3 --export exports/synthetic-h01-v0.3 --out local/ml09/synthetic-h01-v0.3-rf-realtime-v1
```

- [Manifest artifact](../local/ml09/synthetic-h01-v0.3-rf-realtime-v1/report.json):
  split, danh sách train event từng mốc, class counts, hash, dependency và cảnh báo.
- [Model bundle](../local/ml09/synthetic-h01-v0.3-rf-realtime-v1/model.joblib):
  bốn pipeline đã fit, gồm lựa chọn cột, trung vị và chỉ báo thiếu chỉ học từ train.
- `test_predictions.jsonl` trong thư mục này rỗng: lệnh dựng artifact không chạy
  đánh giá test hoặc công bố metric mới.

Hàm bàn giao: `ml.pipeline.create_pipeline(model_path=directory)` trả
`ThanhMlPipelineAdapter`. Backend gọi một instance bằng
`process_reading(reading.model_dump(mode='json'))`. Giữ `received_at`.
Kết quả là `MlStepResult` mở/đóng event và các prediction đúng contract v1.
Loader xác minh SHA-256 trước khi nạp joblib, kiểm tra đồng hồ `detected_at`,
revision code đặc trưng và phiên bản thư viện. Chỉ nạp artifact local tin cậy.

Prediction RF có `confidence=null`, `decision_status='uncertain'`,
`review_of_prediction_id=null`. Mốc không có classifier hoặc snapshot thiếu
PM2.5/độ phủ dưới 0,8 trả `unknown`. Lượt LLM có prediction riêng tham chiếu RF
gốc; không thay ground truth hoặc ghi đè dự đoán RF.

[Ví dụ body prediction RF](examples/rf_prediction.json) được lấy từ API/DB của
lượt kiểm chứng mạng thật bên dưới, có đủ snapshot và đã validate với
`predictionCreate` trong schema chung. Thuỷ dùng `event_id` backend cấp qua path
`POST /internal/v1/events/{event_id}/predictions`; Phúc có thể dùng body này để
thử hiển thị `confidence=null`.

## 2. Lỗi thời gian đã sửa

Orchestrator giữ `received_at` khi chuyển reading sang ML. Extractor lọc theo
`max(timestamp, received_at) <= as_of`; không hồi tố reading đến sau mốc.
Adapter còn ghi nhận khi event được backend phát hiện, không backfill prediction
tại mốc trước thời điểm đó. Thời gian `start_at`/`detected_at`/`end_at` của event
vẫn theo detector và contract, không tự đổi sang giờ nhận.

| Ca hồi quy | Trước sửa | Sau sửa |
|---|---:|---:|
| Reading PM2.5=999 đo tại `00:01:12Z`, nhận lúc `00:01:15Z`; snapshot `as_of=00:01:12Z` | Đỉnh 999 | **Đỉnh 80** |
| Event được backend nhận biết sau mốc dự đoán | Có thể backfill mốc quá khứ | **Không tạo prediction ở mốc đó** |

Test replay trước đây yêu cầu bỏ giờ nhận đã được sửa để mô phỏng rõ giờ nhận
trên đồng hồ logic. Test pilot end-to-end dùng nhịp 1 Hz để kiểm chứng mốc sớm.
Không bỏ giờ nhận trong realtime để làm replay tăng tốc có thêm prediction.

## 3. Môi trường demo đã cấu hình

Đã cài đủ 5 gói đã khóa trong `ml/requirements.txt` vào `.venv` sau xác nhận;
`pip check` pass. Backend local hiện có:

```env
ML_PIPELINE_MODE=model
ML_MODEL_PATH=local/ml09/synthetic-h01-v0.3-rf-realtime-v1
LLM_REVIEW_MODE=mock
```

Đã tạo `frontend/.env.local` để đọc API backend thật cho H01 bằng user token
hiện có. Không dùng service token và không ghi token vào báo cáo/source/test.
Cả `.env` và `frontend/.env.local` được Git bỏ qua. Cần khởi động lại backend
và Vite đang chạy để nạp cấu hình mới.

```powershell
# Terminal backend, tại gốc repo, sau khi broker đã chạy:
python -m uvicorn backend.app.api.main:create_app --factory --host 127.0.0.1 --port 8000
# Terminal frontend:
cd frontend
npm run dev
```

Để phát lại bản demo với mốc sớm trên đồng hồ thật, từ terminal khác ở gốc repo:

```powershell
python -m backend.scripts.replay_demo --scenario frying --speed 1 --send-lwt
```

Replay sẽ ghi thêm telemetry vào DB backend đang dùng. Để thử lại nhiều lần,
dùng DB demo riêng theo backend README, giữ DB thu thật của nhóm riêng biệt.

## 4. Kiểm chứng mạng thật

Đã khởi động Mosquitto và Uvicorn trên cổng loopback riêng, SQLite mới trong
`local/`; không dùng DB/broker đang thu của người dùng. Gửi trước phần nền có
giờ lịch sử để ổn định detector, sau đó gửi đoạn sự kiện đúng nhịp **1 Hz** theo
thời gian thật, giữ giờ nhận thật ở backend. Chờ đủ 30/60/120 giây và đóng event.

| Kết quả | Giá trị xác minh |
|---|---|
| Readings có giờ duy nhất | 200 |
| Gửi lại gói đầu | Không tăng số reading |
| Gói chưa NTP | Lưu riêng, không vào ML/readings có giờ |
| Event | 1 event đóng |
| RF | 4 prediction: 30/60/120 giây và cuối; cả 4 ra `frying` |
| Confidence RF | `null` ở cả 4 prediction |
| LLM mock | 4 prediction review riêng |
| Bot client HTTP | Tạo và kết thúc nhãn thành công |
| Báo cáo tuần | 2 báo cáo phòng/cả hộ được tính và lưu |
| Client frontend thật | Đọc node, 60 reading gần nhất, event với 8 prediction, nhãn và báo cáo tuần |
| Auth/CORS | 401 khi thiếu token, 403 khi khác hộ, origin dashboard được phép |
| Ca lỗi giờ nhận cũ | Đỉnh lưu 80, bằng snapshot trích độc lập đúng mốc |

- [Kết quả JSON](../local/ml09/smoke-results.json).
- [Log MQTT/HTTP/RF](../local/ml09/live-network.log).
- [Script kiểm chứng local](../local/ml09/verify_live.py).

Đã thêm test tự động cho model clock, train-only, artifact hỏng/sai revision,
confidence null, missing-data unknown, model-mode MQTT bridge→API, giữ RF/LLM
riêng và hai ca hồi quy thời gian. Test dùng export/DB tạm độc lập, không phụ
thuộc dataset local của người dùng.

Kiểm tra sau sửa trong `.venv`: **93 test backend và 147 test Python chung pass**;
frontend **126 test pass**, production build pass; Ruff, fixture chung và
`pip check` đều pass. Có 5 test ML09 mới và 2 test hồi quy giờ nhận mới.

## 5. Giới hạn

Luồng realtime RF đã tích hợp và kiểm chứng bằng dữ liệu giả lập; chưa đánh giá
độ chính xác trên dữ liệu thu thật hoặc hộ khác. Không dùng smoke test để thay
bảng metric ML08. Chưa chạy ESP32 thật, Telegram long polling với người dùng
hoặc gọi OpenAI bằng key thật trong lượt này. LLM demo hiện chủ động dùng mock.
Detector vẫn giữ state trong RAM như thiết kế hiện tại.

# 04 · Bộ công cụ Kiểm chứng Thị trường Beta (15–30 Người dùng Thật)

> **Nguyên tắc học thuật:** Tuyệt đối **không tự chế số liệu khảo sát**. Toàn bộ minh chứng trình bày trước Hội đồng phải đến từ **người dùng thật** trải nghiệm trực tiếp trên `https://harmony-auralis.site`, kết hợp giữa **dữ liệu hành vi tự động trong cơ sở dữ liệu** (`practice_sessions`, `gpu_usage_logs`, `public_shares`, `payment_orders`) và **phiếu khảo sát chuẩn SUS + NPS + WTP**.

---

## 1. Kế hoạch Tuyển mẫu Thử nghiệm (Mục tiêu: 15–30 người trong 7–14 ngày)

| Nhóm phân khúc | Số lượng mục tiêu | Tiêu chí tuyển chọn | Kênh mời |
| :--- | :---: | :--- | :--- |
| **Nhóm A · Tự học Piano (B2C)** | 10–15 người | Sinh viên, người đi làm mới tập hoặc chơi Piano bán chuyên (trình độ 0–2 năm). | CLB âm nhạc trường ĐH, nhóm Facebook/Discord tự học Piano, bạn bè. |
| **Nhóm B · Ca sĩ Cover / Creator** | 5–10 người | Người hay hát cover, làm karaoke, cần tách lời đa ngôn ngữ (Việt/Anh/Nhật) và đệm piano. | Nhóm Cover nhạc, CLB văn nghệ, sinh viên ngành ngôn ngữ/nhạc. |
| **Nhóm C · Giảng viên / Trung tâm (B2B)** | 3–5 người | Giáo viên dạy Piano tự do hoặc chủ lớp nhạc nhỏ (đang soạn bài thủ công bằng MuseScore/tay). | Nhờ giảng viên hướng dẫn giới thiệu hoặc nhắn trực tiếp 10 giáo viên Piano gần khu vực. |

> **Ưu đãi khuyến khích thử nghiệm:** Tặng sẵn `100 credit` khi đăng ký tài khoản (hoặc cấp thêm `200 credit` / nâng thử `Pro` trong `AdminDashboard` cho giảng viên Nhóm C để họ test đầy đủ không bị gián đoạn).

---

## 2. Kịch bản Thử nghiệm 15 Phút (5 Nhiệm vụ Đo lường được)

Gửi đường dẫn `https://harmony-auralis.site` cho người thử và yêu cầu họ hoàn thành lần lượt **5 nhiệm vụ** (không cần giải thích trước để đo tính trực quan thực sự của giao diện):

| Nhiệm vụ | Mục tiêu đo lường | Chỉ số thu tự động trong DB |
| :--- | :--- | :--- |
| **T1 · Đăng ký & Xác thực OTP** | Thời gian hoàn tất đăng ký, nhận email OTP và vào được `/studio`. | `accounts` (`verify_status = VERIFIED`) |
| **T2 · Tạo bản nhạc & Chuyển 4 trình độ** | Tải lên 1 bài MIDI/MP3 bất kỳ → chuyển thử sang trình độ **Nhập môn** hoặc **Trung cấp** kèm **gợi ý ngón tay 1–5** theo cỡ bàn tay. | `gpu_usage_logs`, `projects` |
| **T3 · Chỉnh sửa nốt & Xuất bản nhạc** | Bật chế độ **Chỉnh sửa** trong `Piano & Takes`, thử sửa/thêm 1 nốt và mở xem/in bản nhạc 2 khuông MusicXML. | Trải nghiệm định tính (câu hỏi khảo sát) |
| **T4 · Tập đàn 88 phím & AI Piano Coach** | Bấm **Mở trên đàn Piano**, chạy chế độ **Chờ nốt** hoặc **Nhịp điệu** tối thiểu 30 giây và xem bảng chấm điểm cuối phiên. | `practice_sessions` (`score_total`, `pitch_accuracy`, `timing_accuracy`, `duration_sec`) |
| **T5 · Songscription hoặc Chia sẻ công khai** | Thử tách lời 1 đoạn nhạc (Nhóm B) hoặc bấm **Chia sẻ liên kết luyện tập** và gửi cho 1 người khác mở thử (Nhóm A/C). | `public_shares` (`views`), `gpu_usage_logs` (`job_kind = songscription`) |

---

## 3. Bộ Câu hỏi Khảo sát Chuẩn (Sẵn sàng dán vào Google Form)

Thiết kế phiếu khảo sát chỉ mất **3 phút trả lời**, gồm 4 phần chuẩn hóa quốc tế để tính điểm tự động bằng script `export_beta_metrics.py`:

### Phần A — Thông tin Phân loại (3 câu)
1. **Nhóm người dùng (`segment`):** `Tự học Piano` / `Ca sĩ Cover - Sáng tạo nội dung` / `Giảng viên - Trung tâm âm nhạc` / `Khác`
2. **Trình độ chơi Piano hiện tại (`level`):** `Chưa biết gì` / `Nhập môn (< 1 năm)` / `Trung cấp (1–3 năm)` / `Nâng cao / Giảng dạy`
3. **Bạn hoàn thành được bao nhiêu trong 5 nhiệm vụ (`tasks_completed`):** `1` đến `5`

### Phần B — Thang đo Khả dụng Chuẩn SUS (System Usability Scale — 10 câu, thang 1 = Hoàn toàn không đồng ý → 5 = Hoàn toàn đồng ý)
> *Chuẩn công nghiệp quốc tế (Brooke, 1996): điểm SUS trung bình **≥ 68** đạt mức Tốt, **≥ 80.3** đạt mức Xuất sắc (Top 10% sản phẩm).*

| Cột CSV | Nội dung câu hỏi trong Google Form |
| :---: | :--- |
| `sus_1` | Tôi nghĩ mình muốn sử dụng Harmony Auralis thường xuyên. |
| `sus_2` | Tôi thấy hệ thống này phức tạp một cách không cần thiết. *(câu đảo)* |
| `sus_3` | Tôi thấy Harmony Auralis dễ sử dụng. |
| `sus_4` | Tôi nghĩ mình cần có người hướng dẫn kỹ thuật mới dùng được sản phẩm này. *(câu đảo)* |
| `sus_5` | Tôi thấy các chức năng trong hệ thống (chuyển soạn, sửa nốt, tách lời, đàn 88 phím) được tích hợp liền mạch với nhau. |
| `sus_6` | Tôi thấy giao diện hoặc các bước xử lý còn nhiều điểm thiếu nhất quán. *(câu đảo)* |
| `sus_7` | Tôi nghĩ hầu hết mọi người sẽ học cách sử dụng hệ thống này rất nhanh. |
| `sus_8` | Tôi thấy việc thao tác trên hệ thống khá rườm rà. *(câu đảo)* |
| `sus_9` | Tôi cảm thấy tự tin khi sử dụng Harmony Auralis. |
| `sus_10` | Tôi phải học rất nhiều thứ mới có thể bắt đầu sử dụng được sản phẩm này. *(câu đảo)* |

### Phần C — Mức độ Sẵn sàng Giới thiệu & Trả tiền (NPS & WTP — 4 câu)
1. **`nps` (thang 0–10):** *"Khả năng bạn giới thiệu Harmony Auralis cho bạn bè học nhạc / đồng nghiệp là bao nhiêu?"*
   - `9–10`: Promoters · `7–8`: Passives · `0–6`: Detractors (`NPS = %Promoters − %Detractors`).
2. **`favorite_feature` (chọn nhiều):** Tính năng khiến bạn ấn tượng nhất? (`Chuyển soạn 4 trình độ & ngón tay` / `Chỉnh sửa nốt trực tiếp` / `Đàn Piano 88 phím & Chờ nốt` / `Tách lời Songscription đa ngôn ngữ` / `Xuất bản nhạc MusicXML tức thì` / `Chia sẻ link luyện tập`).
3. **`wtp_choice` (sẵn sàng trả tiền):** *"Nếu hết 100 credit miễn phí, bạn sẵn sàng chọn phương án nào?"*
   - `Nạp lẻ 49.000 đ (150 credit không hết hạn)`
   - `Gói Pro 149.000 đ/tháng`
   - `Gói Học viện 690.000 đ/tháng`
   - `Chỉ dùng bản Miễn phí`
4. **`wtp_max_vnd` (số tiền tối đa sẵn sàng trả mỗi tháng, VNĐ):** ví dụ `50000`, `100000`, `150000`, `200000`, `500000` *(dùng tính mức giá trung vị thực tế của thị trường)*.

### Phần D — Phản hồi Định tính (2 câu mở)
1. **`pain_point`:** *"Điểm nào khiến bạn khó chịu nhất hoặc chưa hài lòng khi dùng thử?"*
2. **`feature_request`:** *"Nếu thêm 1 tính năng duy nhất giúp bạn sẵn sàng trả tiền ngay, đó là gì?"*

---

## 4. Tự động Xuất Báo cáo Minh chứng Thực tế vào Báo cáo Đồ án

Sau khi kết thúc đợt Beta (ví dụ sau 7–10 ngày):
1. Tải kết quả Google Form dưới dạng CSV và lưu tại `docs/startup/beta-survey-responses.csv` (đặt tên cột hàng đầu tiên khớp bảng trên: `segment,sus_1,...,sus_10,nps,wtp_choice,wtp_max_vnd`).
2. Chạy script xuất báo cáo kết hợp **Dữ liệu hành vi DB thật + Kết quả SUS/NPS/WTP**:

```bash
# Chạy trong WSL (nếu DB nằm trong volume Docker studio_data):
docker compose -f music-deploy/docker-compose.yml --env-file music-deploy/.env cp studio:/data/projects/.usage.db /tmp/live_usage.db
docker compose -f music-deploy/docker-compose.yml --env-file music-deploy/.env cp accounts:/data/accounts/db.sqlite3 /tmp/live_accounts.db

python3 music-backend/scripts/export_beta_metrics.py \
  --usage-db /tmp/live_usage.db \
  --accounts-db /tmp/live_accounts.db \
  --survey-csv docs/startup/beta-survey-responses.csv \
  --out-md docs/startup/beta-telemetry-snapshot.md \
  --out-json docs/startup/beta-telemetry-snapshot.json
```

File `docs/startup/beta-telemetry-snapshot.md` được sinh ra sẽ chứa đầy đủ bảng số liệu đã ẩn danh email (tuân thủ quyền riêng tư), điểm SUS trung bình, NPS, tỷ lệ sẵn sàng trả tiền (WTP), tổng lượt xử lý GPU Modal L4, tổng chi phí COGS thực tế, số phiên luyện đàn `AI Piano Coach`, điểm luyện đàn trung bình và lượt xem link chia sẻ công khai — đưa thẳng vào chương **Kiểm chứng Thị trường & Đánh giá Thực nghiệm** của báo cáo tốt nghiệp!


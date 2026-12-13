# 05 · Dàn ý Pitch Deck (12 Slide), Kịch bản Demo 7 Phút & Bộ 10 Câu Phản biện Hội đồng

---

## 1. Dàn ý Pitch Deck Chuẩn 12 Slide (ĐATN Khởi nghiệp & Gọi vốn)

| Slide | Tiêu đề | Nội dung cốt lõi cần có trên slide (tối đa 3–5 ý ngắn + biểu đồ/ảnh thật) |
| :-: | :--- | :--- |
| **01** | **Cover — Harmony Auralis** | Logo + Tagline: *"Biến mọi giai điệu thành bản nhạc Piano vừa tay bạn — ngay trên trình duyệt."* + QR dẫn thẳng tới `https://harmony-auralis.site` để giám khảo quét thử. |
| **02** | **Nỗi đau (The Problem)** | 3 nút thắt: (1) Bản nhạc AI quá khó, thiếu số ngón tay theo cỡ tay, (2) Phải ghép 4–5 phần mềm rời rạc (~1 triệu đ/tháng), (3) Rào cản tiếng Anh, tách lời tiếng Việt yếu và thẻ Visa quốc tế. |
| **03** | **Giải pháp (The Solution)** | 1 hình chụp thực tế giao diện Workspace Harmony Auralis + sơ đồ khép kín 5 bước: Nhập nhạc → Chuyển soạn 4 trình độ & Ngón tay → Chỉnh nốt & Xuất MusicXML → Tách lời Songscription → Luyện đàn 88 phím Web MIDI. |
| **04** | **Trình diễn Sản phẩm (Live Demo)** | Chuyển sang trình duyệt chạy live `https://harmony-auralis.site` theo kịch bản 7 phút bên dưới. |
| **05** | **Độ sâu Kỹ thuật & Đóng góp Tự phát triển** | Bảng tách bạch mã nguồn: ~60,000+ dòng tự phát triển thực chất (Viterbi Auto-Fingering, Adaptive Difficulty 4 trình độ + Krumhansl–Schmuckler, PianoRollEditor không phá hủy, Songscription Qwen3-ASR + Whisper align + `pykakasi`, Serverless GPU Modal L4 + Cloudflare R2). |
| **06** | **Kiến trúc Hệ thống & DevOps Production** | Sơ đồ kiến trúc live: Cloudflare HTTPS/Tunnel → Nginx Expo SPA + Django Accounts + FastAPI Cover Studio → Cloudflare R2 + Modal L4 + PayOS v2 + Gmail SMTP; **208/208** automated tests, **GitHub Actions CI/CD** tự động đẩy GHCR & live smoke test. |
| **07** | **Pháp lý & Chiến lược IP (`COMMERCIAL_SAFE_MODE`)** | Minh bạch nguồn gốc nghiên cứu (`CC BY-NC`) vs. chế độ thương mại hợp pháp `COMMERCIAL_SAFE_MODE=True` chạy ngay được hôm nay (BYO MIDI/Audio + Qwen3-ASR Apache-2.0 + 4 trình độ/Fingering/Coach tự viết) + lộ trình thay thế model Audio→Piano (`P3-01`). |
| **08** | **So sánh Đối thủ & Lợi thế Cạnh tranh** | Biểu đồ định vị + bảng rút gọn từ `02-competitor-matrix.md` so với Klangio, Moises, Flowkey, Chordify, Simply Piano (chỉ Harmony Auralis gộp trọn 5 trụ cột + giá Việt Nam + PayOS VietQR). |
| **09** | **Mô hình Kinh doanh & Unit Economics** | 7 SKU thực tế (`49k` nạp lẻ, `149k` Pro, `690k` Học viện); COGS Modal L4 đo thực tế (~85 đ/cr), bậc thời lượng 4 phút chống âm margin, **Gross Margin 64%–81%**, **hòa vốn hạ tầng 24/7 chỉ với 3 gói Pro**. |
| **10** | **Kiểm chứng Thị trường (Beta Validation)** | Số liệu thật xuất từ `export_beta_metrics.py` (số người thử Beta, tổng phiên `practice_sessions`, điểm SUS, NPS, tỷ lệ WTP, trích dẫn 2–3 phản hồi thật từ người học & giảng viên Piano). |
| **11** | **Lộ trình Tài chính & Phát triển 24 Tháng** | Dự phóng MRR từ 3,5 triệu đ (Tháng 3) → 51,8 triệu đ (Tháng 12) → 245,7 triệu đ (Tháng 24); 3 cột mốc sản phẩm: PostgreSQL/Redis (`P2`), Model Audio→Piano thương mại riêng + B2B Lớp học + Mobile Native (`P3`). |
| **12** | **Đội ngũ & Lời kêu gọi (Ask / Closing)** | Giới thiệu tác giả/đội ngũ + QR Live Demo `https://harmony-auralis.site` + Cảm ơn Hội đồng. |

---

## 2. Kịch bản Demo Live 7 Phút & Phương án Dự phòng (Backup Plan)

### Trình tự Demo 7 Phút (trên `https://harmony-auralis.site`)
1. **Phút 0:00–0:45 — Trang chủ (`/`):** Giới thiệu nhanh hero tương tác, bấm thử 2–3 phím đàn ngay trên Landing Page, chuyển sang `/studio`.
2. **Phút 0:45–2:30 — Chuyển soạn 4 Trình độ & Số ngón tay Viterbi (`/p/<demo_project>`):**
   - Mở sẵn 1 dự án đã có bản phối (tránh phải đợi tách nốt GPU trực tiếp trước hội đồng!).
   - Bật tab **4 Trình độ & Ngón tay**: chuyển lần lượt **Nhập môn** (dịch giọng về Đô trưởng C, bỏ phím đen) → **Trung cấp** → **Biểu diễn** → **Đệm hát**; đổi cỡ bàn tay **Nhỏ ↔ Lớn** để hội đồng thấy số ngón tay `1–5` và điểm công thái học thay đổi tức thì theo thuật toán Viterbi.
   - Bấm xem bản nhạc 2 khuông **MusicXML** render ngay bằng Verovio.
3. **Phút 2:30–3:45 — Sửa nốt trực tiếp (`Piano & Takes`):**
   - Bật công tắc **Chỉnh sửa**, bấm **Tự động sửa lỗi 1 chạm**, vẽ thêm 1 nốt mới trên piano roll, nghe phát lại và lưu thành take mới không ghi đè bản gốc.
4. **Phút 3:45–5:00 — Đàn Piano 88 phím, Chờ nốt & Chia sẻ (`/piano`):**
   - Bấm **Mở trên đàn Piano**, bật chế độ **Chờ nốt**, chơi thử vài nốt bằng bàn phím máy tính (hoặc đàn MIDI nếu có) để thấy chấm điểm trực tiếp.
   - Bấm **Chia sẻ liên kết** → mở link `/piano?share=...` ở tab ẩn danh (không cần đăng nhập) cho thấy học viên nhận bài tập ngay trong 1 giây.
5. **Phút 5:00–6:00 — Songscription đa ngôn ngữ (`/songscription`):**
   - Mở sẵn 1 bài hát đã tách lời tiếng Việt hoặc song ngữ Việt–Anh/Nhật, bấm phát để thấy từng chữ chạy karaoke khớp thời gian + chuyển thử kênh `Vocal` / `Instrumental`.
6. **Phút 6:00–7:00 — Thanh toán PayOS VietQR, Hồ sơ & Quản trị (`/profile?tab=billing`, `/admin`):**
   - Mở tab **Gói & Nạp Credit**, bấm tạo 1 đơn **Gói nạp 150 Credit (49.000 đ)** cho hiện mã **VietQR PayOS thật** (và nếu muốn ấn tượng tối đa: quét thanh toán thử hoặc mở mail hóa đơn HTML đã gửi sẵn).
   - Chuyển nhanh sang `/admin` cho thấy biểu đồ **Unit Economics (Doanh thu vs. Chi phí GPU Modal L4)**, quản lý gói/ví và duyệt yêu cầu hoàn tiền (Refund).

### Backup Plan (Dự phòng Sự cố Hôm Bảo vệ)
- **Mất mạng hội trường / Cloudflare chậm:** Mở bản Docker chạy sẵn ngay trên máy (`http://localhost:8081` — giữ 1 file `.env.local` dự phòng hoặc luôn mở sẵn 2–3 dự án đã cache).
- **Modal GPU đang cold-start lâu (> 60s):** Luôn chuẩn bị sẵn **2 dự án hoàn chỉnh + 1 phiên Songscription hoàn chỉnh** trong tài khoản demo trước buổi bảo vệ — chỉ bấm chạy GPU mới khi hội đồng yêu cầu xem trực tiếp!
- **Quay sẵn 1 video màn hình Full HD (5 phút)** toàn bộ luồng bao gồm cả lúc quét mã QR PayOS cộng credit tự động + nhận email HTML để phát ngay nếu hội trường mất điện/mạng hoàn toàn.

---

## 3. Bộ 10 Câu hỏi Phản biện Hóc búa Nhất & Câu trả lời Có Dẫn chứng

### Câu 1: *"Các bạn kế thừa `tsumugi-piano-cover`, vậy phần nào thật sự là công sức của nhóm?"*
- **Trả lời:** Nhóm minh bạch hoàn toàn phần kế thừa MIT ở lõi sinh piano (`piano_ar/`, `piano_cover/`, `piano_perf2score/`, `piano_score/` — ~20,700 dòng). Tuy nhiên, **hơn 70% toàn bộ hệ thống (~60,000+ dòng)** là do nhóm tự thiết kế và phát triển mới hoàn toàn, bao gồm **4 khối thuật toán/hệ thống lõi**: (1) Thuật toán **Viterbi Auto-Fingering** theo cỡ bàn tay + **Adaptive Difficulty 4 trình độ** (`piano_fingering.py`, `adaptive_difficulty.py`), (2) **Smart MIDI Repair & PianoRollEditor** chỉnh/vẽ nốt trực quan (`midi_repair.py`), (3) **Songscription đa ngôn ngữ** dùng Qwen3-ASR + Whisper forced alignment + chuẩn hóa Kanji/dấu tiếng Việt (`music_asr_engine.py`, `lyrics_service.py`, `vocal_recovery.py`), và (4) Toàn bộ hạ tầng SaaS gồm **Django Accounts/RBAC**, **PayOS API v2 + Ví Credit theo thời lượng + Email HTML + Refund**, **Modal L4 Serverless GPU + Cloudflare R2**, giao diện **Expo Router + Đàn 88 phím Web MIDI**, và **CI/CD GitHub Actions**.

### Câu 2: *"Trọng số AI lõi đang là CC BY-NC 4.0 (cấm kinh doanh), làm sao startup này thu tiền hợp pháp?"*
- **Trả lời:** Nhóm không né tránh mà giải quyết ngay ở tầng kiến trúc bằng **`COMMERCIAL_SAFE_MODE=True`** (đã viết unit test kiểm chứng trong `test_commercial_safe_mode.py`). Khi chạy thương mại, hệ thống tự động khóa (`HTTP 403`) trọng số phi thương mại và tắt tải YouTube; toàn bộ sản phẩm thương mại vẫn hoạt động 100% hợp pháp cho người dùng & Học viện (tải MIDI/MusicXML hợp pháp, chỉnh nốt, chuyển 4 trình độ, đánh số ngón tay, xuất sheet, luyện đàn 88 phím và tách lời Qwen3-ASR Apache-2.0). Ở giai đoạn sau tốt nghiệp (`P3-01`), chỉ cần cắm checkpoint thương mại tự huấn luyện vào Pluggable Model Adapter mà không sửa kiến trúc.

### Câu 3: *"Thuật toán đánh số ngón tay Viterbi của các bạn khác gì với gán ngón ngẫu nhiên hay dùng LLM?"*
- **Trả lời:** LLM không nắm được giải phẫu khoảng cách phím trắng/phím đen trên bàn phím 88 phím và rất hay bịa số ngón không bấm được. Nhóm mô hình hóa bài toán thành **chuỗi Markov ẩn (HMM) giải bằng Quy hoạch động Viterbi** (`piano_fingering.py`): trạng thái là các tổ hợp ngón `(1..5)` tôn trọng thứ tự giải phẫu trên hợp âm đa thanh, hàm chi phí phạt nặng đặt ngón cái trên phím đen, tính toán bước vắt ngón (`thumb-under`), và co giãn ngưỡng tầm với theo **3 cỡ bàn tay** (`small` / `medium` / `large`). Toàn bộ có **11 unit test kiểm chứng tự động** trong `test_adaptive_difficulty_and_fingering.py`.

### Câu 4: *"Nếu người dùng tải bài hòa nhạc dài 20 phút, hệ thống có bị lỗ tiền GPU Modal không?"*
- **Trả lời:** Không. Nhóm đã triển khai **định giá Credit theo bậc thời lượng 4 phút (`P1-02`)** trong `usage_store.py` (tự đo độ dài file bằng `symusic` / `soundfile` / `ffprobe` ở backend và ước tính trước ở trình duyệt). Bài 20 phút được tính bậc `5x` → doanh thu tăng tỷ lệ thuận với thời gian GPU, giữ vững biên lợi nhuận gộp **64%–81%** ở mọi độ dài bài hát.

### Câu 5: *"Làm sao tránh việc người dùng nạp gói Pro một lần rồi nạp thêm gói lẻ bị mất quyền lợi, hoặc nạp nhầm muốn hoàn tiền?"*
- **Trả lời:** Hệ thống tách biệt tuyệt đối **Gói dịch vụ (`item_kind='plan'`)** và **Nạp lẻ Credit (`item_kind='pack'`)** trong cơ sở dữ liệu: mua gói Pro/Học viện mở khóa `plan_expires_at` + quyền lợi (`PLAN_ENTITLEMENTS`: hàng đợi ưu tiên `PriorityQueue`, dung lượng 2 GB/10 GB, tạo hàng loạt 4 trình độ), hết hạn tự hạ về Free nhưng **bảo toàn 100% số credit còn dư**; mua nạp lẻ chỉ cộng credit vĩnh viễn và không làm đổi gói. Khi người dùng nạp nhầm, có luồng **Refund 2 chiều**: người dùng gửi yêu cầu trong Hồ sơ, Admin kiểm tra số dư ví/duyệt hoàn tiền, hệ thống tự động thu hồi đúng credit, hoàn trả trạng thái gói và gửi email thông báo HTML.

### Câu 6: *"Hệ thống hiện tại dùng 2 backend Python (Django + FastAPI) và SQLite — nếu 500 người dùng cùng lúc có sập không?"*
- **Trả lời:** Việc tách Django (Accounts/OTP/RBAC) và FastAPI (AI Gateway/Async Audio) giúp cô lập hoàn toàn miền xác thực khỏi tải nặng xử lý âm thanh, đồng thời đã đóng gói 1 lệnh bằng Docker Compose (`music-deploy/`) và đẩy GPU nặng ra **Modal Serverless L4 tự co giãn (auto-scaling)**. Nhóm nhận thức rõ SQLite + hàng đợi RAM chỉ phù hợp giai đoạn MVP/Beta (< 100 người đồng thời), nên đã chuẩn bị sẵn biến kết nối PostgreSQL trong Django (`DB_NAME`, `DB_HOST`) và đặt mục tiêu nâng cấp hợp nhất PostgreSQL + Redis worker ngay ở Pha mở rộng `P2-02`.

### Câu 7: *"Điểm hòa vốn là bao nhiêu? Vì sao chọn PayOS thay vì Stripe hay VNPay?"*
- **Trả lời:** Với kiến trúc Serverless GPU + Cloudflare Free + VPS 4 GB RAM (~300.000 đ/tháng định phí), **chỉ cần 3 khách Pro (149k/tháng) hoặc 1 gói Học viện (690k/tháng) là hòa vốn hạ tầng 24/7**. Nhóm chọn **PayOS (VietQR)** cho giai đoạn Việt Nam vì hỗ trợ cả cá nhân/startup chưa cần giấy phép doanh nghiệp cồng kềnh, 0 đồng phí duy trì, quét QR mọi ngân hàng Việt Nam tự động nhận Webhook xác nhận trong 2–3 giây; khi mở rộng quốc tế sẽ cắm thêm Stripe song song vào cùng bảng `payment_orders`.

### Câu 8: *"Tại sao người dùng không dùng Flowkey hay Klangio mà lại chọn Harmony Auralis?"*
- **Trả lời:** Flowkey khóa chặt trong thư viện có sẵn và tốn ~500k–765k đ/tháng; Klangio chỉ tách nốt thô (~380k–760k đ/tháng), không rút gọn trình độ, không đánh số ngón theo cỡ tay và không có phòng tập 88 phím. Harmony Auralis giải đúng khoảng trống: đưa **bất kỳ bài hát nào** vào, tự chuyển về trình độ vừa tay kèm số ngón, sửa nốt trực tiếp, tách lời Việt/Anh/Nhật và luyện tập ngay trên 1 trình duyệt với mức giá chỉ từ **49k nạp lẻ / 149k Pro**.

### Câu 9: *"Nếu người dùng bị lỗi mạng khi GPU đang chạy hoặc bấm hủy giữa chừng thì có bị mất tiền oan không?"*
- **Trả lời:** Không. Hệ thống áp dụng cơ chế **tạm giữ & hoàn credit tự động (atomic hold & auto-refund)**: nếu job thất bại hoặc người dùng bấm hủy, toàn bộ credit của lượt đó được hoàn trả tự động về ví và ghi nhật ký minh bạch trong `wallet_transactions`.

### Câu 10: *"Quy trình kiểm thử và đảm bảo chất lượng phần mềm của nhóm như thế nào?"*
- **Trả lời:** Toàn dự án duy trì **208 bài kiểm thử tự động** (`178` Cover Studio Python unittest + `12` Django tests + `18` Node frontend tests), kiểm tra tự động độ tương phản màu WCAG (`53/53` cặp màu đạt `>= 4.60:1`, 0 màu viết cứng), TypeScript strict, ESLint và chạy **GitHub Actions CI + CD** tự động build/push 3 Docker image lên GHCR kèm live HTTPS smoke test sau mỗi commit lên `main`.


# 01 · Lean Canvas & Chiến lược Khởi nghiệp — Harmony Auralis

## 1. Tóm tắt Lean Canvas (1 Trang)

| Khối | Nội dung cốt lõi của Harmony Auralis |
| :--- | :--- |
| **1. Vấn đề (Problem)** | 1. **Bản nhạc AI sinh ra quá khó hoặc thiếu tính chơi được:** Các công cụ tách nốt hiện tại xuất MIDI dày đặc nốt rác, giọng nhiều phím đen (Ab, F#...), không phân trình độ và không có số ngón tay (1–5) theo cỡ bàn tay.<br>2. **Quy trình bị đứt gãy qua 4–5 phần mềm rời rạc:** Người học/người cover phải dùng riêng app tách nốt, DAW sửa nốt, MuseScore in bản nhạc, app tách lời karaoke và app luyện đàn — tốn 40–60 USD/tháng tổng cộng.<br>3. **Rào cản ngôn ngữ & thanh toán tại Việt Nam:** Công cụ quốc tế chỉ nhận thẻ Visa/Mastercard bằng USD (15–30 USD/tháng), giao diện tiếng Anh và tách lời tiếng Việt/song ngữ Việt–Anh–Nhật còn rất yếu. |
| **2. Phân khúc Khách hàng (Customer Segments)** | - **B2C Nhóm 1 (Early Adopters):** Người tự học Piano bán chuyên, sinh viên, người chơi cover nhạc trẻ/Anime/Ballad (16–35 tuổi tại Việt Nam & Đông Nam Á).<br>- **B2C Nhóm 2:** Ca sĩ độc lập, người làm nội dung nhạc cover/karaoke cần vừa tách lời chính xác đa ngôn ngữ (Việt/Anh/Nhật) vừa có bản đệm piano.<br>- **B2B (Động lực doanh thu bền vững):** Giảng viên Piano tự do và Trung tâm/Học viện âm nhạc nhỏ (10–200 học viên) cần soạn học liệu đa trình độ theo bài học viên yêu thích và giao bài chấm điểm tự động. |
| **3. Tuyên bố Giá trị Độc nhất (UVP)** | **"Từ một bản nhạc bất kỳ đến bản phối vừa tay bạn — sửa nốt, tách lời đa ngôn ngữ, in sheet và luyện tập chấm điểm 88 phím ngay trên một trình duyệt duy nhất."** |
| **4. Giải pháp (Solution)** | Nền tảng Web/Mobile khép kín gồm 5 trụ cột chạy liền mạch:<br>1. **Chuyển soạn 4 trình độ thích ứng** (*Nhập môn / Trung cấp / Biểu diễn / Đệm hát*) + **Tự động gợi ý số ngón tay 1–5 (Viterbi)** theo cỡ bàn tay (*Nhỏ / Vừa / Lớn*).<br>2. **Trình chỉnh sửa nốt MIDI trực tiếp** (tự sửa lỗi nốt rác 1 chạm, thêm/kéo/xóa nốt trực quan).<br>3. **Songscription đa ngôn ngữ** (Qwen3-ASR + Whisper forced alignment, giữ chuẩn dấu tiếng Việt, Kanji/Kana Nhật và ad-lib/song ngữ).<br>4. **Đàn Piano 88 phím & AI Piano Coach** (chế độ Chờ nốt, kết nối đàn điện Web MIDI, chấm điểm cao độ & nhịp độ, xuất MusicXML 2 khuông tức thì).<br>5. **Thanh toán tự phục vụ VietQR PayOS + Ví Credit theo thời lượng** với cơ chế hoàn tiền tự động khi job lỗi. |
| **5. Kênh tiếp cận (Channels)** | - **Organic Content / Viral Share Loop:** Tính năng chia sẻ công khai `/piano?share=<token>` cho phép người chơi và giáo viên gửi link luyện tập miễn phí có gắn thương hiệu Harmony Auralis.<br>- **Cộng đồng tự học Piano & Cover:** Nhóm Facebook/Discord/TikTok tự học Piano, Anime Piano, đệm hát Việt Nam.<br>- **B2B Direct Outreach:** Liên hệ trực tiếp 20–50 giáo viên Piano và trung tâm âm nhạc tại TP.HCM / Hà Nội / Đà Nẵng tặng gói dùng thử Học viện 14 ngày. |
| **6. Dòng Doanh thu (Revenue Streams)** | Mô hình lai **Freemium Subscription + Pay-as-you-go Credit Packs** (thanh toán VNĐ qua VietQR PayOS):<br>- **Gói Pro Studio:** `149.000 đ/tháng` hoặc `1.428.000 đ/năm` (500 credit/tháng, ưu tiên hàng đợi, 2 GB lưu trữ, không giới hạn chia sẻ & Songscription).<br>- **Gói Học viện (B2B):** `690.000 đ/tháng` hoặc `6.600.000 đ/năm` (3.000 credit/tháng, 10 GB, tạo trọn bộ 4 trình độ chỉ 1 bấm, giấy phép giảng dạy thương mại).<br>- **Gói nạp lẻ Credit (không hết hạn):** `49.000 đ` (150 cr) · `119.000 đ` (400 cr) · `299.000 đ` (1.200 cr). |
| **7. Cấu trúc Chi phí (Cost Structure)** | - **Biến phí (COGS):** GPU Serverless **Modal NVIDIA L4** (`\$0.80/giờ` ≈ `5,67 đ/giây`), phí cổng thanh toán PayOS (thấp/0% cố định), chi phí vượt hạn mức lưu trữ R2.<br>- **Định phí:** VPS Backend (`~200k–250k đ/tháng`), tên miền (`~25k–77k đ/tháng`), Cloudflare Workers/Tunnel/DNS/SSL/R2 gói Free (`0 đ`), Marketing/CSKH giai đoạn tăng trưởng. |
| **8. Chỉ số Cốt lõi (Key Metrics)** | - **Activation Rate:** % người đăng ký tạo xong ít nhất 1 dự án hoặc mở đàn luyện tập trong 24h đầu.<br>- **Practice Retention:** Số phiên `practice_sessions` và điểm tiến bộ trung bình/người dùng/tuần.<br>- **Conversion Rate:** % tài khoản Free chuyển sang nạp Credit Pack hoặc gói Pro/Academy.<br>- **Gross Margin / Credit:** Doanh thu thực nhận trên mỗi credit trừ COGS GPU thực tế (`gpu_usage_logs`).<br>- **Viral K-factor:** Lượt mở link chia sẻ công khai (`public_shares.views`) tạo ra đăng ký mới. |
| **9. Lợi thế Không công bằng (Unfair Advantage)** | 1. **Thuật toán âm nhạc công thái học tự phát triển:** Viterbi Auto-Fingering tính đến cỡ bàn tay thật + Krumhansl–Schmuckler key detection + rút gọn hợp âm theo trình độ mà không phải gọi API trả phí ngoài.<br>2. **Songscription tối ưu đặc thù cho tiếng Việt & song ngữ Á–Âu** (chuẩn hóa dấu thanh, đối chiếu Kanji–Hiragana qua `pykakasi`, không cắt đứt điệp khúc/ad-lib).<br>3. **Bản địa hóa sâu tại Việt Nam:** 100% Tiếng Việt chuẩn, thanh toán VietQR PayOS tự động cộng credit 2–3 giây, mức giá chỉ bằng **1/3 đến 1/5** các đối thủ quốc tế. |

---

## 2. Chiến lược Pháp lý & Bản quyền (IP Strategy — 2 Giai đoạn)

Đây là điểm mà các nhà đầu tư và Hội đồng đánh giá rất kỹ đối với startup AI âm nhạc. Harmony Auralis thiết kế kiến trúc tuân thủ ngay trong mã nguồn:

1. **Giai đoạn hiện tại (Commercial-Safe Ready ngay ngày đầu):**
   - Bật cờ `COMMERCIAL_SAFE_MODE=True` ở môi trường kinh doanh thương mại: backend tự động khóa (`HTTP 403`) toàn bộ trọng số mang giấy phép phi thương mại (`CC BY-NC 4.0`) và khóa tính năng tải từ YouTube (`ALLOW_YOUTUBE_IMPORT=False`).
   - Toàn bộ chuỗi giá trị thương mại cốt lõi vẫn chạy **100% hợp pháp**:
     - Người dùng & Học viện tải lên tệp **MIDI / MusicXML hợp pháp** (hoặc bản thu thuộc quyền sở hữu của họ).
     - Chỉnh sửa nốt trực quan (`PianoRollEditor`, tự phát triển), chuyển soạn **4 trình độ thích ứng** (`adaptive_difficulty.py`, tự phát triển), đánh **số ngón tay Viterbi** (`piano_fingering.py`, tự phát triển), xuất bản nhạc MusicXML tức thì (`symusic` MIT + `Verovio` LGPL), luyện tập chấm điểm trên **Đàn 88 phím Web MIDI**, và tách lời **Songscription** bằng **Qwen3-ASR (Apache-2.0)**.
   - Chế độ nghiên cứu (`COMMERCIAL_SAFE_MODE=False`) được gắn nhãn minh bạch *"Bản thử nghiệm"* trên giao diện, chỉ phục vụ kiểm chứng học thuật.
2. **Giai đoạn mở rộng sau tốt nghiệp (`P3-01`):**
   - Cắm mô hình Audio→Piano thương mại vào kiến trúc **Pluggable Model Adapter** (`COMMERCIAL_APPROVED_MODELS`) bằng cách fine-tune trên bộ dữ liệu bản quyền mở thương mại (như MAESTRO + bản thu hợp tác giáo viên) hoặc kết hợp Spotify Basic Pitch (`Apache-2.0`) với bộ chuyển soạn Piano riêng của nhóm.

---

## 3. Lộ trình Đưa Sản phẩm ra Thị trường (Go-To-Market 3 Pha)

- **Pha 1 — Closed Beta & Kiểm chứng (Tháng 1–2, hiện tại):**
  - Vận hành live tại `https://harmony-auralis.site`, mời **15–30 người dùng thật** (người tự học, ca sĩ cover, 3–5 giảng viên Piano) hoàn thành kịch bản 15 phút + khảo sát SUS/NPS.
  - Tinh chỉnh mô hình giá và bổ sung bài mẫu Public Domain (`P1-03`) để giảm ma sát lần đầu xuống < 10 giây.
- **Pha 2 — Soft Launch Việt Nam (Tháng 3–6):**
  - Chuyển backend sang VPS 24/7 + PostgreSQL (`P2-02`), chạy chiến dịch nội dung ngắn (TikTok/YouTube Shorts so sánh bản gốc vs. 4 trình độ + ngón tay chơi thực tế trên đàn điện).
  - Mục tiêu: **500–1.000 tài khoản đăng ký**, **40–60 khách trả phí**, **3–5 trung tâm/giảng viên dùng gói Học viện**.
- **Pha 3 — Mở rộng B2B Học viện & Đông Nam Á (Tháng 7–24):**
  - Ra mắt mô-đun Quản lý Lớp học (`P3-02`), phát hành app Mobile Native iOS/Android (`P3-03`) hỗ trợ USB/Bluetooth MIDI trên iPad, và mở thanh toán quốc tế Stripe cho thị trường Nhật Bản / Đông Nam Á / toàn cầu.


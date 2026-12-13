# 03 · Phân tích Unit Economics & Kế hoạch Tài chính (12–24 Tháng)

> **Minh bạch nguồn số liệu:** Toàn bộ đơn giá bán (7 SKU), công thức tính credit theo bậc thời lượng 4 phút và đơn giá GPU Modal L4 (`\$0.80/giờ`) trong tài liệu này khớp **100%** với mã nguồn đang vận hành tại [usage_store.py](file:///d:/APP/NodeJS/harmony/music-backend/apps/cover_studio/usage_store.py).

---

## 1. Cấu trúc Đơn giá & Chi phí GPU Thực tế (COGS)

### 1.1. Đơn giá hạ tầng GPU Serverless (Modal NVIDIA L4)
- **Đơn giá Modal L4:** `\$0.80 / giờ` = `\$0.0002222 / giây` ≈ **`5,67 đ / giây`** (tỷ giá quy đổi trong hệ thống: `25.500 đ / USD`).
- **Định mức Credit theo thời lượng (`P1-02`):** Mỗi bậc dài **4 phút (`240s`)** cộng thêm `1x`, trần tối đa `10x` (`40 phút`). Nhờ đó, **chi phí GPU không bao giờ vượt doanh thu** kể cả khi người dùng tải bài dài 15–20 phút.

| Tác vụ | Chi phí Credit (bài ≤ 4 phút) | Thời gian GPU L4 (Warm) | COGS GPU Warm | COGS / 1 Credit (Warm) | COGS kể cả Cold-Start (~30–60s) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Tách nốt âm thanh (`transcribe`)** | 5 credit | 30–45 giây | ~255 đ | **~51 đ / cr** | ~154 đ / cr *(đo thực tế 2p16s = 771 đ)* |
| **Phối Piano AI (`generate`, 1 bản)** | 2 credit | 20–35 giây | ~198 đ | **~99 đ / cr** | ~166 đ / cr *(đo thực tế 58,6s = 332 đ)* |
| **Tách lời (`songscription`)** | 4 credit | 45–75 giây | ~425 đ | **~106 đ / cr** | ~148 đ / cr |
| **Tách lại 1 dòng (`retranscribe`)** | 2 credit | 6–12 giây | ~68 đ | **~34 đ / cr** | ~95 đ / cr |
| **Chỉnh sửa MIDI, 4 Trình độ, Viterbi Fingering, Xuất MusicXML, Đàn 88 phím** | **0 credit (Miễn phí)** | 0 giây GPU *(chạy CPU nhẹ)* | **0 đ** | **0 đ** | **0 đ** |

- **COGS GPU trung bình gia quyền thực tế:** **`~85 đ / credit`** (trạng thái warm bình thường) và **`~150 đ / credit`** (kịch bản xấu nhất — 100% job đều dính cold-start GPU).

---

## 2. Phân tích Biên Lợi nhuận Gộp (Gross Margin) trên 7 SKU Thực tế

| SKU | Loại | Giá bán (VNĐ) | Credit cấp | Doanh thu / Credit | COGS ước tính (Warm 85đ/cr) | **Biên lợi nhuận gộp (100% dùng hết)** | **Biên thực tế (Tiêu thụ ~65% gói tháng)** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `pack_starter` | Nạp lẻ | 49.000 đ | 150 | **327 đ** | 12.750 đ | **74,0%** | **74,0%** *(không hết hạn)* |
| `pack_standard` | Nạp lẻ | 119.000 đ | 400 | **298 đ** | 34.000 đ | **71,4%** | **71,4%** *(không hết hạn)* |
| `pack_studio` | Nạp lẻ | 299.000 đ | 1.200 | **249 đ** | 102.000 đ | **65,9%** | **65,9%** *(không hết hạn)* |
| `pro_monthly` | Gói tháng | 149.000 đ | 500 | **298 đ** | 42.500 đ | **71,5%** | **81,5%** *(COGS ~27.625 đ)* |
| `pro_yearly` | Gói năm | 1.428.000 đ | 6.000 | **238 đ** | 510.000 đ | **64,3%** | **76,8%** *(COGS ~331.500 đ)* |
| `academy_monthly` | Gói tháng B2B | 690.000 đ | 3.000 | **230 đ** | 255.000 đ | **63,0%** | **76,0%** *(COGS ~165.750 đ)* |
| `academy_yearly` | Gói năm B2B | 6.600.000 đ | 36.000 | **183 đ** | 3.060.000 đ | **53,6%** | **69,9%** *(COGS ~1.989.000 đ)* |

> **Nhận xét quan trọng cho Nhà đầu tư / Hội đồng:**
> - **Mọi SKU đều có biên lợi nhuận gộp từ 53,6% đến 81,5%** — chuẩn biên lợi nhuận của mô hình SaaS ứng dụng AI (AI SaaS benchmark: 60%–75%).
> - **Không thể xảy ra rủi ro âm biên trên bài dài:** Một bài hòa nhạc 16 phút (bậc 4x) thu `20 credit` tách nốt (~`5.960 đ` theo gói Pro), trong khi GPU Modal L4 chạy khoảng 160 giây chỉ tốn `~907 đ` → vẫn lãi gộp **> 84%**.
> - **Chi phí 100 credit miễn phí cho tài khoản mới (CAC sản phẩm):** Nếu 1 người dùng Free tiêu trung bình 25–40 credit dùng thử → chi phí hạ tầng chỉ tốn **~2.100–3.400 đ / tài khoản đăng ký mới** (~0,10 USD), cực thấp so với chi phí quảng cáo!

---

## 3. Chi phí Cố định (Fixed OpEx) & Điểm Hòa vốn (Break-even)

### 3.1. Chi phí hạ tầng cố định hàng tháng (Production 24/7)
| Hạng mục hạ tầng | Giai đoạn Beta (Hiện tại) | Giai đoạn Soft Launch (Tháng 1–6) | Giai đoạn Tăng trưởng (Tháng 7–24) |
| :--- | :---: | :---: | :---: |
| Tên miền (`harmony-auralis.site` / `.com`) | 2.250 đ/tháng *(27k/năm đầu)* | 77.000 đ/tháng *(dự phòng gia hạn)* | 77.000 đ/tháng |
| Cloudflare (DNS, CDN, SSL, Tunnel, Workers) | **0 đ** (Free) | **0 đ** (Free) | **0 đ** (Free) |
| Cloudflare R2 Storage (0 đ egress) | **0 đ** (≤ 10 GB) | **0 đ** (≤ 10 GB) | ~150.000 đ/tháng (~400 GB) |
| VPS Backend Docker (`accounts` + `studio`) | **0 đ** *(WSL + Tunnel)* | **220.000 đ/tháng** *(VPS 4 GB RAM)* | **650.000 đ/tháng** *(VPS 8 GB + DB)* |
| Cổng thanh toán PayOS (VietQR) | **0 đ** định phí | **0 đ** định phí | **0 đ** định phí |
| **Tổng định phí hạ tầng / tháng** | **~2.250 đ** | **~297.000 đ (~12 USD)** | **~877.000 đ (~34 USD)** |

### 3.2. Phân tích Điểm Hòa vốn (Break-even Analysis)
- **Mức 1 — Hòa vốn Hạ tầng 24/7 (~300.000 đ/tháng):**
  - Với lợi nhuận gộp bình quân `~115.000 đ / thuê bao Pro/tháng`: chỉ cần **3 khách hàng Pro** (hoặc **1 gói Học viện**) là hệ thống tự nuôi sống hạ tầng 24/7!
- **Mức 2 — Hòa vốn Vận hành Startup tinh gọn (~6.000.000 đ/tháng gồm hạ tầng + marketing nội dung + hỗ trợ):**
  - Chỉ cần **~52 thuê bao Pro** (hoặc tổ hợp **30 Pro + 5 Học viện** — tổng doanh thu ~7,92 triệu đ/tháng, lãi gộp ~6,05 triệu đ/tháng) là đạt điểm hòa vốn vận hành.

---

## 4. Dự phóng Tài chính 24 Tháng (Kịch bản Khả thi — Bảo thủ)

Giả định tỷ lệ chuyển đổi thận trọng (Free → Trả phí = **5%–7%**, Churn hàng tháng gói B2C = **8%**, gói B2B Học viện = **3%**, doanh thu nạp lẻ bổ sung = **20%** doanh thu subscription):

| Chỉ tiêu | Tháng 3 (Soft Launch) | Tháng 6 | Tháng 12 (Hết Năm 1) | Tháng 18 | Tháng 24 (Hết Năm 2) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Tổng tài khoản đăng ký tích lũy | 300 | 1.200 | 4.500 | 10.000 | 20.000 |
| Thuê bao **Pro** đang hoạt động (`149k`) | 15 | 60 | 220 | 520 | 1.050 |
| Thuê bao **Học viện** hoạt động (`690k`) | 1 | 4 | 15 | 35 | 70 |
| Doanh thu Subscription (MRR) | 2,93 triệu đ | 11,70 triệu đ | 43,13 triệu đ | 101,63 triệu đ | 204,75 triệu đ |
| Doanh thu Nạp lẻ Credit Packs (~20%) | 0,59 triệu đ | 2,34 triệu đ | 8,63 triệu đ | 20,33 triệu đ | 40,95 triệu đ |
| **Tổng Doanh thu Tháng** | **3,52 triệu đ** | **14,04 triệu đ** | **51,76 triệu đ** | **121,96 triệu đ** | **245,70 triệu đ** |
| COGS GPU Modal L4 + Free trial (~25%) | -0,88 triệu đ | -3,51 triệu đ | -12,94 triệu đ | -30,49 triệu đ | -61,43 triệu đ |
| **Lợi nhuận Gộp (Gross Profit ~75%)** | **2,64 triệu đ** | **10,53 triệu đ** | **38,82 triệu đ** | **91,47 triệu đ** | **184,27 triệu đ** |
| Chi phí Hạ tầng + Marketing + Vận hành | -1,50 triệu đ | -6,00 triệu đ | -22,00 triệu đ | -50,00 triệu đ | -95,00 triệu đ |
| **Dòng tiền Ròng Tháng (EBITDA)** | **+1,14 triệu đ** | **+4,53 triệu đ** | **+16,82 triệu đ** | **+41,47 triệu đ** | **+89,27 triệu đ** |

### Các chỉ số SaaS mục tiêu (Unit Metrics):
- **ARPU khách trả phí (tháng 12):** `~220.000 đ / tháng` (~8,6 USD).
- **LTV trung bình (chu kỳ giữ chân 10 tháng, biên gộp 75%):** `~1.650.000 đ / khách hàng`.
- **CAC mục tiêu (Organic + TikTok/YouTube + Share viral link):** `< 250.000 đ / khách hàng trả phí` → **Tỷ lệ `LTV / CAC ≈ 6,6x`** (vượt chuẩn lành mạnh `>= 3x`).
- **Thời gian hoàn vốn CAC (Payback Period):** `< 2 tháng`.


# Hồ sơ Khởi nghiệp Đổi mới Sáng tạo — Harmony Auralis

> **Sản phẩm live:** `https://harmony-auralis.site` (`api.harmony-auralis.site` · `auth.harmony-auralis.site`)  
> **Định vị:** Phòng thu Piano thông minh & Chuyển soạn Bản nhạc thích ứng trình độ (All-in-One AI Piano Studio) tích hợp thanh toán nội địa VietQR PayOS và luồng thương mại hợp pháp `COMMERCIAL_SAFE_MODE`.

Thư mục `docs/startup/` tập hợp đầy đủ bộ tài liệu bảo vệ **Đồ án Tốt nghiệp CNTT/AI định hướng Khởi nghiệp Đổi mới Sáng tạo**, với toàn bộ số liệu định giá, chi phí GPU và cấu trúc tính năng trích xuất trực tiếp từ mã nguồn đang chạy thực tế (`music-backend/apps/cover_studio/usage_store.py`).

---

## Mục lục Hồ sơ

| # | Tài liệu | Nội dung cốt lõi |
| :-: | :--- | :--- |
| 1 | [01-lean-canvas.md](./01-lean-canvas.md) | **Lean Canvas** 9 khối, phân khúc khách hàng B2C/B2B, lộ trình Go-To-Market và chiến lược tuân thủ bản quyền IP 2 giai đoạn. |
| 2 | [02-competitor-matrix.md](./02-competitor-matrix.md) | **Ma trận So sánh Đối thủ** chi tiết với 5 nền tảng quốc tế (Moises AI, Chordify, Flowkey, Klangio/Piano2Notes, Simply Piano) theo 12 tiêu chí kỹ thuật & giá. |
| 3 | [03-unit-economics-and-financials.md](./03-unit-economics-and-financials.md) | **Unit Economics & Dự phóng Tài chính 12–24 tháng**: biên lợi nhuận gộp từng SKU (7 gói thực tế), phân tích bậc thời lượng bảo vệ margin, điểm hòa vốn và kịch bản dòng tiền. |
| 4 | [04-beta-validation-kit.md](./04-beta-validation-kit.md) | **Bộ công cụ Kiểm chứng Thị trường Beta (15–30 người dùng thật)**: kế hoạch tuyển mẫu 3 nhóm, kịch bản trải nghiệm 15 phút, bộ câu hỏi chuẩn SUS + NPS + WTP (Van Westendorp) và hướng dẫn xuất số liệu từ DB thật. |
| 5 | [05-pitch-deck-and-defense-qa.md](./05-pitch-deck-and-defense-qa.md) | **Dàn ý Pitch Deck 12 Slide**, kịch bản Demo Live 7 phút (kèm Backup Plan dự phòng sự cố) và 10 câu hỏi phản biện hóc búa nhất của Hội đồng cùng câu trả lời có dẫn chứng. |

---

## Xuất báo cáo Số liệu Thử nghiệm Thực tế (Từ DB thật)

Hệ thống không dùng số liệu giả lập. Sau khi mời người dùng thử nghiệm trên `https://harmony-auralis.site`, chạy lệnh sau để tự động tổng hợp dữ liệu thật từ `.usage.db` (`user_wallets`, `gpu_usage_logs`, `practice_sessions`, `public_shares`, `payment_orders`) và file CSV khảo sát Google Form (nếu có):

```bash
# Chạy trực tiếp trên Docker WSL / VPS:
docker compose -f music-deploy/docker-compose.yml --env-file music-deploy/.env exec -T studio \
  python /app/music-backend/scripts/export_beta_metrics.py --usage-db /data/projects/.usage.db

# Hoặc chạy cục bộ kèm file CSV kết quả khảo sát SUS/NPS từ Google Form:
python music-backend/scripts/export_beta_metrics.py \
  --usage-db /path/to/.usage.db \
  --survey-csv docs/startup/beta-survey-responses.csv \
  --out-md docs/startup/beta-telemetry-snapshot.md \
  --out-json docs/startup/beta-telemetry-snapshot.json
```


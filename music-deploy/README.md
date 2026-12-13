# Harmony Auralis — `music-deploy` (Docker & Cloud Deployment)

Thư mục `music-deploy/` nằm ngang hàng với `music-backend/` và `music-frontend/`, gom toàn bộ cấu hình đóng gói container và triển khai production cho hệ thống 3 dịch vụ:

| Dịch vụ | Dockerfile | Cổng mặc định | Kiểm tra sức khỏe | Vai trò |
| :--- | :--- | :---: | :--- | :--- |
| **`accounts`** | `music-deploy/Dockerfile.accounts` | `:8000` | `GET /healthz` | Django Accounts, OTP, JWT, RBAC (chạy qua `gunicorn`) |
| **`studio`** | `music-deploy/Dockerfile.studio` | `:8100` | `GET /healthz` | FastAPI Cover Studio, Inline MIDI Editor, 4 Trình độ & Viterbi Fingering, R2 Storage, Modal L4 Offloading |
| **`frontend`** | `music-deploy/Dockerfile.frontend` | `:8081` → `:80` | `GET /healthz` | Expo Router Web static export phục vụ bởi Nginx (`nginx.conf`, hỗ trợ SPA `/landing`, `/piano`, `/p/*`...) |

---

## 1. Chạy toàn hệ thống bằng 1 lệnh (`docker compose`)

> Nếu máy cá nhân chưa cài Docker, GitHub Actions (`.github/workflows/ci.yml`) vẫn tự động kiểm chứng `docker compose config` và `docker build` cho cả 3 ảnh mỗi lần bạn push lên GitHub.

```powershell
# 1. Tạo tệp biến môi trường triển khai
copy music-deploy\.env.deploy.example music-deploy\.env

# 2. Mở music-deploy\.env và thay SECRET_KEY bằng chuỗi ngẫu nhiên dài >= 32 ký tự
#    (Tùy chọn bật COMMERCIAL_SAFE_MODE=True, USE_MODAL_GPU=True, hoặc S3/R2)

# 3. Khởi chạy toàn bộ 3 dịch vụ
docker compose -f music-deploy/docker-compose.yml --env-file music-deploy/.env up --build -d
```

Sau khi chạy xong:
- **Trang đích Marketing:** `http://localhost:8081/landing`
- **Ứng dụng Studio:** `http://localhost:8081`
- **Healthchecks:**
  - `http://localhost:8000/healthz` (Accounts + DB check)
  - `http://localhost:8100/healthz` (Cover Studio + Compute/Compliance status)
  - `http://localhost:8081/healthz` (Frontend Nginx)

Tạo tài khoản Quản trị viên (Admin) trong container:

```powershell
docker compose -f music-deploy/docker-compose.yml exec accounts python manage.py create_account_admin admin@harmonyauralis.vn
```

Dừng hệ thống (giữ nguyên dữ liệu volume `accounts_data` và `studio_data`):

```powershell
docker compose -f music-deploy/docker-compose.yml down
```

---

## 2. Lưu ý triển khai Cloud (Railway / Render / VPS — chuẩn bị cho `P0-06`)

1. **Tách nhẹ GPU:** `Dockerfile.studio` cài PyTorch bản CPU (`requirements-studio-cloud.txt`) để dung lượng ảnh nhẹ và khởi động nhanh; các tác vụ AI nặng chạy trên **Modal NVIDIA L4** (`USE_MODAL_GPU=True`, `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`).
2. **Bảo mật bắt buộc khi lên mạng:** Đặt `ENVIRONMENT=production`, `DEBUG=False`, `SECRET_KEY` ngẫu nhiên mạnh (`>= 32` ký tự, dùng chung giữa `accounts` và `studio`), và đặt `CORS_ALLOWED_ORIGINS` đúng domain HTTPS frontend của bạn.
3. **Chế độ Commercial-Safe:** Đặt `COMMERCIAL_SAFE_MODE=True` khi triển khai bản kinh doanh/học viện để tự động khóa trọng số nghiên cứu `CC BY-NC 4.0` và tải YouTube.
4. **Dữ liệu bền vững:** Khuyến nghị gắn PostgreSQL (`DB_NAME`, `DB_HOST`...) cho `accounts` và Cloudflare R2 (`STORAGE_BACKEND=s3`, `S3_*`) cho `studio`.


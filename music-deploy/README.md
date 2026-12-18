# Harmony Auralis — `music-deploy` (Docker, Cloudflare Tunnel & CI/CD)

Thư mục `music-deploy/` nằm ngang hàng với `music-backend/` và `music-frontend/`, gom toàn bộ cấu hình đóng gói container, Cloudflare Tunnel và quy trình triển khai CI/CD cho hệ thống 3 dịch vụ:

| Dịch vụ | Dockerfile | Cổng mặc định | Kiểm tra sức khỏe | Vai trò |
| :--- | :--- | :---: | :--- | :--- |
| **`accounts`** | `music-deploy/Dockerfile.accounts` | `:8000` | `GET /healthz` | Django Accounts, OTP, JWT, RBAC (chạy qua `gunicorn`) |
| **`studio`** | `music-deploy/Dockerfile.studio` | `:8100` | `GET /healthz` | FastAPI Cover Studio, Inline MIDI Editor, 4 Trình độ & Viterbi Fingering, R2 Storage, Modal L4 Offloading, PayOS |
| **`frontend`** | `music-deploy/Dockerfile.frontend` | `:8081` → `:80` | `GET /healthz` | Expo Router Web static export phục vụ bởi Nginx (`nginx.conf`, SPA `/` Landing, `/studio`, `/piano`, `/songscription`, `/p/*`, `/profile`, `/admin`) |
| **`tunnel`** *(tùy chọn)* | `cloudflare/cloudflared:latest` | nội bộ Docker | Cloudflare Zero Trust | Kết nối HTTPS công khai qua Cloudflare Tunnel (`--profile tunnel`) |
| **`watchtower`** *(tùy chọn)* | `containrrr/watchtower:latest` | nội bộ Docker | Poll GHCR | Tự động kéo image mới từ GHCR và restart không gián đoạn (`--profile autodeploy`) |

---

## Giữ web chạy nền khi đóng Ubuntu trên Windows

Trong PowerShell tại thư mục gốc dự án, cài bộ giám sát một lần:

```powershell
powershell -ExecutionPolicy Bypass -File .\music-deploy\manage-wsl-keepalive.ps1 -Action install
```

Script đăng ký chạy khi tài khoản Windows đăng nhập và mở bộ giám sát ẩn ngay lập tức. Bộ giám sát giữ Ubuntu-22.04 chạy khi đóng các cửa sổ Ubuntu. Nếu `wsl --shutdown` hoặc `wsl --terminate` kết thúc tiến trình giữ WSL, bộ giám sát chờ 5 giây rồi mở lại Ubuntu; Docker và các container cần được cấu hình tự khởi động. Web có thể gián đoạn trong thời gian WSL và dịch vụ khởi động lại. Máy vẫn cần bật và có mạng; tự khởi động theo tài khoản chỉ chạy sau khi đăng nhập Windows.

Kiểm tra trạng thái:

```powershell
powershell -ExecutionPolicy Bypass -File .\music-deploy\manage-wsl-keepalive.ps1 -Action status
```

Để chủ động tắt WSL khi bảo trì, dừng bộ giám sát trước:

```powershell
powershell -ExecutionPolicy Bypass -File .\music-deploy\manage-wsl-keepalive.ps1 -Action stop
wsl --shutdown
```

Sau bảo trì, dùng `-Action start` để bật lại. Dùng `-Action uninstall` để dừng và bỏ tự khởi động. Nếu dùng bản phân phối khác, truyền cùng `-Distro TenBanPhanPhoi` cho các lệnh quản lý.

## 1. Chạy local / WSL bằng Docker Compose

```bash
# 1. Tạo tệp biến môi trường triển khai
cp music-deploy/.env.deploy.example music-deploy/.env

# 2. Mở music-deploy/.env và cấu hình SECRET_KEY (>= 32 ký tự), R2, Modal, SMTP, PayOS, CLOUDFLARE_TUNNEL_TOKEN

# 3. Khởi chạy local (không Tunnel)
docker compose -f music-deploy/docker-compose.yml --env-file music-deploy/.env up -d --build

# Hoặc khởi chạy kèm Cloudflare Tunnel ra tên miền công khai (https://harmony-auralis.site)
docker compose -f music-deploy/docker-compose.yml --env-file music-deploy/.env --profile tunnel up -d --build
```

Sau khi chạy xong:
- **Trang chủ (Landing Page):** `http://localhost:8081/` (hoặc `https://harmony-auralis.site`)
- **Phòng thu (Tạo bản nhạc mới):** `http://localhost:8081/studio` (hoặc `https://harmony-auralis.site/studio`)
- **Healthchecks:** `/healthz` trên `:8000`, `:8100`, `:8081`

Tạo tài khoản Quản trị viên (Admin) trong container:

```bash
docker compose -f music-deploy/docker-compose.yml --env-file music-deploy/.env exec accounts python manage.py create_account_admin admin@harmony-auralis.site
```

---

## 2. Quy trình CI/CD tự động (GitHub Actions + GHCR)

```text
git push main
  └──▶ Harmony Auralis CI (.github/workflows/ci.yml)
         ├── Backend Django Accounts tests
         ├── Backend Cover Studio 178 unit tests
         ├── Frontend theme:check + typecheck + lint + unit tests + Expo web export
         └── Docker Compose validation + 3-image build check
               │ (chỉ chạy CD khi CI PASS 100%)
               ▼
       Harmony Auralis CD (.github/workflows/cd.yml)
         ├── 1. Build & Push 3 image lên GHCR (ghcr.io/<owner>/harmony-auralis-{accounts,studio,frontend}:latest & :sha-<7>)
         ├── 2. Tự động deploy Modal L4 GPU (nếu modal_app.py thay đổi & đã cấu hình secret Modal)
         ├── 3. Tự động SSH deploy lên VPS (nếu đã cấu hình secret VPS_HOST/VPS_USER/VPS_SSH_KEY)
         └── 4. Live HTTPS Smoke Test (/healthz trên Frontend, Studio API, Accounts Auth)
```

### Cách A: Tự động cập nhật ngay trên WSL (hoặc VPS) bằng Watchtower (`--autodeploy`)

Mỗi khi CI/CD push image mới lên GHCR, `watchtower` sẽ tự kéo về và cập nhật container sau ~2 phút:

```bash
chmod +x music-deploy/deploy.sh
./music-deploy/deploy.sh --autodeploy
```

*(Nếu repository ở chế độ Private, chạy 1 lần `echo "<GITHUB_PAT_read_packages>" | docker login ghcr.io -u sisternia --password-stdin` trong WSL trước khi chạy lệnh trên.)*

### Cách B: Tự động SSH deploy lên Linux VPS 24/7

Vào GitHub repo → **Settings → Secrets and variables → Actions** và khai báo:

| Loại | Tên | Mô tả |
| :--- | :--- | :--- |
| **Variable** *(tùy chọn)* | `APP_BASE_URL` | Mặc định `https://harmony-auralis.site` |
| **Variable** *(tùy chọn)* | `EXPO_PUBLIC_API_URL` | Mặc định `https://api.harmony-auralis.site` |
| **Variable** *(tùy chọn)* | `EXPO_PUBLIC_ACCOUNTS_API_URL` | Mặc định `https://auth.harmony-auralis.site` |
| **Secret** *(VPS)* | `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY` | IP/Domain VPS, user SSH và private key SSH |
| **Secret** *(VPS, tùy chọn)* | `VPS_PORT`, `VPS_APP_DIR` | Mặc định `22` và `/opt/harmony-auralis` |
| **Secret** *(Modal, tùy chọn)* | `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` | Tự chạy `modal deploy` khi `modal_app.py` thay đổi |

### Triển khai thủ công / rollback theo phiên bản cụ thể

```bash
# Kéo và chạy bản mới nhất từ GHCR
./music-deploy/deploy.sh

# Rollback về một commit cụ thể đã build trên GHCR
IMAGE_TAG=sha-abc1234 ./music-deploy/deploy.sh

# Build trực tiếp từ mã nguồn trên máy
./music-deploy/deploy.sh --local-build
```

---

## 3. Chế độ Hợp nhất PostgreSQL 16 + Redis 7 + Multi-Worker (`P2-02`)

Mặc định `docker-compose.yml` chạy gọn nhẹ bằng SQLite cục bộ để không gián đoạn dữ liệu đang chạy. Khi muốn chuyển sang kiến trúc đa worker dùng chung **PostgreSQL 16** (chung cho cả Django Accounts & FastAPI Cover Studio) + **Redis 7** (hàng đợi job ưu tiên bền vững chịu restart & rate limiter phân tán) + container **`studio-worker`** tách riêng:

```bash
# 1. Cấu hình DB_NAME, DB_USER, DB_PASSWORD trong music-deploy/.env
# 2. Khởi chạy stack mở rộng (kèm PostgreSQL 16, Redis 7, 2 API worker & studio-worker riêng)
./music-deploy/deploy.sh --scale --autodeploy

# 3. Nhân bản thêm worker xử lý AI song song bất cứ lúc nào
docker compose -f music-deploy/docker-compose.yml -f music-deploy/docker-compose.scale.yml \
  --env-file music-deploy/.env up -d --scale studio-worker=2
```

Để chuyển toàn bộ dữ liệu từ SQLite (`.usage.db` + JSON dự án) sang PostgreSQL mà không mất dữ liệu (chạy lặp lại an toàn):

```bash
python music-backend/scripts/migrate_sqlite_to_postgres.py \
  --usage-db /data/projects/.usage.db \
  --projects-root /data/projects \
  --database-url postgresql://harmony:PASSWORD@postgres:5432/harmony_auralis
```

---

## 4. Logging chuẩn hóa, Monitoring & Cảnh báo GPU (`P2-03`)

- **Structured JSON Logs & Request Tracing:** Cả `accounts` (Django) và `studio` / `studio-worker` (FastAPI) đều xuất log NDJSON 1 dòng (`LOG_FORMAT=json`) kèm `request_id`, `job_id`, `worker_id`, `user_id` và tự động ẩn các khóa bí mật (`password`, `token`, `authorization`, `api_key`, `checksum`). Mọi phản hồi HTTP đều trả header `X-Request-ID` và `X-Response-Time-Ms`.
- **Error Tracking & Log Shipping (tùy chọn qua `.env`):**
  - `SENTRY_DSN`: bật báo cáo lỗi runtime & trace tự động lên Sentry (`sentry-sdk[fastapi]` & `sentry-sdk[django]`).
  - `LOGTAIL_SOURCE_TOKEN`: đẩy log JSON bất đồng bộ lên BetterStack / Logtail.
  - `ALERT_WEBHOOK_URL`: gửi cảnh báo tức thì qua Discord, Slack hoặc webhook JSON (có chống spam `ALERT_COOLDOWN_SEC=300`).
- **Phát hiện bất thường GPU & Prometheus Metrics:**
  - Tự động phát hiện tác vụ GPU vượt ngưỡng SLA (`GPU_ALERT_TRANSCRIBE_SEC`, `GPU_ALERT_GENERATE_SEC`, `GPU_ALERT_SONGSCRIPTION_SEC` nhân theo độ dài bài hát), tăng đột biến so với trung bình lịch sử (`GPU_ANOMALY_RATIO=2.5`), tác vụ treo đang chạy, và chuỗi lỗi GPU đột biến (`gpu_error_spike`).
  - Xem & xác nhận cảnh báo trực tiếp tại trang Admin (`/admin/jobs`) hoặc lấy số liệu Prometheus tại `GET /metrics` (dùng `Authorization: Bearer <METRICS_TOKEN>` hoặc JWT Admin).

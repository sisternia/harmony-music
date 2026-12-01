# Harmony Auralis — AI Music Arrangement, Lyrics Songscription & Interactive Piano Studio

**Harmony Auralis** là nền tảng âm nhạc ứng dụng Trí tuệ Nhân tạo (AI) hỗ trợ chuyển soạn Piano Cover từ âm thanh/MIDI, tinh chỉnh MIDI thông minh (**Smart MIDI Repair**), bóc tách lời bài hát đa ngôn ngữ kèm karaoke đồng bộ (**Songscription**), xuất bản nhạc 2 khuông (**MusicXML / PDF**), và luyện tập trực tiếp trên **Đàn Piano 88 phím tương tác**.

Dự án được phát triển phục vụ **Đồ án Tốt nghiệp CNTT / AI** đồng thời định hướng **Khởi nghiệp Đổi mới Sáng tạo** trong lĩnh vực Music-Tech & EdTech.

---

## 1. Kiến trúc & Phân tách Đóng góp (Minh bạch Khoa học)

Để đảm bảo tính minh bạch học thuật và pháp lý sở hữu trí tuệ, dự án phân tách rõ giữa **nền tảng mã nguồn mở kế thừa** và **các module lõi do nhóm tự thiết kế & phát triển**:

| Nhóm | Thành phần | Mô tả & Đóng góp |
| --- | --- | --- |
| **Tự phát triển (Harmony Auralis Core)** | **Smart MIDI Repair Engine** (`midi_repair.py`, `SmartMidiRepair.tsx`) | Phân tích 7 nhóm lỗi MIDI, chấm điểm 4 trục (*Cleanliness, Playability, Timing, Expression*), preview A/B không phá hủy và sửa tay từng nốt. |
| **Tự phát triển** | **Songscription & Vocal Recovery Pipeline** (`music_asr_engine.py`, `vocal_recovery.py`, `lyrics_service.py`, `Songscription.tsx`) | Tách vocal BS-RoFormer, nhận diện lời đa ngôn ngữ bằng **Qwen3-ASR 1.7B** + căn chỉnh từng từ bằng Whisper (hỗ trợ tiếng Việt, giữ ad-lib/scat), đồng bộ sân khấu YouTube & hàng đợi duyệt câu nghi ngờ. |
| **Tự phát triển** | **Unified JWT Auth, Multi-Tenant & GPU Metering** (`apps/accounts/`, `roles_permissions/`, `auth_guard.py`, `usage_store.py`) | Xác thực JWT thống nhất giữa Django (`:8000`) & FastAPI (`:8100`), cô lập dữ liệu theo `owner_id`, ví Credit tự động hoàn tiền khi lỗi, và **Admin Unit Economics Dashboard** đo chi phí GPU theo giây. |
| **Tự phát triển** | **Serverless GPU Offloading** (`modal_app.py`, `modal_client.py`) | Triển khai toàn bộ mô hình nặng lên Modal NVIDIA L4 pay-per-second giúp web/mobile chạy mượt trên máy không có GPU cục bộ. |
| **Tự phát triển** | **Interactive 88-Key Piano & Studio Ecosystem** (`music-frontend/src/`) | Ứng dụng đa nền tảng Expo Router (Web/Android/iOS), đàn Piano 88 phím kèm Waterfall, Sheet Verovio WASM, nối 1-chạm từ bản phối Studio sang tập đàn. |
| **Nền tảng kế thừa (Open-Source Foundation)** | `piano_ar/`, `piano_cover/`, `piano_perf2score/`, `piano_score/`, `tsumugi`, `SheetSage2-Refined` | Kế thừa từ [anime-song/tsumugi-piano-cover](https://github.com/anime-song/tsumugi-piano-cover) (mã nguồn MIT) để tạo bản phối piano autoregressive và dựng bản nhạc MusicXML ban đầu. |

---

## 2. Kiến trúc Hệ thống

| Dịch vụ | Mã nguồn | Cổng mặc định | Vai trò |
| --- | --- | --- | --- |
| **Accounts & RBAC Service** (Django + DRF + SimpleJWT) | `music-backend/apps/accounts/`, `roles_permissions/`, `config/` | `127.0.0.1:8000` | Đăng ký, xác thực OTP email, đăng nhập, cấp & gia hạn JWT kèm `role`, quản trị phân quyền Admin/User. |
| **Cover Studio & AI Gateway** (FastAPI + SQLite Metering) | `music-backend/apps/cover_studio/` | `127.0.0.1:8100` | Quản lý dự án (cô lập `owner_id`), Smart MIDI Repair, Songscription, ví Credit & đo chi phí GPU (`/api/usage/me`, `/api/admin/usage`), điều phối Modal GPU L4. |
| **Serverless GPU Workers** (Modal NVIDIA L4) | `music-backend/apps/cover_studio/modal_app.py` | Cloud Serverless | Chạy BS-RoFormer, Qwen3-ASR 1.7B, Whisper Large v3, Tsumugi AMT, SheetSage2, Piano Cover V2, Perf2Score. |
| **Cross-Platform Client** (Expo Router + React + Verovio) | `music-frontend/src/` | `localhost:8081` | Studio phối khí, Smart MIDI Repair, Songscription Karaoke, Đàn Piano 88 phím, bảng Credit & Unit Economics. |

---

## 3. Hướng dẫn Chạy Dự án Cục bộ (Quick Start)

Yêu cầu: Python 3.11–3.12, Node.js 20+, FFmpeg/FFprobe.

### Bước 1 — Cài đặt & chạy Accounts Service (Django `:8000`)

```powershell
cd music-backend
copy .env.example .env
python -m pip install -r requirements-accounts.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Tạo tài khoản Admin (để xem **Admin · Unit Economics Dashboard**):

```powershell
python manage.py create_account_admin admin@harmonyauralis.vn
```

### Bước 2 — Chạy Cover Studio API (FastAPI `:8100`)

Từ thư mục gốc dự án (dùng chung `SECRET_KEY` trong `music-backend/.env` để xác thực JWT phát hành từ Django):

```powershell
python -m pip install -r music-backend/requirements.txt
python -m pip install -e .\music-backend --no-deps
python -m cover_studio --host 0.0.0.0
```

*(Tùy chọn Serverless GPU)*: Đặt `USE_MODAL_GPU=true`, `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` trong `music-backend/.env` và triển khai worker bằng:

```powershell
modal deploy music-backend/apps/cover_studio/modal_app.py
```

### Bước 3 — Chạy Frontend (Expo Web `:8081`)

```powershell
cd music-frontend
npm ci
npm start
```

Mở trình duyệt tại `http://localhost:8081`. Để dùng cho điện thoại cùng mạng LAN, đặt `EXPO_PUBLIC_API_URL=http://<LAN-IP>:8100` và `EXPO_PUBLIC_ACCOUNTS_API_URL=http://<LAN-IP>:8000` trong `music-frontend/.env.local`.

---

## 4. Kiểm thử Tự động (Testing & Quality Checks)

```powershell
# 1. Kiểm thử Accounts & RBAC (Django)
cd music-backend
python manage.py test apps.accounts apps.roles_permissions

# 2. Kiểm thử Cover Studio, Auth/Ownership, GPU Metering, Smart MIDI Repair & Songscription
cd ..
python -m unittest discover -s music-backend/tests -p "test_*.py"

# 3. Kiểm thử TypeScript, Theme Tokens & Frontend Logic
cd music-frontend
npm run typecheck
npm run theme:check
node scripts/lyrics-playback.test.cjs
node scripts/songscription-models.test.cjs
```

---

## 5. Bản quyền, Pháp lý & Lộ trình Thương mại hóa (Startup IP Strategy)

> **Lưu ý quan trọng về Giấy phép (License Compliance):**
> - **Mã nguồn Harmony Auralis & phần kế thừa**: [MIT License](LICENSE).
> - **Trọng số mô hình nghiên cứu giai đoạn Prototype**: Trọng số công khai `tsumugi-piano-cover` V1/V2 và `SheetSage2-Refined` hiện mang giấy phép **CC BY-NC 4.0 (Non-Commercial Use Only)** — chỉ được dùng cho nghiên cứu, học thuật và trình diễn Đồ án Tốt nghiệp.
> - **Lộ trình Go-to-Market hợp pháp (Commercial-Safe)**:
>   1. **Dữ liệu đầu vào hợp pháp (BYO Audio)**: Luồng sản phẩm thương mại ưu tiên tệp âm thanh bản quyền của người dùng, bản thu sáng tác cá nhân, học liệu giáo viên và nhạc Public Domain; liên kết YouTube chỉ đóng vai trò phát tham chiếu (Embed Stage).
>   2. **Thay thế trọng số thương mại (Pluggable Model Adapter)**: Kiến trúc `Engine` hỗ trợ nạp checkpoint độc lập — giai đoạn thương mại hóa sẽ huấn luyện/chưng cất trọng số riêng trên tập dữ liệu cho phép thương mại (như MAESTRO / CC0 / dữ liệu hợp tác nghệ sĩ) kết hợp với **Smart MIDI Repair** & **Qwen3-ASR (Apache-2.0)** hoàn toàn hợp pháp cho kinh doanh.

## Ghi nhận (Acknowledgements)
- [tsumugi](https://github.com/anime-song/tsumugi) & [tsumugi-piano-cover](https://github.com/anime-song/tsumugi-piano-cover) — Nền tảng nghiên cứu chuyển soạn Piano Cover
- [Qwen3-ASR](https://huggingface.co/Qwen) & BS-RoFormer — Nhận diện giọng hát đa ngôn ngữ và tách nguồn âm
- [Verovio](https://www.verovio.org/) & [smplr](https://github.com/danigb/smplr) — Hiển thị bản nhạc MusicXML và phát tiếng đàn Piano trên trình duyệt

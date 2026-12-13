"""Cover Studio の API (FastAPI)。重い処理 (採譜・生成) は Runner の列に流し、画面は状態を問い合わせて進み具合を出す。

  設定         : GET /api/config、POST /api/engine/unload
  プロジェクト : GET/POST /api/projects、GET/PATCH/DELETE /api/projects/{pid}
  原曲         : POST …/transcribe、PUT …/source (手元の MIDI)、GET …/audio、…/source.mid、…/source/view
  テイク       : POST …/takes (生成)、PATCH/DELETE …/takes/{tid}、GET …/takes/{tid}/cover.mid、…/view
  好み         : GET/POST /api/styles (お気に入りから学習)、PATCH/DELETE /api/styles/{sid}
  ジョブ       : GET /api/jobs、DELETE /api/jobs/{id} (取り消し・停止)

{pid} はプロジェクトのフォルダ名。music-frontend/ のビルド (music-backend/apps/cover_studio/static) があれば / で配る。
"""

from __future__ import annotations

import logging
import random
import shutil
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from .auth_guard import (
    AuthUser,
    SlidingWindowRateLimiter,
    assert_resource_access,
    can_view_owned_item,
    client_identity,
    get_compliance_profile,
    get_cors_config,
    is_auth_required,
    is_commercial_safe_mode,
    is_guest_gpu_allowed,
    is_non_commercial_model,
    is_production_env,
    is_youtube_import_allowed,
    require_admin_user,
    resolve_request_user,
    validate_security_config,
)
from .engine import Engine
from .jobs import Job, LiveTranscription, Runner
from .payos_client import get_payos_config, verify_payos_webhook_payload
from .usage_store import (
    BILLING_CATALOG,
    PLAN_ENTITLEMENTS,
    UsageStore,
    estimate_job_credits,
    extract_order_code_from_text,
    get_credit_pricing_meta,
    get_payment_gateway_config,
    probe_media_duration_sec,
    verify_payment_webhook_signature,
)
from .music_asr_engine import DEFAULT_MODEL_ID, normalize_model_id
from .project import Project, now, projects, safe_name
from .songscription import SONGSCRIPTION_MODELS, SongscriptionStore, run_songscription_job
from .storage import MediaStorage
from .styles import StyleStore
from .youtube import (
    MAX_AUDIO_BYTES,
    YouTubeImportError,
    download_youtube_audio,
    extract_youtube_id,
    normalize_youtube_url,
)

log = logging.getLogger(__name__)

# API を変えたら上げる。画面 (music-frontend/src/api.ts の API_VERSION) と違えば、画面がサーバの起動し直しを促す
API_VERSION = 5
AUDIO_EXTS = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".aac")
MEDIA_EXTS = (*AUDIO_EXTS, ".mp4", ".webm", ".mkv")
MIDI_EXTS = (".mid", ".midi")
# 画面の設定の既定値 (CoverParams の既定値のうち、Cover Studio だけで変えるもの)。拍のトークンのモデル (b4 / 5a) を
# 聴いて決めた: 原曲のリズムに寄せ、強弱と編曲の性質は学習データのまま。演奏者は公開番号 227 (Hugging Face の V1 / V2 の
# 番号。学習のチェックポイントは学習時の番号なので、同じ 227 でも別の演奏者になる)
STUDIO_DEFAULTS = {"onset_bias": 4.0, "dynamics": 1.0, "fill": 0.0, "span": 0.0, "channel": 227, "top_p": 1.0}


def studio_params(values: dict | None = None) -> dict:
    """生成の設定。style は好みのベクトルの id (Cover Studio だけのもの。あれば演奏者の番号の代わりに使う)"""
    from piano_cover.generate import CoverParams

    values = values or {}
    return {**asdict(CoverParams.from_dict({**STUDIO_DEFAULTS, **values})), "style": values.get("style") or None}


class ContinueFrom(BaseModel):
    take: str
    seconds: float = Field(ge=0)


class GenerateIn(BaseModel):
    params: dict = {}
    model: str | None = None
    count: int = Field(default=2, ge=1, le=4)
    seed: int | None = None
    continue_from: ContinueFrom | None = None


class ProjectPatch(BaseModel):
    title: str | None = None


class ScoreIn(BaseModel):
    model: str | None = None


class StyleIn(BaseModel):
    name: str = ""
    model: str | None = None


class StylePatch(BaseModel):
    name: str


class TakePatch(BaseModel):
    name: str | None = None
    favorite: bool | None = None
    memo: str | None = None


class SongscriptionPatch(BaseModel):
    title: str | None = None
    segments: list[dict] | None = None
    youtube_url: str | None = None


class SongscriptionAlignIn(BaseModel):
    lyrics_text: str
    language: str = "auto"
    model: str = DEFAULT_MODEL_ID
    isolate_vocals: bool = True


class SongscriptionRetranscribeIn(BaseModel):
    segment_ids: list[int] | None = None
    model: str | None = None
    language: str | None = None


class MidiRepairPreviewIn(BaseModel):
    target: str = "take"
    take_id: str | None = None
    options: dict = Field(default_factory=dict)
    manual_deletes: list[int] = Field(default_factory=list)
    manual_keeps: list[int] = Field(default_factory=list)
    manual_updates: list[dict] = Field(default_factory=list)
    manual_adds: list[dict] = Field(default_factory=list)


class AdaptiveArrangePreviewIn(BaseModel):
    target: str = "take"
    take_id: str | None = None
    level: str = "intermediate"
    hand_size: str = "medium"
    auto_transpose_easy_key: bool | None = None
    transpose_semitones: int = 0
    include_fingering: bool = True


class AdaptiveArrangeApplyIn(AdaptiveArrangePreviewIn):
    name: str | None = None


class AdaptiveArrangeBatchIn(BaseModel):
    target: str = "take"
    take_id: str | None = None
    hand_size: str = "medium"
    include_fingering: bool = True


class InstantScoreIn(BaseModel):
    hand_size: str = "medium"
    include_fingering: bool = True


class MidiRepairApplyIn(MidiRepairPreviewIn):
    save_mode: str = "new_take"
    name: str | None = None


class MidiRepairRevertIn(BaseModel):
    target: str = "take"
    take_id: str | None = None


class AdminWalletTopupIn(BaseModel):
    add_credits: int = Field(default=0, ge=-10000, le=100000)
    plan: str | None = None
    email: str = ""


class BillingOrderCreateIn(BaseModel):
    sku: str


class RefundRequestCreateIn(BaseModel):
    reason: str
    bank_name: str
    bank_account_no: str
    bank_account_name: str


class AdminRefundApproveIn(BaseModel):
    admin_note: str = ""
    refund_tx_ref: str = ""
    force_if_insufficient_credits: bool = False


class AdminRefundRejectIn(BaseModel):
    admin_note: str


class PracticeSessionIn(BaseModel):
    project_id: str = ""
    take_id: str = ""
    song_title: str = ""
    mode: str = "wait"
    practice_hand: str = "both"
    speed: float = 1.0
    score_total: int = Field(default=0, ge=0, le=100)
    pitch_accuracy: float = Field(default=0.0, ge=0.0, le=100.0)
    timing_accuracy: float = Field(default=0.0, ge=0.0, le=100.0)
    avg_timing_ms: float = Field(default=0.0, ge=0.0)
    hits: int = Field(default=0, ge=0)
    misses: int = Field(default=0, ge=0)
    extra_notes: int = Field(default=0, ge=0)
    max_streak: int = Field(default=0, ge=0)
    duration_sec: float = Field(default=0.0, ge=0.0)
    weak_spots: list[dict] = Field(default_factory=list)


def create_app(root: str | Path, engine: Engine, *, storage: MediaStorage | None = None) -> FastAPI:
    validate_security_config()
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for p in projects(root):
        p.recover()
    styles = StyleStore(root)
    styles.recover()
    songscriptions = SongscriptionStore(root)
    songscriptions.recover()
    usage = UsageStore(root)
    media = storage if storage is not None else MediaStorage(root)
    rate_limiter = SlidingWindowRateLimiter()

    def serve_media(
        local_path: Path | None,
        *,
        not_found_msg: str,
        media_type: str | None = None,
        filename: str | None = None,
        headers: dict[str, str] | None = None,
        request: Request | None = None,
    ):
        if local_path is None:
            raise HTTPException(404, not_found_msg)
        if not local_path.is_file():
            media.ensure_local(local_path)
        resolve_url = request is not None and request.query_params.get("resolve") == "1"
        if media.is_remote:
            presigned = media.presigned_url(
                local_path,
                download_name=filename,
                content_type=media_type,
                ensure_uploaded=True,
            )
            if presigned:
                if resolve_url:
                    return JSONResponse(
                        {"url": presigned, "backend": "s3"},
                        headers={"Cache-Control": "no-store"},
                    )
                return RedirectResponse(presigned, status_code=307, headers={"Cache-Control": "no-store"})
        if not local_path.is_file():
            raise HTTPException(404, not_found_msg)
        resp_headers = dict(headers or {})
        if filename and "Content-Disposition" not in resp_headers:
            resp_headers["Content-Disposition"] = _attachment(filename)
        return FileResponse(local_path, media_type=media_type, headers=resp_headers or None)

    def detect_compute_backend() -> str:
        try:
            from .modal_client import is_modal_enabled

            if is_modal_enabled():
                return "modal-l4"
        except Exception:
            pass
        try:
            dev = str(engine.describe().get("device") or "").lower()
            if "cuda" in dev:
                return "local-cuda"
        except Exception:
            pass
        return "local-cpu"

    def can_isolate_vocals() -> bool:
        return engine.tsumugi is not None or detect_compute_backend() == "modal-l4"

    def can_transcribe_audio() -> bool:
        return (not is_commercial_safe_mode()) and can_isolate_vocals()

    def open_project(pid: str, user: AuthUser | None = None, *, check_access: bool = False) -> Project:
        d = root / pid
        if pid in ("", ".", "..") or Path(pid).name != pid or not (d / "project.json").is_file():
            raise HTTPException(404, f"Không tìm thấy dự án: {pid}")
        proj = Project(d)
        if check_access:
            assert_resource_access(proj.data.get("owner_id"), user, "dự án")
        return proj

    # ------------------------------------------------------------ ジョブの中身
    def handle(job: Job) -> None:
        def progress(value: float | None, message: str) -> None:
            job.progress, job.message = value, message

        if job.kind == "songscription":
            sid = job.takes[0]
            meta = songscriptions.get(sid)
            chords = None
            if meta.get("project_id"):
                try:
                    from .midi_view import source_view

                    proj = open_project(meta["project_id"])
                    if proj.has_source:
                        chords = source_view(proj.source_path).get("chords")
                except Exception:
                    chords = None
            run_songscription_job(songscriptions, engine, sid, chords, progress, job._stop.is_set, job.add_log)
            return

        if job.kind == "style":  # 曲に属さないジョブ。takes[0] が好みの id
            style = styles.update(job.takes[0], state="running", error=None)
            favorites = []
            for ref in style["takes"]:
                try:
                    project = open_project(ref["project"])
                    favorites.append((project, project.take(ref["take"])))
                except (HTTPException, KeyError):
                    job.add_log(f"Không tìm thấy nên bỏ qua: {ref['project']} {ref['take']}")
            result = engine.train_style(
                style["model"]["id"], favorites, style["init"], progress, job._stop.is_set, job.add_log
            )
            styles.update(job.takes[0], state="done", trained=now(), **result)
            return

        p = open_project(job.project)
        if job.kind == "transcribe":
            p.update(transcribe={"state": "running", "error": None})
            live = job._live = LiveTranscription()

            def log(line: str) -> None:
                job.add_log(line)
                live.on_log(line)

            engine.transcribe(p, progress, job._stop.is_set, log, live.on_live)
        elif job.kind == "score":
            take_id = job.takes[0]
            p.update_take(take_id, score={**p.take(take_id)["score"], "state": "running", "error": None})
            measures = engine.score(p, take_id, progress, job._stop.is_set, job.add_log)
            p.update_take(
                take_id, score={**p.take(take_id)["score"], "state": "done", "measures": measures, "created": now()}
            )
        else:
            style = p.take(job.takes[0])["params"].get("style")
            vector = None
            if style:
                try:
                    vector = styles.get(style).get("vector")
                except KeyError:
                    vector = None
                if vector is None:
                    raise ValueError("Không tìm thấy vector phong cách (có thể đã bị xóa hoặc chưa học xong).")
            engine.generate(p, job.takes, progress, job._stop.is_set, job.add_log, style=vector)

    def on_start(job: Job) -> None:
        usage.mark_started(job.id, compute_backend=job.compute_backend)

    def on_end(job: Job) -> None:
        usage.mark_finished(
            job_id=job.id,
            status=job.state,
            duration_sec=job.duration_sec,
            compute_backend=job.compute_backend,
            error=job.error,
        )
        if job.kind == "songscription":
            try:
                item = songscriptions.get(job.takes[0])
            except KeyError:
                return
            if item.get("state") in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                songscriptions.update(item["id"], state=state, error=job.error)
            elif job.state == "done":
                media.sync_dir_async(songscriptions.dir / item["id"])
                sha1 = item.get("audio_sha1")
                if sha1:
                    if songscriptions.cache.has_vocal(str(sha1)):
                        media.put_file_async(songscriptions.cache.vocal_path(str(sha1)))
                    inst = songscriptions.cache.existing_instrumental_path(str(sha1), require_studio_stem=False)
                    if inst is not None:
                        media.put_file_async(inst)
            return
        if job.kind == "style":
            try:
                style = styles.get(job.takes[0])
            except KeyError:
                return  # 消された
            if style["state"] in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                styles.update(style["id"], state=state, error=job.error)
            return
        try:
            p = open_project(job.project)
        except HTTPException:
            return  # プロジェクトごと消された
        if job.kind == "transcribe":
            state = {"done": "done", "cancelled": "cancelled"}.get(job.state, "error")
            p.update(transcribe={"state": state, "error": job.error})
            if state == "done":
                media.sync_dir_async(p.dir)
            return
        if job.kind == "score":
            try:
                score = p.take(job.takes[0]).get("score") or {}
            except KeyError:
                return
            if score.get("state") in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                p.update_take(job.takes[0], score={**score, "state": state, "error": job.error})
            elif job.state == "done":
                media.sync_dir_async(p.take_dir(job.takes[0]))
            return
        for take_id in job.takes:
            try:
                take = p.take(take_id)
            except KeyError:
                continue
            if take["state"] in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                p.update_take(take_id, state=state, error=job.error)
            elif job.state == "done":
                media.sync_dir_async(p.take_dir(take_id))

    runner = Runner(handle, on_end, on_start=on_start)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        runner.close()
        media.close()

    app = FastAPI(title="Harmony Auralis Cover Studio", lifespan=lifespan)
    cors_origins, cors_origin_regex = get_cors_config()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=cors_origin_regex,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.runner = runner
    app.state.engine = engine
    app.state.usage = usage
    app.state.storage = media
    app.state.rate_limiter = rate_limiter

    def submit_tracked_job(
        kind: str,
        project_id: str,
        takes: list[str] | None = None,
        *,
        user: AuthUser | None = None,
        count: int = 1,
        audio_duration_sec: float | None = None,
        request: Request | None = None,
    ) -> Job:
        backend = detect_compute_backend()
        if user is None and (backend == "modal-l4" or is_production_env()) and not is_guest_gpu_allowed():
            raise HTTPException(
                401,
                "Vui lòng đăng nhập để sử dụng tác vụ AI / GPU đám mây.",
            )
        rate_limiter.check("gpu_jobs", client_identity(request, user))
        job_id = uuid.uuid4().hex[:12]
        ent = usage.get_user_entitlements(user)
        queue_priority = int(ent.get("queue_priority") or 0)
        usage.reserve_credits(
            job_id=job_id,
            user=user,
            job_kind=kind,
            project_id=project_id,
            compute_backend=backend,
            count=count,
            audio_duration_sec=audio_duration_sec,
        )
        return runner.submit(
            kind,
            project_id,
            takes,
            job_id=job_id,
            owner_id=user.user_id if user else None,
            compute_backend=backend,
            priority=queue_priority,
        )

    def detail(p: Project) -> dict:
        data = p.data
        jobs = runner.jobs(p.id)
        live, scoring = {}, {}
        for job in jobs:
            if job.active and job.kind == "generate":
                for take_id in job.takes:
                    live[take_id] = job
            elif job.active and job.kind == "score":
                scoring[job.takes[0]] = job
        takes = []
        for take in p.takes():
            job = live.get(take["id"])
            if job is not None:
                take = {**take, "job": job.id, "progress": job.progress, "message": job.message}
            job = scoring.get(take["id"])
            if job is not None and take.get("score"):
                score = {**take["score"], "job": job.id, "progress": job.progress, "message": job.message}
                take = {**take, "score": score}
            takes.append(take)
        transcribe = data.get("transcribe")
        job = next((j for j in jobs if j.kind == "transcribe"), None)
        if transcribe is not None and job is not None:
            transcribe = {**transcribe, "job": job.id, "message": job.message, "log": job.log[-80:]}
            if job.active:
                transcribe["state"] = job.state
        return {
            "id": p.id,
            "title": data["title"],
            "created": data["created"],
            "owner_id": data.get("owner_id"),
            "owner_email": data.get("owner_email"),
            "audio": p.audio_path.name if p.audio_path else None,
            "source": data.get("source") if p.has_source else None,
            "transcribe": transcribe,
            "takes": takes,
            "busy": any(j.active for j in jobs),
        }

    def summary(p: Project) -> dict:
        data = p.data
        takes = p.takes()
        return {
            "id": p.id,
            "title": data["title"],
            "created": data["created"],
            "owner_id": data.get("owner_id"),
            "owner_email": data.get("owner_email"),
            "audio": p.audio_path.name if p.audio_path else None,
            "has_source": p.has_source,
            "transcribe": data.get("transcribe"),
            "takes": len(takes),
            "favorites": sum(t.get("favorite", False) for t in takes),
            "busy": bool(runner.active_for(p.id)),
        }

    def save_upload(upload: UploadFile, exts: tuple[str, ...]) -> Path:
        name = Path(upload.filename or "").name
        if Path(name).suffix.lower() not in exts:
            raise HTTPException(400, f"Định dạng tệp không được hỗ trợ ({' / '.join(exts)}): {name}")
        path = root / ".uploads" / uuid.uuid4().hex / name
        path.parent.mkdir(parents=True)
        size = 0
        try:
            with open(path, "wb") as f:
                while chunk := upload.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_AUDIO_BYTES:
                        raise HTTPException(413, "File phải nhỏ hơn 100 MB.")
                    f.write(chunk)
        except BaseException:
            shutil.rmtree(path.parent, ignore_errors=True)
            raise
        return path

    def submit_transcribe(p: Project, user: AuthUser | None = None) -> Job:
        if is_commercial_safe_mode():
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: tính năng tách nốt âm thanh bằng trọng số nghiên cứu (CC BY-NC 4.0) tạm khóa. Hãy tải lên tệp MIDI hợp pháp để chỉnh sửa, chuyển soạn 4 trình độ và luyện tập.",
            )
        if not can_transcribe_audio():
            raise HTTPException(
                400,
                "Chưa cài đặt bộ tách nốt tsumugi và chưa bật Modal GPU nên không thể phân tích âm thanh (hãy tải kèm tệp MIDI).",
            )
        audio_dur = probe_media_duration_sec(p.audio_path)
        job = submit_tracked_job("transcribe", p.id, user=user, audio_duration_sec=audio_dur)
        p.update(transcribe={"state": "queued", "error": None})
        return job

    # ------------------------------------------------------------ Health & Cấu hình
    @app.get("/healthz")
    def healthz():
        return {
            "status": "ok",
            "service": "cover-studio",
            "api_version": API_VERSION,
            "compute_backend": detect_compute_backend(),
            "storage_backend": media.backend_name,
            "commercial_safe_mode": is_commercial_safe_mode(),
        }

    @app.get("/api/config")
    def config():
        desc = engine.describe()
        commercial_safe = is_commercial_safe_mode()
        if commercial_safe:
            desc = {
                **desc,
                "models": [
                    m
                    for m in desc.get("models", [])
                    if not is_non_commercial_model(m.get("id"), m.get("spec"), m.get("kind"))
                ],
                "score_models": [
                    m
                    for m in desc.get("score_models", [])
                    if not is_non_commercial_model(m.get("id"), m.get("spec"), m.get("kind"))
                ],
            }
        return {
            **desc,
            "tsumugi": can_transcribe_audio(),
            "defaults": studio_params(),
            "busy": any(j.active for j in runner.jobs()),
            "api_version": API_VERSION,
            "auth_required": is_auth_required(),
            "compute_backend": detect_compute_backend(),
            "storage_backend": media.backend_name,
            "storage_bucket": media.bucket_name,
            "commercial_safe_mode": commercial_safe,
            "youtube_import_allowed": is_youtube_import_allowed(),
            "compliance": get_compliance_profile(),
            "credit_pricing": get_credit_pricing_meta(),
        }

    @app.post("/api/engine/unload")
    def unload(request: Request):
        user = resolve_request_user(request)
        if is_auth_required() or user is not None:
            if user is None or not user.is_admin:
                raise HTTPException(403, "Chỉ Quản trị viên (Admin) mới được phép giải phóng VRAM máy chủ.")
        if any(j.state == "running" for j in runner.jobs()):
            raise HTTPException(409, "Đang có tác vụ chạy, không thể giải phóng VRAM lúc này.")
        engine.unload()
        return engine.describe()

    # ------------------------------------------------------------ Dự án
    @app.get("/api/projects")
    def list_projects(request: Request):
        user = resolve_request_user(request)
        return [summary(p) for p in projects(root) if can_view_owned_item(p.data.get("owner_id"), user)]

    @app.post("/api/projects")
    def create_project(
        request: Request,
        audio: Annotated[UploadFile | None, File()] = None,
        midi: Annotated[UploadFile | None, File()] = None,
        title: Annotated[str, Form()] = "",
        youtube: Annotated[str, Form()] = "",
    ):
        """Create from an audio file, MIDI file, or one YouTube video."""
        user = resolve_request_user(request)
        rate_limiter.check("uploads", client_identity(request, user))
        youtube = youtube.strip()
        if youtube and (audio is not None or midi is not None):
            raise HTTPException(400, "Hãy chọn file hoặc link YouTube, không dùng cả hai.")
        if audio is None and midi is None and not youtube:
            raise HTTPException(400, "Cần file âm thanh, MIDI hoặc link YouTube.")
        if youtube and not is_youtube_import_allowed():
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: đã tắt tải nhạc từ link YouTube để đảm bảo tuân thủ bản quyền. Hãy tải lên tệp MIDI hợp pháp của bạn.",
            )
        if midi is None and is_commercial_safe_mode():
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: tính năng tách nốt từ âm thanh bằng trọng số nghiên cứu (CC BY-NC 4.0) tạm khóa. Hãy tải lên tệp MIDI (.mid/.midi) hợp pháp hoặc dùng Songscription cho âm thanh bản quyền.",
            )
        if midi is None and not can_transcribe_audio():
            raise HTTPException(400, "Cần cài tsumugi hoặc bật Modal GPU để chuyển âm thanh thành MIDI.")

        audio_path = midi_path = None
        with tempfile.TemporaryDirectory(prefix="cover-studio-youtube-") as temp_dir:
            try:
                video_title = ""
                yt_url: str | None = None
                yt_id: str | None = None
                if youtube:
                    try:
                        yt_url = normalize_youtube_url(youtube)
                        yt_id = extract_youtube_id(yt_url)
                        audio_path, video_title = download_youtube_audio(yt_url, Path(temp_dir))
                    except YouTubeImportError as exc:
                        raise HTTPException(exc.status_code, str(exc)) from exc
                else:
                    audio_path = save_upload(audio, AUDIO_EXTS) if audio is not None else None
                    midi_path = save_upload(midi, MIDI_EXTS) if midi is not None else None
                name = title.strip() or video_title or Path((audio_path or midi_path).name).stem
                p = Project.create(
                    root,
                    name,
                    audio_path,
                    midi_path,
                    youtube_url=yt_url,
                    youtube_id=yt_id,
                    owner_id=user.user_id if user else None,
                    owner_email=user.email if user else None,
                )
            finally:
                for path in (audio_path, midi_path):
                    if path is not None and path.is_relative_to(root / ".uploads"):
                        shutil.rmtree(path.parent, ignore_errors=True)
        if midi_path is None:
            try:
                submit_transcribe(p, user=user)
            except HTTPException:
                p.delete()
                raise
        media.sync_dir_async(p.dir)
        return detail(p)

    @app.get("/api/projects/{pid}")
    def get_project(pid: str, request: Request):
        user = resolve_request_user(request)
        return detail(open_project(pid, user, check_access=True))

    @app.patch("/api/projects/{pid}")
    def update_project(pid: str, body: ProjectPatch, request: Request):
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        if body.title is not None and body.title.strip():
            p.update(title=body.title.strip())
        return detail(p)

    @app.delete("/api/projects/{pid}", status_code=204)
    def delete_project(pid: str, request: Request):
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        if runner.active_for(pid):
            raise HTTPException(409, "Dự án đang có tác vụ chạy hoặc chờ xử lý, hãy dừng trước khi xóa.")
        p_dir = p.dir
        r2_prefix = media.prefix_for_dir(p_dir)
        p.delete()
        media.delete_prefix(p_dir, prefix_override=r2_prefix)
        runner.forget(pid)

    # ------------------------------------------------------------ Nhạc gốc & MIDI gốc
    @app.post("/api/projects/{pid}/transcribe")
    def transcribe(pid: str, request: Request):
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        if any(j.kind == "transcribe" for j in runner.active_for(pid)):
            raise HTTPException(409, "Đang tiến hành phân tích bản nhạc này.")
        submit_transcribe(p, user=user)
        return detail(p)

    @app.get("/api/projects/{pid}/transcribe/live")
    def transcribe_live(pid: str, request: Request, since: int = 0):
        """採譜中に確定したノート (since 番目から後ろ) とステムごとの進み具合。採譜していなければ空"""
        user = resolve_request_user(request)
        open_project(pid, user, check_access=True)
        job = next((j for j in runner.jobs(pid) if j.kind == "transcribe"), None)
        if job is None or job._live is None:
            return {"seq": 0, "events": [], "stems": [], "stage": None, "active": bool(job and job.active)}
        return {**job._live.since(since), "active": job.active}

    @app.put("/api/projects/{pid}/source")
    def upload_source(pid: str, request: Request, midi: Annotated[UploadFile, File()]):
        user = resolve_request_user(request)
        rate_limiter.check("uploads", client_identity(request, user))
        p = open_project(pid, user, check_access=True)
        if any(j.kind == "transcribe" for j in runner.active_for(pid)):
            raise HTTPException(409, "Không thể thay MIDI gốc khi đang phân tích bản nhạc.")
        path = save_upload(midi, MIDI_EXTS)
        try:
            p.set_source(path, "upload")
        finally:
            shutil.rmtree(path.parent, ignore_errors=True)
        media.put_file_async(p.source_path)
        return detail(p)

    @app.get("/api/projects/{pid}/audio")
    def get_audio(pid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        p = open_project(pid, user, check_access=True)
        return serve_media(p.audio_path, not_found_msg="Dự án không có tệp âm thanh gốc.", request=request)

    @app.get("/api/projects/{pid}/source.mid")
    def get_source_midi(pid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        p = open_project(pid, user, check_access=True)
        if not p.has_source and media.ensure_local(p.source_path) is None:
            raise HTTPException(404, "Chưa có tệp MIDI gốc cho dự án này.")
        return serve_media(
            p.source_path,
            not_found_msg="Chưa có tệp MIDI gốc cho dự án này.",
            media_type="audio/midi",
            filename=f"{safe_name(p.data['title'])}_source.mid",
            request=request,
        )

    @app.get("/api/projects/{pid}/source/view")
    def get_source_view(pid: str, request: Request):
        from .midi_view import source_view

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        if not p.has_source:
            raise HTTPException(404, "Chưa có tệp MIDI gốc cho dự án này.")
        return source_view(p.source_path)

    # ------------------------------------------------------------ Bản phối (Takes)
    @app.post("/api/projects/{pid}/takes")
    def generate(pid: str, body: GenerateIn, request: Request):
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        if not p.has_source:
            raise HTTPException(400, "Chưa có MIDI gốc để tạo bản phối Piano.")
        ent = usage.get_user_entitlements(user)
        max_takes = int(ent.get("max_takes_per_batch") or 2)
        if user is not None and not user.is_admin and body.count > max_takes:
            raise HTTPException(
                403,
                f"Gói {ent['label']} cho phép tạo tối đa {max_takes} phiên bản mỗi lượt. "
                "Nâng cấp gói Pro Studio hoặc Học viện để tạo cùng lúc 3 phiên bản và ưu tiên hàng đợi "
                "(nạp lẻ credit không thay đổi giới hạn gói).",
            )
        try:
            entry = engine.entry(body.model)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if is_commercial_safe_mode() and is_non_commercial_model(entry.id, entry.spec, entry.kind):
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: mô hình tạo phối sử dụng trọng số nghiên cứu (CC BY-NC 4.0) bị khóa. Bạn có thể dùng Chỉnh sửa MIDI, 4 Trình độ & Ngón tay, Tạo Sheet tức thì hoặc nạp checkpoint thương mại riêng.",
            )
        if body.continue_from is not None:
            try:
                source_take = p.take(body.continue_from.take)
            except KeyError as e:
                raise HTTPException(404, f"Không tìm thấy bản phối: {body.continue_from.take}") from e
            if source_take["state"] != "done":
                raise HTTPException(400, "Chỉ có thể viết tiếp từ bản phối đã hoàn tất.")
        params = studio_params(body.params)
        if params["style"]:
            try:
                style = styles.get(params["style"])
            except KeyError as e:
                raise HTTPException(400, "Không tìm thấy phong cách đã chọn (có thể đã bị xóa).") from e
            assert_resource_access(style.get("owner_id"), user, "phong cách")
            if style["state"] != "done":
                raise HTTPException(400, "Phong cách này chưa hoàn tất quá trình học.")
            if style["model"]["id"] != entry.id:
                raise HTTPException(
                    400, f"Phong cách này được học bằng mô hình {style['model']['label']}. Vui lòng chọn đúng mô hình tương ứng."
                )
        record = {
            "params": params,
            "model": {"id": entry.id, "label": entry.label},
            "seed": body.seed if body.seed is not None else random.randrange(2**31),
            "count": body.count,
            "continue_from": body.continue_from.model_dump() if body.continue_from else None,
        }
        takes = p.new_takes(body.count, record)
        source_dur = probe_media_duration_sec(p.source_path) or probe_media_duration_sec(p.audio_path)
        req_seconds = params.get("seconds")
        if req_seconds and source_dur:
            eff_dur: float | None = min(float(source_dur), float(req_seconds))
        elif req_seconds:
            eff_dur = float(req_seconds)
        else:
            eff_dur = source_dur
        if body.continue_from is not None and eff_dur is not None:
            eff_dur = max(1.0, eff_dur - float(body.continue_from.seconds))
        try:
            submit_tracked_job(
                "generate",
                pid,
                [t["id"] for t in takes],
                user=user,
                count=body.count,
                audio_duration_sec=eff_dur,
                request=request,
            )
        except HTTPException:
            for t in takes:
                p.delete_take(t["id"])
            raise
        return detail(p)

    def find_take(p: Project, tid: str) -> dict:
        try:
            return p.take(tid)
        except KeyError as e:
            raise HTTPException(404, f"Không tìm thấy bản phối: {tid}") from e

    @app.patch("/api/projects/{pid}/takes/{tid}")
    def update_take(pid: str, tid: str, body: TakePatch, request: Request):
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        find_take(p, tid)
        return p.update_take(tid, **body.model_dump(exclude_none=True))

    @app.delete("/api/projects/{pid}/takes/{tid}", status_code=204)
    def delete_take(pid: str, tid: str, request: Request):
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        find_take(p, tid)
        if any(tid in j.takes for j in runner.active_for(pid)):
            raise HTTPException(409, "Bản phối đang được tạo hoặc chờ xử lý, hãy dừng trước khi xóa.")
        t_dir = p.take_dir(tid)
        r2_prefix = media.prefix_for_dir(t_dir)
        p.delete_take(tid)
        media.delete_prefix(t_dir, prefix_override=r2_prefix)

    @app.get("/api/projects/{pid}/takes/{tid}/cover.mid")
    def get_take_midi(pid: str, tid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        p = open_project(pid, user, check_access=True)
        take = find_take(p, tid)
        path = p.take_midi(tid)
        if not path.is_file():
            media.ensure_local(path)
        if not path.is_file():
            raise HTTPException(404, "Bản phối này chưa tạo xong tệp MIDI.")
        source_created = (p.data.get("source") or {}).get("created")
        recorded = take.get("source_created")
        if recorded is not None:
            same_source = recorded == source_created
        else:
            same_source = source_created is None or source_created <= (take.get("created") or "")
        source_beats = (p.data.get("source") or {}).get("beats_map")
        stale = not take.get("metadata_copied") or take.get("source_beats") != source_beats
        if p.has_source and stale and same_source:
            try:
                from piano_cover.metadata import copy_metadata

                copy_metadata(p.source_path, path)
                p.update_take(tid, metadata_copied=True, source_beats=source_beats)
            except Exception:
                log.exception("Không thể sao chép metadata vào cover.mid: %s", path)
        name = f"{safe_name(p.data['title'])}_{take['name'] or tid}.mid"
        return serve_media(
            path,
            not_found_msg="Bản phối này chưa tạo xong tệp MIDI.",
            media_type="audio/midi",
            filename=name,
            request=request,
        )

    @app.post("/api/projects/{pid}/takes/{tid}/score")
    def score_take(pid: str, tid: str, body: ScoreIn, request: Request):
        """Xuất bản nhạc phổ (MusicXML) cho một bản phối đã hoàn tất."""
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        take = find_take(p, tid)
        if take["state"] != "done":
            raise HTTPException(400, "Chỉ có thể xuất bản nhạc cho bản phối đã hoàn tất.")
        try:
            entry = engine.score_entry(body.model)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if is_commercial_safe_mode() and is_non_commercial_model(entry.id, entry.spec, entry.kind):
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: mô hình xuất Sheet bằng AI GPU (CC BY-NC 4.0) bị khóa. Hãy sử dụng tính năng 'Tạo Sheet & ngón tay' (CPU tức thì, bản quyền MIT).",
            )
        if p.audio_path is None and not (p.dir / "sheetsage.json").is_file():
            raise HTTPException(400, "Xuất bản nhạc cần thông tin nhịp từ âm thanh gốc. Vui lòng dùng dự án có tệp âm thanh.")
        if any(j.kind == "score" and tid in j.takes for j in runner.active_for(pid)):
            raise HTTPException(409, "Bản phối này đang được chuyển thành bản nhạc.")
        prev_score = take.get("score")
        score = {"state": "queued", "error": None, "model": {"id": entry.id, "label": entry.label}}
        p.update_take(tid, score={**(prev_score or {}), **score})
        take_dur = take.get("duration") or probe_media_duration_sec(p.take_midi(tid)) or probe_media_duration_sec(p.source_path)
        try:
            submit_tracked_job("score", pid, [tid], user=user, audio_duration_sec=take_dur, request=request)
        except HTTPException:
            p.update_take(tid, score=prev_score)
            raise
        return detail(p)

    @app.get("/api/projects/{pid}/takes/{tid}/score.musicxml")
    def get_take_score(
        pid: str,
        tid: str,
        request: Request,
        fingering: bool | None = None,
        hand_size: str | None = None,
    ):
        from fastapi.responses import Response
        from .piano_fingering import annotate_musicxml_with_fingering, normalize_hand_size

        user = resolve_request_user(request, allow_query_token=True)
        p = open_project(pid, user, check_access=True)
        take = find_take(p, tid)
        path = p.take_dir(tid) / "score.musicxml"
        if not path.is_file():
            media.ensure_local(path)
        if not path.is_file():
            raise HTTPException(404, "Bản phối này chưa được xuất thành bản nhạc MusicXML.")
        name = f"{safe_name(p.data['title'])}_{take['name'] or tid}.musicxml"
        if fingering is not None or hand_size is not None:
            raw_xml = path.read_text(encoding="utf-8")
            h_size = normalize_hand_size(hand_size or take.get("hand_size") or "medium")
            inc_f = True if fingering is None else bool(fingering)
            annotated_xml, report = annotate_musicxml_with_fingering(
                raw_xml,
                hand_size=h_size,
                include_fingering=inc_f,
            )
            return Response(
                content=annotated_xml.encode("utf-8"),
                media_type="application/vnd.recordare.musicxml+xml",
                headers={
                    "Content-Disposition": _attachment(name),
                    "Cache-Control": "no-cache",
                    "X-Fingering-Hand-Size": h_size,
                    "X-Fingering-Ergonomic-Score": str(report.get("ergonomic_score", "")),
                    "X-Fingering-Enabled": "1" if inc_f else "0",
                },
            )
        return serve_media(
            path,
            not_found_msg="Bản phối này chưa được xuất thành bản nhạc MusicXML.",
            media_type="application/vnd.recordare.musicxml+xml",
            filename=name,
            headers={"Cache-Control": "no-cache"},
            request=request,
        )

    @app.post("/api/projects/{pid}/takes/{tid}/instant-score")
    def instant_score_take(pid: str, tid: str, body: InstantScoreIn, request: Request):
        """Xuất tức thì bản nhạc Grand-Staff MusicXML kèm số ngón Viterbi (1–5) ngay trên CPU (<0.3s)."""
        from .adaptive_difficulty import detect_musical_key
        from .midi_repair import _load_midi_elements
        from .piano_fingering import midi_to_fingered_musicxml, normalize_hand_size

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        take = find_take(p, tid)
        if take.get("state") != "done":
            raise HTTPException(400, "Chỉ có thể tạo bản nhạc cho bản phối đã hoàn tất.")
        midi_path = p.take_midi(tid)
        if not midi_path.is_file():
            raise HTTPException(404, "Không tìm thấy tệp MIDI của bản phối này.")

        orig_items, _, _, _ = _load_midi_elements(midi_path)
        key_info = detect_musical_key(
            [{"onset": n.onset, "duration": n.duration, "pitch": n.pitch, "velocity": n.velocity} for n in orig_items]
        )
        h_size = normalize_hand_size(body.hand_size)
        take_lbl = take.get("name") or f"Take {take['number']}"
        score_title = f"{p.data['title']} — {take_lbl}"
        xml_str, xml_summary = midi_to_fingered_musicxml(
            midi_path,
            title=score_title,
            hand_size=h_size,
            include_fingering=body.include_fingering,
            fifths=int(key_info["fifths"]),
        )
        out_xml = p.take_dir(tid) / "score.musicxml"
        tmp_xml = out_xml.with_suffix(".musicxml.tmp")
        tmp_xml.write_text(xml_str, encoding="utf-8")
        tmp_xml.replace(out_xml)

        p.update_take(
            tid,
            hand_size=h_size,
            ergonomic_score=xml_summary.get("ergonomic_score"),
            score={
                "state": "done",
                "error": None,
                "model": {
                    "id": "viterbi-instant-score",
                    "label": "Harmony Auralis · Viterbi Auto-Fingering Score",
                },
                "measures": xml_summary.get("measures"),
                "created": now(),
                "hand_size": h_size,
                "fingering_enabled": body.include_fingering,
                "ergonomic_score": xml_summary.get("ergonomic_score"),
            },
        )
        media.put_file_async(out_xml)
        return {"project": detail(p), "summary": xml_summary, "detected_key": key_info}

    @app.get("/api/projects/{pid}/takes/{tid}/fingering")
    def get_take_fingering(pid: str, tid: str, request: Request, hand_size: str = "medium"):
        """Phân tích độ khó 5 trục, nhận diện giọng Krumhansl-Schmuckler & gợi ý ngón tay Viterbi (1–5)."""
        from .adaptive_difficulty import detect_musical_key, evaluate_piano_difficulty
        from .midi_repair import _load_midi_elements
        from .piano_fingering import compute_piano_fingering, normalize_hand_size

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        take = find_take(p, tid)
        if take.get("state") != "done":
            raise HTTPException(400, "Chỉ hỗ trợ phân tích ngón tay cho bản phối đã hoàn tất.")
        midi_path = p.take_midi(tid)
        if not midi_path.is_file():
            raise HTTPException(404, "Không tìm thấy tệp MIDI của bản phối này.")

        h_size = normalize_hand_size(hand_size)
        orig_items, _, _, _ = _load_midi_elements(midi_path)
        note_dicts = [
            {"idx": n.orig_idx, "onset": n.onset, "duration": n.duration, "pitch": n.pitch, "velocity": n.velocity}
            for n in orig_items
        ]
        key_info = detect_musical_key(note_dicts)
        difficulty = evaluate_piano_difficulty(note_dicts, hand_size=h_size)
        fing = compute_piano_fingering(note_dicts, hand_size=h_size)
        compact_notes = [
            [
                round(float(n["onset"]), 3),
                round(float(n["duration"]), 3),
                int(n["pitch"]),
                int(n["velocity"]),
                str(n["hand"]),
                int(n["finger"]),
            ]
            for n in fing["notes"]
        ]
        return {
            "take_id": tid,
            "hand_size": h_size,
            "detected_key": key_info,
            "difficulty": difficulty,
            "fingering": {k: v for k, v in fing.items() if k != "notes"},
            "notes": compact_notes,
        }

    @app.get("/api/projects/{pid}/takes/{tid}/view")
    def get_take_view(pid: str, tid: str, request: Request):
        from .midi_view import cover_view

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        find_take(p, tid)
        path = p.take_midi(tid)
        if not path.is_file():
            raise HTTPException(404, "Bản phối này chưa tạo xong tệp MIDI.")
        return cover_view(path)

    # ------------------------------------------------------------ Smart MIDI Repair
    def _resolve_repair_target(p: Project, target: str, take_id: str | None):
        from .midi_view import source_view

        source_beats: list[float] | None = None
        source_chords: list[tuple[float, str]] | None = None
        if p.has_source:
            try:
                sv = source_view(p.source_path)
                source_beats = sv.get("beats") or None
                raw_chords = sv.get("chords") or []
                source_chords = [(float(c[0]), str(c[1])) for c in raw_chords if len(c) >= 2]
            except Exception:
                source_beats, source_chords = None, None

        if target == "source":
            if not p.has_source:
                raise HTTPException(404, "Project chưa có Source MIDI để sửa.")
            return p.source_path, True, p.dir / "source.orig.mid", None, source_beats, source_chords

        if not take_id:
            raise HTTPException(400, "Cần chọn một Take đã hoàn tất để sửa MIDI.")
        take = find_take(p, take_id)
        if take.get("state") != "done":
            raise HTTPException(400, "Chỉ hỗ trợ sửa MIDI cho Take đã tạo xong.")
        midi_path = p.take_midi(take_id)
        if not midi_path.is_file():
            raise HTTPException(404, "Không tìm thấy tệp MIDI của Take này.")
        return midi_path, False, p.take_dir(take_id) / "cover.orig.mid", take, source_beats, source_chords

    @app.post("/api/projects/{pid}/midi-repair/preview")
    def preview_project_midi_repair(pid: str, body: MidiRepairPreviewIn, request: Request):
        from .midi_repair import RepairOptions, preview_midi_repair

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        midi_path, _is_src, backup_path, _take, beats, chords = _resolve_repair_target(p, body.target, body.take_id)
        opts = RepairOptions.from_dict(body.options)
        res = preview_midi_repair(
            midi_path,
            opts,
            source_beats=beats,
            source_chords=chords,
            manual_deletes=body.manual_deletes,
            manual_keeps=body.manual_keeps,
            manual_updates=body.manual_updates,
            manual_adds=body.manual_adds,
        )
        res["has_backup"] = backup_path.is_file()
        return res

    @app.post("/api/projects/{pid}/midi-repair/apply")
    def apply_project_midi_repair(pid: str, body: MidiRepairApplyIn, request: Request):
        from .midi_repair import RepairOptions, write_repaired_midi

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        midi_path, is_src, backup_path, take, beats, chords = _resolve_repair_target(p, body.target, body.take_id)
        opts = RepairOptions.from_dict(body.options)
        mode = body.save_mode

        if mode == "new_take":
            if take is not None:
                base_label = (take.get("name") or f"Take {take['number']}").strip()
                base_params = take.get("params") or studio_params()
                base_model = take.get("model") or {"id": "smart-midi-repair", "label": "Smart MIDI Repair"}
                base_seed = int(take.get("seed") or 0)
            else:
                base_label = "Source MIDI"
                base_params = studio_params()
                base_model = {"id": "smart-midi-repair", "label": "Smart MIDI Repair"}
                base_seed = 0
            new_name = (body.name or f"{base_label} · Repaired").strip()[:80]
            record = {
                "params": base_params,
                "model": base_model,
                "seed": base_seed,
                "count": 1,
                "continue_from": None,
                "repaired_from": body.take_id or "source",
            }
            created = p.new_takes(1, record)[0]
            new_tid = created["id"]
            summary = write_repaired_midi(
                midi_path,
                p.take_midi(new_tid),
                opts,
                is_source_midi=False,
                metadata_source_path=p.source_path if p.has_source else midi_path,
                source_beats=beats,
                source_chords=chords,
                manual_deletes=body.manual_deletes,
                manual_keeps=body.manual_keeps,
                manual_updates=body.manual_updates,
                manual_adds=body.manual_adds,
            )
            p.update_take(
                new_tid,
                name=new_name,
                state="done",
                duration=summary["duration"],
                notes=summary["note_count"],
                metadata_copied=True,
                repair_summary=summary["actions"],
                repair_score=summary["scores"]["overall"],
            )
            media.sync_dir_async(p.take_dir(new_tid))
            return {"project": detail(p), "created_take_id": new_tid, "summary": summary}

        if mode == "overwrite_take":
            if is_src or take is None or not body.take_id:
                raise HTTPException(400, "Chế độ ghi đè Take chỉ áp dụng khi đang sửa Take.")
            if not backup_path.is_file():
                shutil.copy2(midi_path, backup_path)
            summary = write_repaired_midi(
                midi_path,
                midi_path,
                opts,
                is_source_midi=False,
                metadata_source_path=p.source_path if p.has_source else midi_path,
                source_beats=beats,
                source_chords=chords,
                manual_deletes=body.manual_deletes,
                manual_keeps=body.manual_keeps,
                manual_updates=body.manual_updates,
                manual_adds=body.manual_adds,
            )
            p.update_take(
                body.take_id,
                duration=summary["duration"],
                notes=summary["note_count"],
                metadata_copied=True,
                repair_summary=summary["actions"],
                repair_score=summary["scores"]["overall"],
            )
            media.sync_dir_async(p.take_dir(body.take_id))
            return {"project": detail(p), "updated_take_id": body.take_id, "has_backup": True, "summary": summary}

        if mode == "overwrite_source":
            if not is_src:
                raise HTTPException(400, "Chế độ ghi đè Source chỉ áp dụng khi đang sửa Source MIDI.")
            if not backup_path.is_file():
                shutil.copy2(midi_path, backup_path)
            summary = write_repaired_midi(
                midi_path,
                midi_path,
                opts,
                is_source_midi=True,
                source_beats=beats,
                source_chords=chords,
                manual_deletes=body.manual_deletes,
                manual_keeps=body.manual_keeps,
                manual_updates=body.manual_updates,
                manual_adds=body.manual_adds,
            )
            p.update(source={**(p.data.get("source") or {}), "created": now(), "repaired": True})
            media.put_file_async(midi_path)
            return {"project": detail(p), "has_backup": True, "summary": summary}

        raise HTTPException(400, f"Chế độ lưu không hợp lệ: {mode}")

    @app.post("/api/projects/{pid}/midi-repair/revert")
    def revert_project_midi_repair(pid: str, body: MidiRepairRevertIn, request: Request):
        from .midi_view import cover_view

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        midi_path, is_src, backup_path, take, _beats, _chords = _resolve_repair_target(p, body.target, body.take_id)
        if not backup_path.is_file():
            raise HTTPException(404, "Không có bản sao lưu gốc để khôi phục.")
        tmp = midi_path.with_suffix(".mid.tmp")
        shutil.copy2(backup_path, tmp)
        tmp.replace(midi_path)
        backup_path.unlink(missing_ok=True)
        if is_src:
            p.update(source={**(p.data.get("source") or {}), "created": now(), "repaired": False})
        elif take is not None and body.take_id:
            cv = cover_view(midi_path)
            p.update_take(body.take_id, duration=cv["duration"], notes=len(cv["notes"]), repair_summary=None, repair_score=None)
        media.put_file_async(midi_path)
        return {"project": detail(p), "reverted": True}

    # ------------------------------------------------------------ Adaptive Difficulty & Viterbi Auto-Fingering
    @app.get("/api/adaptive-difficulty/specs")
    def get_adaptive_difficulty_specs():
        from .adaptive_difficulty import DIFFICULTY_SPECS
        from .piano_fingering import VALID_HAND_SIZES

        return {
            "levels": list(DIFFICULTY_SPECS),
            "hand_sizes": [
                {"id": "small", "label": "Tay nhỏ (Small)", "desc": "Phù hợp học sinh / tầm tay gọn (~quãng 7–8)"},
                {"id": "medium", "label": "Tay vừa (Medium)", "desc": "Cỡ tay người trưởng thành tiêu chuẩn (~quãng 8–9)"},
                {"id": "large", "label": "Tay lớn (Large)", "desc": "Tầm tay rộng / nghệ sĩ biểu diễn (~quãng 9–10)"},
            ],
            "valid_hand_sizes": list(VALID_HAND_SIZES),
        }

    @app.post("/api/projects/{pid}/adaptive-difficulty/preview")
    def preview_project_adaptive_difficulty(pid: str, body: AdaptiveArrangePreviewIn, request: Request):
        from .adaptive_difficulty import ArrangeOptions, preview_adaptive_arrangement

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        midi_path, _is_src, _backup, _take, beats, chords = _resolve_repair_target(p, body.target, body.take_id)
        opts = ArrangeOptions.from_dict(body.model_dump())
        return preview_adaptive_arrangement(
            midi_path,
            opts,
            source_beats=beats,
            source_chords=chords,
        )

    @app.post("/api/projects/{pid}/adaptive-difficulty/apply")
    def apply_project_adaptive_difficulty(pid: str, body: AdaptiveArrangeApplyIn, request: Request):
        from .adaptive_difficulty import ArrangeOptions, DIFFICULTY_SPECS, write_adaptive_arrangement

        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        midi_path, _is_src, _backup, take, beats, chords = _resolve_repair_target(p, body.target, body.take_id)
        opts = ArrangeOptions.from_dict(body.model_dump())
        spec = next((s for s in DIFFICULTY_SPECS if s["id"] == opts.level), DIFFICULTY_SPECS[1])

        if take is not None:
            base_label = (take.get("name") or f"Take {take['number']}").strip()
            base_params = take.get("params") or dict(STUDIO_DEFAULTS)
            base_model = take.get("model") or {"id": "adaptive-difficulty", "label": "Adaptive Difficulty + Viterbi"}
            base_seed = int(take.get("seed") or 0)
        else:
            base_label = "Source MIDI"
            base_params = dict(STUDIO_DEFAULTS)
            base_model = {"id": "adaptive-difficulty", "label": "Adaptive Difficulty + Viterbi"}
            base_seed = 0

        short_level = {
            "beginner": "Nhập môn",
            "intermediate": "Trung cấp",
            "concert": "Biểu diễn",
            "vocal_accompaniment": "Đệm hát",
        }.get(opts.level, spec["label"])
        new_name = (body.name or f"{base_label} · {short_level}").strip()[:80]
        record = {
            "params": base_params,
            "model": base_model,
            "seed": base_seed,
            "count": 1,
            "continue_from": None,
            "arranged_from": body.take_id or "source",
            "difficulty_level": opts.level,
            "hand_size": opts.hand_size,
        }
        created = p.new_takes(1, record)[0]
        new_tid = created["id"]
        xml_path = p.take_dir(new_tid) / "score.musicxml"
        try:
            summary = write_adaptive_arrangement(
                midi_path,
                p.take_midi(new_tid),
                opts,
                title=f"{p.data['title']} — {new_name}",
                output_musicxml_path=xml_path,
                metadata_source_path=p.source_path if p.has_source else midi_path,
                source_beats=beats,
                source_chords=chords,
            )
        except Exception:
            p.delete_take(new_tid)
            raise

        diff = summary["difficulty"]
        xml_info = summary.get("musicxml") or {}
        p.update_take(
            new_tid,
            name=new_name,
            state="done",
            duration=summary["duration"],
            notes=summary["note_count"],
            metadata_copied=True,
            difficulty_level=opts.level,
            difficulty_score=diff["difficulty_score"],
            grade_label=diff["grade_label"],
            ergonomic_score=diff["fingering"]["ergonomic_score"],
            hand_size=opts.hand_size,
            target_key=summary["target_key"]["label_vi"],
            transpose_semitones=summary["transpose_semitones"],
            score={
                "state": "done",
                "error": None,
                "model": {
                    "id": "viterbi-instant-score",
                    "label": "Harmony Auralis · Viterbi Auto-Fingering Score",
                },
                "measures": xml_info.get("measures"),
                "created": now(),
                "hand_size": opts.hand_size,
                "fingering_enabled": opts.include_fingering,
                "ergonomic_score": diff["fingering"]["ergonomic_score"],
            },
        )
        media.sync_dir_async(p.take_dir(new_tid))
        return {"project": detail(p), "created_take_id": new_tid, "summary": summary}

    @app.post("/api/projects/{pid}/adaptive-difficulty/batch")
    def apply_project_adaptive_difficulty_batch(pid: str, body: AdaptiveArrangeBatchIn, request: Request):
        """Academy-exclusive: generate all 4 difficulty levels + 4 fingered MusicXML scores in one click."""
        from .adaptive_difficulty import ArrangeOptions, DIFFICULTY_SPECS, write_adaptive_arrangement

        user = resolve_request_user(request)
        ent = usage.get_user_entitlements(user)
        if not ent.get("batch_four_levels"):
            raise HTTPException(
                403,
                "Tính năng tạo trọn bộ học liệu 4 trình độ & 4 bản nhạc hàng loạt chỉ dành cho gói Học viện (Academy). "
                "Vui lòng nâng cấp gói Học viện để mở khóa (nạp lẻ credit không đổi gói).",
            )
        p = open_project(pid, user, check_access=True)
        midi_path, _is_src, _backup, take, beats, chords = _resolve_repair_target(p, body.target, body.take_id)

        if take is not None:
            base_label = (take.get("name") or f"Take {take['number']}").strip()
            base_params = take.get("params") or dict(STUDIO_DEFAULTS)
            base_model = take.get("model") or {"id": "adaptive-difficulty", "label": "Adaptive Difficulty + Viterbi"}
            base_seed = int(take.get("seed") or 0)
        else:
            base_label = "Source MIDI"
            base_params = dict(STUDIO_DEFAULTS)
            base_model = {"id": "adaptive-difficulty", "label": "Adaptive Difficulty + Viterbi"}
            base_seed = 0

        short_labels = {
            "beginner": "Nhập môn",
            "intermediate": "Trung cấp",
            "concert": "Biểu diễn",
            "vocal_accompaniment": "Đệm hát",
        }
        created_ids: list[str] = []
        created_takes: list[dict] = []
        try:
            for spec in DIFFICULTY_SPECS:
                lvl = str(spec["id"])
                opts = ArrangeOptions.from_dict(
                    {
                        "level": lvl,
                        "hand_size": body.hand_size,
                        "auto_transpose_easy_key": None,
                        "transpose_semitones": 0,
                        "include_fingering": body.include_fingering,
                    }
                )
                short_level = short_labels.get(opts.level, spec["label"])
                new_name = f"{base_label} · {short_level}".strip()[:80]
                record = {
                    "params": base_params,
                    "model": base_model,
                    "seed": base_seed,
                    "count": 1,
                    "continue_from": None,
                    "arranged_from": body.take_id or "source",
                    "difficulty_level": opts.level,
                    "hand_size": opts.hand_size,
                }
                created = p.new_takes(1, record)[0]
                new_tid = created["id"]
                created_ids.append(new_tid)
                xml_path = p.take_dir(new_tid) / "score.musicxml"
                summary = write_adaptive_arrangement(
                    midi_path,
                    p.take_midi(new_tid),
                    opts,
                    title=f"{p.data['title']} — {new_name}",
                    output_musicxml_path=xml_path,
                    metadata_source_path=p.source_path if p.has_source else midi_path,
                    source_beats=beats,
                    source_chords=chords,
                )
                diff = summary["difficulty"]
                xml_info = summary.get("musicxml") or {}
                p.update_take(
                    new_tid,
                    name=new_name,
                    state="done",
                    duration=summary["duration"],
                    notes=summary["note_count"],
                    metadata_copied=True,
                    difficulty_level=opts.level,
                    difficulty_score=diff["difficulty_score"],
                    grade_label=diff["grade_label"],
                    ergonomic_score=diff["fingering"]["ergonomic_score"],
                    hand_size=opts.hand_size,
                    target_key=summary["target_key"]["label_vi"],
                    transpose_semitones=summary["transpose_semitones"],
                    score={
                        "state": "done",
                        "error": None,
                        "model": {
                            "id": "viterbi-instant-score",
                            "label": "Harmony Auralis · Viterbi Auto-Fingering Score",
                        },
                        "measures": xml_info.get("measures"),
                        "created": now(),
                        "hand_size": opts.hand_size,
                        "fingering_enabled": opts.include_fingering,
                        "ergonomic_score": diff["fingering"]["ergonomic_score"],
                    },
                )
                media.sync_dir_async(p.take_dir(new_tid))
                created_takes.append(
                    {
                        "id": new_tid,
                        "name": new_name,
                        "level": opts.level,
                        "grade_label": diff["grade_label"],
                        "difficulty_score": diff["difficulty_score"],
                        "ergonomic_score": diff["fingering"]["ergonomic_score"],
                        "target_key": summary["target_key"]["label_vi"],
                    }
                )
        except Exception:
            for tid_rollback in created_ids:
                try:
                    p.delete_take(tid_rollback)
                except Exception:
                    pass
            raise

        return {"project": detail(p), "created_takes": created_takes, "count": len(created_takes)}

    # ------------------------------------------------------------ Phong cách (Styles)
    def style_view(style: dict) -> dict:
        view = {k: v for k, v in style.items() if k != "vector"}
        job = next((j for j in runner.jobs("") if j.kind == "style" and j.takes[0] == style["id"]), None)
        if job is not None and job.active:
            view.update(job=job.id, state=job.state, progress=job.progress, message=job.message)
        if job is not None:
            view["log"] = job.log[-40:]
        return view

    def favorite_takes(user: AuthUser | None = None) -> list[dict]:
        out = []
        for p in projects(root):
            if not can_view_owned_item(p.data.get("owner_id"), user):
                continue
            for take in p.takes():
                if take.get("favorite") and take["state"] == "done":
                    out.append(
                        {
                            "project": p.id,
                            "title": p.data["title"],
                            "take": take["id"],
                            "number": take["number"],
                            "name": take["name"],
                            "model": take["model"]["id"],
                            "channel": int(take["params"].get("channel") or 0),
                            "style": take["params"].get("style"),
                            "audio": p.audio_path is not None,
                        }
                    )
        return out

    @app.get("/api/styles")
    def list_styles(request: Request):
        user = resolve_request_user(request)
        visible_styles = [style_view(s) for s in styles.list() if can_view_owned_item(s.get("owner_id"), user)]
        return {"styles": visible_styles, "favorites": favorite_takes(user)}

    @app.post("/api/styles")
    def create_style(body: StyleIn, request: Request):
        user = resolve_request_user(request)
        try:
            entry = engine.entry(body.model)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if is_commercial_safe_mode() and is_non_commercial_model(entry.id, entry.spec, entry.kind):
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: không thể học phong cách trên trọng số nghiên cứu (CC BY-NC 4.0).",
            )
        favorites = [f for f in favorite_takes(user) if f["audio"]]
        if not favorites:
            raise HTTPException(400, "Chưa có bản phối yêu thích nào từ dự án có tệp âm thanh gốc.")
        numbered = [f for f in favorites if not f["style"]]
        init = [f["channel"] for f in numbered if f["model"] == entry.id] or [f["channel"] for f in numbered] or [0]
        if entry.num_channels:
            init = [c if c < entry.num_channels else 0 for c in init]
        name = body.name.strip() or f"Phong cách {len(styles.list()) + 1}"
        style = styles.create(
            name,
            {"id": entry.id, "label": entry.label},
            [{"project": f["project"], "take": f["take"]} for f in favorites],
            init,
            owner_id=user.user_id if user else None,
            owner_email=user.email if user else None,
        )
        try:
            submit_tracked_job("style", "", [style["id"]], user=user)
        except HTTPException:
            styles.delete(style["id"])
            raise
        return style_view(style)

    def find_style(sid: str, user: AuthUser | None = None, *, check_access: bool = False) -> dict:
        try:
            item = styles.get(sid)
        except KeyError as e:
            raise HTTPException(404, f"Không tìm thấy phong cách: {sid}") from e
        if check_access:
            assert_resource_access(item.get("owner_id"), user, "phong cách")
        return item

    @app.patch("/api/styles/{sid}")
    def rename_style(sid: str, body: StylePatch, request: Request):
        user = resolve_request_user(request)
        find_style(sid, user, check_access=True)
        if not body.name.strip():
            raise HTTPException(400, "Tên phong cách không được để trống.")
        return style_view(styles.update(sid, name=body.name.strip()))

    @app.delete("/api/styles/{sid}", status_code=204)
    def delete_style(sid: str, request: Request):
        user = resolve_request_user(request)
        find_style(sid, user, check_access=True)
        if any(j.kind == "style" and j.takes[0] == sid for j in runner.active_for("")):
            raise HTTPException(409, "Phong cách đang trong quá trình học, hãy dừng trước khi xóa.")
        styles.delete(sid)

    # ------------------------------------------------------------ Songscription
    def songscription_view(item: dict) -> dict:
        view = dict(item)
        sha1 = view.get("audio_sha1")
        if sha1:
            view["vocal_cached"] = songscriptions.cache.has_vocal(sha1)
            view["instrumental_cached"] = songscriptions.has_instrumental_audio(sha1)
            view["available_streams"] = songscriptions.cache.available_streams(sha1)
        job = next((j for j in runner.jobs("") if j.kind == "songscription" and j.takes[0] == item["id"]), None)
        if job is not None and job.active:
            view.update(job=job.id, state=job.state, progress=job.progress, message=job.message)
        if job is not None:
            view["log"] = job.log[-50:]
        return view

    def find_songscription(sid: str, user: AuthUser | None = None, *, check_access: bool = False) -> dict:
        try:
            item = songscriptions.get(sid)
        except KeyError as e:
            raise HTTPException(404, f"Không tìm thấy Songscription: {sid}") from e
        if check_access:
            assert_resource_access(item.get("owner_id"), user, "phiên Songscription")
        return item

    @app.get("/api/songscriptions")
    def list_songscriptions(request: Request):
        user = resolve_request_user(request)
        ent = usage.get_user_entitlements(user)
        visible = [songscription_view(item) for item in songscriptions.list() if can_view_owned_item(item.get("owner_id"), user)]
        owned_count = (
            sum(1 for item in songscriptions.list() if item.get("owner_id") == user.user_id)
            if user is not None
            else len(visible)
        )
        return {
            "models": list(SONGSCRIPTION_MODELS),
            "vocal_isolation_available": can_isolate_vocals(),
            "youtube_import_allowed": is_youtube_import_allowed(),
            "commercial_safe_mode": is_commercial_safe_mode(),
            "quota": {
                "used": owned_count,
                "limit": ent.get("max_songscriptions"),
                "plan": ent.get("plan"),
                "label": ent.get("label"),
            },
            "items": visible,
        }

    @app.post("/api/songscriptions")
    def create_songscription(
        request: Request,
        audio: Annotated[UploadFile | None, File()] = None,
        youtube: Annotated[str, Form()] = "",
        project_id: Annotated[str, Form()] = "",
        title: Annotated[str, Form()] = "",
        mode: Annotated[str, Form()] = "extract",
        lyrics_text: Annotated[str, Form()] = "",
        language: Annotated[str, Form()] = "auto",
        model: Annotated[str, Form()] = DEFAULT_MODEL_ID,
        isolate_vocals: Annotated[bool, Form()] = True,
    ):
        user = resolve_request_user(request)
        rate_limiter.check("uploads", client_identity(request, user))
        ent = usage.get_user_entitlements(user)
        max_ss = ent.get("max_songscriptions")
        if user is not None and not user.is_admin and max_ss is not None:
            owned_count = sum(1 for item in songscriptions.list() if item.get("owner_id") == user.user_id)
            if owned_count >= int(max_ss):
                raise HTTPException(
                    403,
                    f"Gói {ent['label']} hỗ trợ tối đa {max_ss} bài Songscription. "
                    "Hãy xóa bài cũ hoặc nâng cấp gói Pro Studio / Học viện để tách lời đa ngôn ngữ không giới hạn "
                    "(nạp lẻ credit không mở giới hạn gói).",
                )
        youtube = youtube.strip()
        project_id = project_id.strip()
        sources = sum([audio is not None, bool(youtube), bool(project_id)])
        if sources == 0:
            raise HTTPException(400, "Hãy chọn file âm thanh, dán link YouTube, hoặc chọn một Project có sẵn.")
        if sources > 1:
            raise HTTPException(400, "Chỉ chọn một nguồn âm thanh tại một thời điểm.")
        if youtube and not is_youtube_import_allowed():
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: đã tắt tải âm thanh từ link YouTube. Hãy tải lên tệp âm thanh bản quyền của bạn (MP3/WAV/FLAC) để dùng Songscription (Qwen3-ASR Apache-2.0).",
            )
        if mode == "align" and not lyrics_text.strip():
            raise HTTPException(400, "Vui lòng nhập hoặc dán lời bài hát khi ở chế độ Căn chỉnh lời (Lyrics Alignment).")

        uploaded_path: Path | None = None
        with tempfile.TemporaryDirectory(prefix="songscription-in-") as temp_dir:
            try:
                yt_url: str | None = None
                yt_id: str | None = None
                if project_id:
                    proj = open_project(project_id, user, check_access=True)
                    if proj.audio_path is None or not proj.audio_path.is_file():
                        raise HTTPException(400, "Project này không có tệp âm thanh gốc để trích xuất lời.")
                    source_audio = proj.audio_path
                    resolved_title = title.strip() or proj.data["title"]
                    yt_url = proj.data.get("youtube_url")
                    yt_id = proj.data.get("youtube_id") or extract_youtube_id(yt_url)
                    source_kind = "project"
                elif youtube:
                    try:
                        yt_url = normalize_youtube_url(youtube)
                        yt_id = extract_youtube_id(yt_url)
                        source_audio, video_title = download_youtube_audio(yt_url, Path(temp_dir))
                    except YouTubeImportError as exc:
                        raise HTTPException(exc.status_code, str(exc)) from exc
                    resolved_title = title.strip() or video_title
                    source_kind = "youtube"
                else:
                    assert audio is not None
                    uploaded_path = save_upload(audio, MEDIA_EXTS)
                    source_audio = uploaded_path
                    resolved_title = title.strip() or Path(uploaded_path.name).stem
                    source_kind = "upload"

                record = songscriptions.create(
                    resolved_title,
                    source_audio,
                    source_kind=source_kind,
                    project_id=project_id or None,
                    youtube_url=yt_url,
                    youtube_id=yt_id,
                    mode=mode,
                    lyrics_text=lyrics_text,
                    requested_language=language,
                    model_id=normalize_model_id(model),
                    isolate_vocals=isolate_vocals,
                    owner_id=user.user_id if user else None,
                    owner_email=user.email if user else None,
                )
            finally:
                if uploaded_path is not None and uploaded_path.is_relative_to(root / ".uploads"):
                    shutil.rmtree(uploaded_path.parent, ignore_errors=True)

        song_dur = record.get("duration") or probe_media_duration_sec(songscriptions.audio_path(record["id"]))
        try:
            submit_tracked_job(
                "songscription",
                "",
                [record["id"]],
                user=user,
                audio_duration_sec=song_dur,
                request=request,
            )
        except HTTPException:
            songscriptions.delete(record["id"])
            raise
        media.sync_dir_async(songscriptions.dir / record["id"])
        return songscription_view(songscriptions.get(record["id"]))

    @app.get("/api/songscriptions/{sid}")
    def get_songscription(sid: str, request: Request):
        user = resolve_request_user(request)
        return songscription_view(find_songscription(sid, user, check_access=True))

    @app.post("/api/songscriptions/{sid}/retry")
    def retry_songscription(sid: str, request: Request):
        user = resolve_request_user(request)
        cur = find_songscription(sid, user, check_access=True)
        if any(j.kind == "songscription" and j.takes[0] == sid for j in runner.active_for("")):
            raise HTTPException(409, "Tác vụ đang chạy.")
        songscriptions.update(
            sid,
            state="queued",
            mode="extract",
            model=normalize_model_id(cur.get("model")),
            isolate_vocals=True,
            error=None,
        )
        song_dur = cur.get("duration") or probe_media_duration_sec(songscriptions.audio_path(sid))
        try:
            submit_tracked_job("songscription", "", [sid], user=user, audio_duration_sec=song_dur, request=request)
        except HTTPException:
            songscriptions.update(sid, state=cur.get("state", "error"), error=cur.get("error"))
            raise
        return songscription_view(songscriptions.get(sid))

    @app.post("/api/songscriptions/{sid}/align")
    def align_existing_songscription(sid: str, body: SongscriptionAlignIn, request: Request):
        user = resolve_request_user(request)
        cur = find_songscription(sid, user, check_access=True)
        if not body.lyrics_text.strip():
            raise HTTPException(400, "Vui lòng nhập hoặc dán lời bài hát để căn chỉnh.")
        if any(j.kind == "songscription" and j.takes[0] == sid for j in runner.active_for("")):
            raise HTTPException(409, "Tác vụ đang chạy.")
        songscriptions.set_input_lyrics_text(sid, body.lyrics_text)
        songscriptions.update(
            sid,
            state="queued",
            mode="align",
            error=None,
            requested_language=body.language or "auto",
            model=normalize_model_id(body.model),
            isolate_vocals=bool(body.isolate_vocals),
        )
        song_dur = cur.get("duration") or probe_media_duration_sec(songscriptions.audio_path(sid))
        try:
            submit_tracked_job("songscription", "", [sid], user=user, audio_duration_sec=song_dur, request=request)
        except HTTPException:
            songscriptions.update(sid, state=cur.get("state", "done"), error=cur.get("error"))
            raise
        return songscription_view(songscriptions.get(sid))

    @app.patch("/api/songscriptions/{sid}")
    def update_songscription(sid: str, body: SongscriptionPatch, request: Request):
        user = resolve_request_user(request)
        find_songscription(sid, user, check_access=True)
        if body.segments is not None:
            saved = songscriptions.save_edited_segments(sid, body.segments, title=body.title)
            return songscription_view(saved)
        updates: dict = {}
        if body.title is not None and body.title.strip():
            updates["title"] = body.title.strip()
            updates["updated"] = now()
        if body.youtube_url is not None:
            raw_yt = body.youtube_url.strip()
            if not raw_yt:
                updates["youtube_url"] = None
                updates["youtube_id"] = None
            else:
                try:
                    norm_yt = normalize_youtube_url(raw_yt)
                except YouTubeImportError as exc:
                    raise HTTPException(exc.status_code, str(exc)) from exc
                updates["youtube_url"] = norm_yt
                updates["youtube_id"] = extract_youtube_id(norm_yt)
            updates["updated"] = now()
        return songscription_view(songscriptions.update(sid, **updates))

    @app.post("/api/songscriptions/{sid}/retranscribe-flagged")
    def retranscribe_flagged_songscription(sid: str, request: Request, body: SongscriptionRetranscribeIn | None = None):
        user = resolve_request_user(request)
        find_songscription(sid, user, check_access=True)
        if any(j.kind == "songscription" and j.takes[0] == sid for j in runner.active_for("")):
            raise HTTPException(409, "Phiên Songscription này đang chạy tác vụ khác, vui lòng đợi hoàn tất.")
        payload = body or SongscriptionRetranscribeIn()
        sync_job_id = f"rt-{uuid.uuid4().hex[:10]}"
        backend = detect_compute_backend()
        usage.reserve_credits(
            job_id=sync_job_id,
            user=user,
            job_kind="retranscribe",
            project_id=sid,
            compute_backend=backend,
        )
        usage.mark_started(sync_job_id, compute_backend=backend)
        t0 = time.monotonic()
        try:
            out = songscriptions.retranscribe_flagged(
                sid,
                segment_ids=payload.segment_ids,
                model_id=payload.model,
                language_override=payload.language,
            )
        except ValueError as e:
            usage.mark_finished(
                job_id=sync_job_id,
                status="error",
                duration_sec=time.monotonic() - t0,
                compute_backend=backend,
                error=str(e),
            )
            raise HTTPException(400, str(e)) from e
        except FileNotFoundError as e:
            usage.mark_finished(
                job_id=sync_job_id,
                status="error",
                duration_sec=time.monotonic() - t0,
                compute_backend=backend,
                error=str(e),
            )
            raise HTTPException(404, str(e)) from e
        except Exception as e:
            usage.mark_finished(
                job_id=sync_job_id,
                status="error",
                duration_sec=time.monotonic() - t0,
                compute_backend=backend,
                error=str(e),
            )
            raise
        usage.mark_finished(
            job_id=sync_job_id,
            status="done",
            duration_sec=time.monotonic() - t0,
            compute_backend=backend,
        )
        out["item"] = songscription_view(out["item"])
        return out

    @app.get("/api/songscriptions/{sid}/audio")
    def get_songscription_audio(sid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        audio_file = songscriptions.audio_path(sid)
        return serve_media(audio_file, not_found_msg="Không tìm thấy tệp âm thanh.", request=request)

    @app.get("/api/songscriptions/{sid}/vocal-audio")
    def get_songscription_vocal_audio(sid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        vocal_file = songscriptions.vocal_audio_path(sid)
        return serve_media(
            vocal_file,
            not_found_msg="Chưa có kênh giọng hát tách riêng trong bộ nhớ đệm cho phiên này.",
            media_type="audio/wav",
            headers={"Cache-Control": "no-cache"},
            request=request,
        )

    @app.get("/api/songscriptions/{sid}/instrumental-audio")
    def get_songscription_instrumental_audio(sid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        inst_file = songscriptions.instrumental_audio_path(sid, engine=engine)
        media_type = "audio/mpeg" if (inst_file is not None and inst_file.suffix.lower() == ".mp3") else "audio/wav"
        return serve_media(
            inst_file,
            not_found_msg="Chưa có kênh nhạc nền (Instrumental) tách riêng cho phiên này.",
            media_type=media_type,
            headers={"Cache-Control": "no-cache"},
            request=request,
        )

    @app.get("/api/songscriptions/{sid}/streams/{stream_id}/audio")
    def get_songscription_stream_audio(sid: str, stream_id: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        stream_file = songscriptions.stream_audio_path(sid, stream_id)
        return serve_media(
            stream_file,
            not_found_msg=f"Chưa có tệp âm thanh tách riêng cho luồng {stream_id}.",
            media_type="audio/wav",
            request=request,
        )

    @app.delete("/api/songscriptions/{sid}", status_code=204)
    def delete_songscription(sid: str, request: Request):
        user = resolve_request_user(request)
        find_songscription(sid, user, check_access=True)
        if any(j.kind == "songscription" and j.takes[0] == sid for j in runner.active_for("")):
            raise HTTPException(409, "Tác vụ đang chạy, hãy bấm dừng trước khi xóa.")
        s_dir = songscriptions.dir / sid
        r2_prefix = media.prefix_for_dir(s_dir)
        songscriptions.delete(sid)
        media.delete_prefix(s_dir, prefix_override=r2_prefix)

    # ------------------------------------------------------------ Tác vụ & Metering GPU / Credit
    @app.get("/api/jobs")
    def list_jobs(request: Request, project: str | None = None):
        user = resolve_request_user(request)
        return [j.to_dict() for j in runner.jobs(project) if can_view_owned_item(j.owner_id, user)]

    @app.delete("/api/jobs/{job_id}")
    def cancel_job(job_id: str, request: Request):
        user = resolve_request_user(request)
        existing = runner.get(job_id)
        if existing is None:
            raise HTTPException(404, f"Không tìm thấy tác vụ: {job_id}")
        assert_resource_access(existing.owner_id, user, "tác vụ")
        job = runner.cancel(job_id)
        if job is None:
            raise HTTPException(404, f"Không tìm thấy tác vụ: {job_id}")
        return job.to_dict()

    @app.get("/api/usage/me")
    def get_my_usage(request: Request):
        user = resolve_request_user(request, required=False)
        return usage.get_user_summary(user)

    @app.get("/api/usage/estimate")
    def get_usage_estimate(kind: str = "transcribe", count: int = 1, duration_sec: float | None = None):
        return estimate_job_credits(kind, count=count, duration_sec=duration_sec)

    # ------------------------------------------------------------ P1-01: Billing, VietQR & Payment Webhooks
    @app.get("/api/billing/catalog")
    def get_billing_catalog():
        return {
            "items": list(BILLING_CATALOG),
            "gateway": get_payment_gateway_config(),
            "credit_pricing": get_credit_pricing_meta(),
            "plan_entitlements": dict(PLAN_ENTITLEMENTS),
        }

    @app.post("/api/billing/orders")
    def create_billing_order(body: BillingOrderCreateIn, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        rate_limiter.check("uploads", client_identity(request, user))
        return usage.create_payment_order(user, body.sku)

    @app.get("/api/billing/orders")
    def list_billing_orders(request: Request, limit: int = 20):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return {"orders": usage.list_payment_orders(user, limit=limit)}

    @app.get("/api/billing/orders/{order_code}")
    def get_billing_order(order_code: str, request: Request, sync: bool = True):
        user = resolve_request_user(request, required=True)
        assert user is not None
        if sync:
            return usage.sync_payment_order_with_gateway(order_code, user=user)
        return usage.get_payment_order(order_code, user=user)

    @app.post("/api/billing/orders/sync-payos/{payos_order_code}")
    def sync_billing_order_by_payos_code(payos_order_code: int, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        order_code = usage.find_order_code_by_payos_code(payos_order_code)
        if not order_code:
            raise HTTPException(404, f"Không tìm thấy đơn PayOS: {payos_order_code}")
        return usage.sync_payment_order_with_gateway(order_code, user=user)

    @app.post("/api/billing/orders/{order_code}/cancel")
    def cancel_billing_order(order_code: str, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return usage.cancel_payment_order(order_code, user=user)

    @app.post("/api/billing/orders/{order_code}/simulate-paid")
    def simulate_billing_order_paid(order_code: str, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        gw = get_payment_gateway_config()
        if not gw["sandbox_enabled"]:
            raise HTTPException(
                403,
                "Chế độ mô phỏng thanh toán Sandbox đang tắt. Vui lòng chuyển khoản VietQR để hệ thống xác nhận tự động.",
            )
        return usage.confirm_payment_order(
            order_code,
            provider="sandbox",
            provider_tx_id=f"SBX-{uuid.uuid4().hex[:10].upper()}",
            expected_user_id=None if user.is_admin else user.user_id,
        )

    @app.post("/api/billing/webhooks/payos")
    async def payos_webhook(request: Request):
        """Official PayOS v2 webhook endpoint (verified with PAYOS_CHECKSUM_KEY sorted-key HMAC-SHA256)."""
        import json as _json

        payos_cfg = get_payos_config()
        if not payos_cfg.configured:
            raise HTTPException(503, "PayOS chưa được cấu hình PAYOS_CLIENT_ID / PAYOS_API_KEY / PAYOS_CHECKSUM_KEY.")
        raw_body = await request.body()
        try:
            payload = _json.loads(raw_body.decode("utf-8") or "{}")
        except ValueError as exc:
            raise HTTPException(400, "Payload webhook PayOS JSON không hợp lệ.") from exc
        if not isinstance(payload, dict):
            raise HTTPException(400, "Payload webhook PayOS phải là JSON object.")

        if not verify_payos_webhook_payload(payload, payos_cfg.checksum_key):
            raise HTTPException(401, "Chữ ký webhook PayOS không hợp lệ.")

        data = payload.get("data") or {}
        raw_payos_code = data.get("orderCode")
        desc = str(data.get("description") or "")

        # Official PayOS webhook-registration verification test payload (orderCode == 123)
        if str(raw_payos_code) == "123":
            return {"success": True, "ok": True, "verified": True, "test": True}

        order_code: str | None = None
        if raw_payos_code is not None:
            try:
                order_code = usage.find_order_code_by_payos_code(int(raw_payos_code))
            except (TypeError, ValueError):
                order_code = None
        if not order_code:
            order_code = extract_order_code_from_text(desc)

        raw_amount = data.get("amount")
        amount_vnd: int | None = None
        if raw_amount is not None:
            try:
                amount_vnd = int(round(float(raw_amount)))
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "Số tiền giao dịch PayOS không hợp lệ.") from exc

        if str(payload.get("code") or "") != "00" or (data.get("code") is not None and str(data.get("code")) != "00"):
            if order_code:
                fail_desc = str(data.get("desc") or payload.get("desc") or "Cổng thanh toán PayOS báo giao dịch không thành công.").strip()
                usage.notify_payment_failed(
                    order_code,
                    reason=fail_desc,
                    paid_amount_vnd=amount_vnd,
                )
            return {"success": True, "ok": True, "ignored": True, "reason": "non_success_code"}

        if not order_code:
            return {"success": True, "ok": True, "ignored": True, "reason": "order_not_found"}

        tx_id = str(data.get("reference") or data.get("paymentLinkId") or f"PAYOS-{raw_payos_code}").strip()
        result = usage.confirm_payment_order(
            order_code,
            amount_vnd=amount_vnd,
            provider_tx_id=tx_id,
            provider="payos",
        )
        return {"success": True, "ok": True, **result}

    @app.post("/api/billing/webhooks/payment")
    async def payment_webhook(request: Request):
        import json as _json

        gw = get_payment_gateway_config()
        if not gw["webhook_configured"]:
            raise HTTPException(503, "Webhook thanh toán chưa được cấu hình PAYMENT_WEBHOOK_SECRET.")
        raw_body = await request.body()
        if not verify_payment_webhook_signature(request.headers, raw_body):
            raise HTTPException(401, "Chữ ký hoặc khóa xác thực webhook thanh toán không hợp lệ.")
        try:
            payload = _json.loads(raw_body.decode("utf-8") or "{}")
        except ValueError as exc:
            raise HTTPException(400, "Payload webhook JSON không hợp lệ.") from exc
        if not isinstance(payload, dict):
            raise HTTPException(400, "Payload webhook phải là JSON object.")

        # Support SePay, PayOS (`data` nested object), and generic webhook payloads
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        transfer_type = str(data.get("transferType") or payload.get("transferType") or "").lower()
        if transfer_type == "out":
            return {"ok": True, "ignored": True, "reason": "outgoing_transfer"}

        raw_code = data.get("order_code") or payload.get("order_code")
        text_candidates = [
            raw_code,
            data.get("content"),
            data.get("description"),
            payload.get("content"),
            payload.get("description"),
        ]
        order_code = None
        for cand in text_candidates:
            if cand:
                extracted = extract_order_code_from_text(str(cand))
                if extracted:
                    order_code = extracted
                    break
        if not order_code:
            return {"ok": True, "ignored": True, "reason": "no_matching_order_code"}

        raw_amount = (
            data.get("transferAmount")
            or data.get("amount_vnd")
            or data.get("amount")
            or payload.get("transferAmount")
            or payload.get("amount_vnd")
            or payload.get("amount")
        )
        amount_vnd: int | None = None
        if raw_amount is not None:
            try:
                amount_vnd = int(round(float(raw_amount)))
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "Số tiền giao dịch không hợp lệ.") from exc

        tx_id = str(
            data.get("referenceCode")
            or data.get("reference")
            or data.get("transaction_id")
            or data.get("id")
            or payload.get("id")
            or ""
        ).strip()
        provider_name = str(data.get("gateway") or payload.get("provider") or "sepay").strip().lower() or "webhook"
        result = usage.confirm_payment_order(
            order_code,
            amount_vnd=amount_vnd,
            provider_tx_id=tx_id,
            provider=provider_name,
        )
        return {"ok": True, **result}

    @app.get("/api/billing/transactions")
    def list_billing_transactions(request: Request, limit: int = 40):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return {"transactions": usage.list_wallet_transactions(user, limit=limit)}

    @app.post("/api/billing/orders/{order_code}/refund-request")
    def create_billing_refund_request(order_code: str, body: RefundRequestCreateIn, request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        rate_limiter.check("uploads", client_identity(request, user))
        return usage.create_refund_request(
            user,
            order_code,
            reason=body.reason,
            bank_name=body.bank_name,
            bank_account_no=body.bank_account_no,
            bank_account_name=body.bank_account_name,
        )

    @app.get("/api/billing/refunds")
    def list_my_billing_refunds(request: Request, limit: int = 30):
        user = resolve_request_user(request, required=True)
        assert user is not None
        return {"refunds": usage.list_user_refund_requests(user, limit=limit)}

    @app.get("/api/storage/me")
    def get_my_storage(request: Request):
        user = resolve_request_user(request, required=True)
        assert user is not None
        summary_data = usage.get_user_summary(user)
        ent = summary_data.get("entitlements") or {}
        plan = str(ent.get("plan") or (summary_data.get("wallet") or {}).get("plan") or "free")
        return media.get_owner_usage(user.user_id, user.email, plan=plan)

    @app.get("/api/shares/me")
    def get_my_shares(request: Request):
        user = resolve_request_user(request, required=True)
        ent = usage.get_user_entitlements(user)
        return {
            "shares": usage.list_user_shares(user),
            "limit": ent.get("max_public_shares"),
            "plan": ent.get("plan"),
        }

    @app.get("/api/admin/usage")
    def get_admin_usage(request: Request):
        require_admin_user(request)
        return usage.get_admin_analytics()

    @app.post("/api/admin/wallets/{user_id}/credits")
    def admin_topup_wallet(user_id: int, body: AdminWalletTopupIn, request: Request):
        require_admin_user(request)
        return usage.topup_wallet(
            user_id,
            add_credits=body.add_credits,
            plan=body.plan,
            email=body.email,
        )

    @app.get("/api/admin/refunds")
    def admin_list_refunds(request: Request, status: str | None = None, limit: int = 100):
        require_admin_user(request)
        return {"refunds": usage.list_all_refund_requests(status=status, limit=limit)}

    @app.post("/api/admin/refunds/{refund_id}/approve")
    def admin_approve_refund(refund_id: int, body: AdminRefundApproveIn, request: Request):
        admin = require_admin_user(request)
        return usage.approve_refund_request(
            refund_id,
            admin,
            admin_note=body.admin_note,
            refund_tx_ref=body.refund_tx_ref,
            force_if_insufficient_credits=body.force_if_insufficient_credits,
        )

    @app.post("/api/admin/refunds/{refund_id}/reject")
    def admin_reject_refund(refund_id: int, body: AdminRefundRejectIn, request: Request):
        admin = require_admin_user(request)
        return usage.reject_refund_request(
            refund_id,
            admin,
            admin_note=body.admin_note,
        )

    @app.post("/api/admin/orders/{order_code}/refund")
    def admin_direct_refund_order(order_code: str, body: AdminRefundApproveIn, request: Request):
        admin = require_admin_user(request)
        return usage.direct_admin_refund_order(
            order_code,
            admin,
            admin_note=body.admin_note,
            refund_tx_ref=body.refund_tx_ref,
            force_if_insufficient_credits=body.force_if_insufficient_credits,
        )

    # ------------------------------------------------------------ AI Piano Coach History & Public Share Links
    @app.post("/api/practice/sessions")
    def save_practice_session(body: PracticeSessionIn, request: Request):
        user = resolve_request_user(request, required=False)
        saved = usage.record_practice_session(
            user=user,
            project_id=body.project_id,
            take_id=body.take_id,
            song_title=body.song_title,
            mode=body.mode,
            practice_hand=body.practice_hand,
            speed=body.speed,
            score_total=body.score_total,
            pitch_accuracy=body.pitch_accuracy,
            timing_accuracy=body.timing_accuracy,
            avg_timing_ms=body.avg_timing_ms,
            hits=body.hits,
            misses=body.misses,
            extra_notes=body.extra_notes,
            max_streak=body.max_streak,
            duration_sec=body.duration_sec,
            weak_spots=body.weak_spots,
        )
        history = usage.list_practice_sessions(user=user, project_id=body.project_id or None, limit=10)
        return {"session": saved, "summary": history["summary"], "sessions": history["sessions"]}

    @app.get("/api/practice/sessions")
    def get_practice_sessions(request: Request, project_id: str | None = None, limit: int = 15):
        user = resolve_request_user(request, required=False)
        return usage.list_practice_sessions(user=user, project_id=project_id, limit=limit)

    @app.post("/api/projects/{pid}/takes/{tid}/share")
    def create_take_share(pid: str, tid: str, request: Request):
        user = resolve_request_user(request)
        p = open_project(pid, user, check_access=True)
        take = find_take(p, tid)
        if take.get("state") != "done" or not p.take_midi(tid).is_file():
            raise HTTPException(400, "Chỉ có thể chia sẻ bản phối đã hoàn tất.")
        take_lbl = (take.get("name") or f"Take {take['number']}").strip()
        share = usage.create_or_get_share(
            project_id=pid,
            take_id=tid,
            user=user,
            title=p.data.get("title") or pid,
            subtitle=take_lbl,
            difficulty_level=take.get("difficulty_level"),
            difficulty_score=take.get("difficulty_score"),
            ergonomic_score=take.get("ergonomic_score"),
            hand_size=str(take.get("hand_size") or "medium"),
        )
        return share

    @app.delete("/api/shares/{token}", status_code=204)
    def revoke_take_share(token: str, request: Request):
        user = resolve_request_user(request)
        existing = usage.get_share(token, increment_views=False)
        if existing is None:
            raise HTTPException(404, "Không tìm thấy liên kết chia sẻ.")
        assert_resource_access(existing.get("owner_id"), user, "liên kết chia sẻ")
        usage.delete_share(token)

    @app.get("/api/public/shares/{token}")
    def get_public_share(token: str, request: Request):
        """Public read-only playback & practice payload for a shared Piano Take (no login required)."""
        from .midi_view import cover_view, source_view
        from .piano_fingering import annotate_musicxml_with_fingering, normalize_hand_size

        rate_limiter.check("public_share", client_identity(request, None))
        share = usage.get_share(token, increment_views=True)
        if share is None:
            raise HTTPException(404, "Liên kết chia sẻ không tồn tại hoặc đã bị thu hồi.")
        pid = share["project_id"]
        tid = share["take_id"]
        p = open_project(pid, None, check_access=False)
        take = find_take(p, tid)
        midi_path = p.take_midi(tid)
        if take.get("state") != "done" or not midi_path.is_file():
            raise HTTPException(404, "Bản phối được chia sẻ không còn tồn tại.")

        cover = cover_view(midi_path)
        src_view = source_view(p.source_path) if p.has_source else None
        musicxml: str | None = None
        score_file = p.take_dir(tid) / "score.musicxml"
        h_size = normalize_hand_size(share.get("hand_size") or take.get("hand_size") or "medium")
        if score_file.is_file():
            try:
                musicxml, _ = annotate_musicxml_with_fingering(
                    score_file.read_text(encoding="utf-8"),
                    hand_size=h_size,
                    include_fingering=True,
                )
            except Exception:
                musicxml = None

        owner_email = str(share.get("owner_email") or "")
        author_label = owner_email.split("@", 1)[0] if "@" in owner_email else (owner_email or "Harmony Auralis")
        return {
            "share": {
                "token": share["token"],
                "title": share["title"],
                "subtitle": share["subtitle"],
                "author": author_label,
                "difficulty_level": share.get("difficulty_level"),
                "difficulty_score": share.get("difficulty_score"),
                "ergonomic_score": share.get("ergonomic_score"),
                "hand_size": h_size,
                "views": share["views"],
                "created_at": share["created_at"],
            },
            "cover": cover,
            "source": {
                "beats": src_view.get("beats", []) if src_view else [],
                "downbeats": src_view.get("downbeats", []) if src_view else [],
                "chords": src_view.get("chords", []) if src_view else [],
            },
            "musicxml": musicxml,
        }

    # ------------------------------------------------------------ 画面
    @app.exception_handler(ValueError)
    def value_error(_, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    frontend_dist = Path(__file__).resolve().parents[3] / "music-frontend" / "dist"

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        """Serve built Expo web frontend if present; otherwise redirect to FastAPI /docs."""
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        if not (frontend_dist / "index.html").is_file():
            return RedirectResponse("/docs")
        file = (frontend_dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(frontend_dist.resolve()):
            return FileResponse(file)
        return FileResponse(frontend_dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def _attachment(name: str) -> str:
    return f"attachment; filename*=UTF-8''{quote(name)}"

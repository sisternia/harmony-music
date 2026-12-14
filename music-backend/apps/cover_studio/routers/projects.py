"""Health, engine config, projects, source media/transcribe, and style routes."""

from __future__ import annotations

import hmac
import os
import shutil
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import PlainTextResponse

from ..auth_guard import (
    AuthUser,
    assert_resource_access,
    can_view_owned_item,
    client_identity,
    get_compliance_profile,
    is_auth_required,
    is_commercial_safe_mode,
    is_non_commercial_model,
    is_youtube_import_allowed,
    require_admin_user,
    resolve_request_user,
)
from ..project import Project, projects, safe_name
from ..schemas import (
    API_VERSION,
    AUDIO_EXTS,
    MIDI_EXTS,
    ProjectPatch,
    StyleIn,
    StylePatch,
    studio_params,
)
from ..usage_store import get_credit_pricing_meta
from ..youtube import YouTubeImportError, extract_youtube_id, normalize_youtube_url
from .context import AppContext


def build_projects_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    # ------------------------------------------------------------ Health & Config
    @router.get("/healthz")
    def healthz():
        server_status = ctx.usage.get_server_status()
        db_health = ctx.db.healthcheck()
        queue_health = (
            ctx.redis_broker.healthcheck()
            if ctx.redis_broker is not None
            else {"ok": True, "backend": ctx.runner.queue_backend}
        )
        return {
            "status": "ok" if db_health.get("ok") else "degraded",
            "service": "cover-studio",
            "api_version": API_VERSION,
            "compute_backend": ctx.detect_compute_backend(),
            "storage_backend": ctx.media.backend_name,
            "database_backend": ctx.db.backend,
            "database": db_health,
            "queue_backend": ctx.runner.queue_backend,
            "queue": queue_health,
            "worker_mode": ctx.runner.worker_mode,
            "worker_concurrency": ctx.runner.concurrency,
            "rate_limit_backend": ctx.rate_limiter.backend_name,
            "commercial_safe_mode": is_commercial_safe_mode(),
            "observability": ctx.monitor.integrations_status(),
            "server_status": server_status,
        }

    @router.get("/metrics", include_in_schema=False)
    def prometheus_metrics(request: Request):
        """Prometheus-compatible metrics endpoint guarded by METRICS_TOKEN or Admin JWT."""
        expected_token = os.environ.get("METRICS_TOKEN", "").strip()
        authorized = False
        if expected_token:
            auth_hdr = (request.headers.get("authorization") or "").strip()
            bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else ""
            query_tok = (request.query_params.get("token") or "").strip()
            candidate = bearer or query_tok
            if candidate and hmac.compare_digest(candidate, expected_token):
                authorized = True
        if not authorized:
            require_admin_user(request)
        payload = ctx.monitor.render_prometheus(active_jobs=ctx.runner.active_jobs())
        return PlainTextResponse(payload, media_type="text/plain; version=0.0.4; charset=utf-8")

    @router.get("/api/system/status")
    def system_status():
        return ctx.usage.get_server_status()

    @router.get("/api/config")
    def config():
        desc = ctx.engine.describe()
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
            "tsumugi": ctx.can_transcribe_audio(),
            "defaults": studio_params(),
            "busy": any(j.active for j in ctx.runner.jobs()),
            "api_version": API_VERSION,
            "auth_required": is_auth_required(),
            "compute_backend": ctx.detect_compute_backend(),
            "storage_backend": ctx.media.backend_name,
            "storage_bucket": ctx.media.bucket_name,
            "database_backend": ctx.db.backend,
            "queue_backend": ctx.runner.queue_backend,
            "worker_mode": ctx.runner.worker_mode,
            "worker_concurrency": ctx.runner.concurrency,
            "commercial_safe_mode": commercial_safe,
            "youtube_import_allowed": is_youtube_import_allowed(),
            "compliance": get_compliance_profile(),
            "credit_pricing": get_credit_pricing_meta(),
            "server_status": ctx.usage.get_server_status(),
        }

    @router.post("/api/engine/unload")
    def unload(request: Request):
        user = resolve_request_user(request)
        if is_auth_required() or user is not None:
            if user is None or not user.is_admin:
                raise HTTPException(403, "Chỉ Quản trị viên (Admin) mới được phép giải phóng VRAM máy chủ.")
        if any(j.state == "running" for j in ctx.runner.jobs()):
            raise HTTPException(409, "Đang có tác vụ chạy, không thể giải phóng VRAM lúc này.")
        ctx.engine.unload()
        return ctx.engine.describe()

    # ------------------------------------------------------------ Projects
    @router.get("/api/projects")
    def list_projects(request: Request):
        user = resolve_request_user(request)
        return [
            ctx.summary(p)
            for p in projects(ctx.root, metadata_store=ctx.metadata)
            if can_view_owned_item(p.data.get("owner_id"), user)
        ]

    @router.post("/api/projects")
    def create_project(
        request: Request,
        audio: Annotated[UploadFile | None, File()] = None,
        midi: Annotated[UploadFile | None, File()] = None,
        title: Annotated[str, Form()] = "",
        youtube: Annotated[str, Form()] = "",
    ):
        """Create from an audio file, MIDI file, or one YouTube video."""
        user = resolve_request_user(request)
        ctx.rate_limiter.check("uploads", client_identity(request, user))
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
        if midi is None and not ctx.can_transcribe_audio():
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
                        audio_path, video_title = ctx.download_youtube_audio(yt_url, Path(temp_dir))
                    except YouTubeImportError as exc:
                        raise HTTPException(exc.status_code, str(exc)) from exc
                else:
                    audio_path = ctx.save_upload(audio, AUDIO_EXTS) if audio is not None else None
                    midi_path = ctx.save_upload(midi, MIDI_EXTS) if midi is not None else None
                name = title.strip() or video_title or Path((audio_path or midi_path).name).stem
                p = Project.create(
                    ctx.root,
                    name,
                    audio_path,
                    midi_path,
                    youtube_url=yt_url,
                    youtube_id=yt_id,
                    owner_id=user.user_id if user else None,
                    owner_email=user.email if user else None,
                    metadata_store=ctx.metadata,
                )
            finally:
                for path in (audio_path, midi_path):
                    if path is not None and path.is_relative_to(ctx.root / ".uploads"):
                        shutil.rmtree(path.parent, ignore_errors=True)
        if midi_path is None:
            try:
                ctx.submit_transcribe(p, user=user)
            except HTTPException:
                p.delete()
                raise
        ctx.media.sync_dir_async(p.dir)
        return ctx.detail(p)

    @router.get("/api/projects/{pid}")
    def get_project(pid: str, request: Request):
        user = resolve_request_user(request)
        return ctx.detail(ctx.open_project(pid, user, check_access=True))

    @router.patch("/api/projects/{pid}")
    def update_project(pid: str, body: ProjectPatch, request: Request):
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        if body.title is not None and body.title.strip():
            p.update(title=body.title.strip())
        return ctx.detail(p)

    @router.delete("/api/projects/{pid}", status_code=204)
    def delete_project(pid: str, request: Request):
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        if ctx.runner.active_for(pid):
            raise HTTPException(409, "Dự án đang có tác vụ chạy hoặc chờ xử lý, hãy dừng trước khi xóa.")
        p_dir = p.dir
        r2_prefix = ctx.media.prefix_for_dir(p_dir)
        p.delete()
        ctx.media.delete_prefix(p_dir, prefix_override=r2_prefix)
        ctx.runner.forget(pid)

    # ------------------------------------------------------------ Source Audio & MIDI
    @router.post("/api/projects/{pid}/transcribe")
    def transcribe(pid: str, request: Request):
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        if any(j.kind == "transcribe" for j in ctx.runner.active_for(pid)):
            raise HTTPException(409, "Đang tiến hành phân tích bản nhạc này.")
        ctx.submit_transcribe(p, user=user)
        return ctx.detail(p)

    @router.get("/api/projects/{pid}/transcribe/live")
    def transcribe_live(pid: str, request: Request, since: int = 0):
        user = resolve_request_user(request)
        ctx.open_project(pid, user, check_access=True)
        job = next((j for j in ctx.runner.jobs(pid) if j.kind == "transcribe"), None)
        if job is None:
            return {"seq": 0, "events": [], "stems": [], "stage": None, "active": False}
        live_payload = ctx.runner.live_state(job.id, since)
        if live_payload is None:
            return {"seq": 0, "events": [], "stems": [], "stage": None, "active": job.active}
        return live_payload

    @router.put("/api/projects/{pid}/source")
    def upload_source(pid: str, request: Request, midi: Annotated[UploadFile, File()]):
        user = resolve_request_user(request)
        ctx.rate_limiter.check("uploads", client_identity(request, user))
        p = ctx.open_project(pid, user, check_access=True)
        if any(j.kind == "transcribe" for j in ctx.runner.active_for(pid)):
            raise HTTPException(409, "Không thể thay MIDI gốc khi đang phân tích bản nhạc.")
        path = ctx.save_upload(midi, MIDI_EXTS)
        try:
            p.set_source(path, "upload")
        finally:
            shutil.rmtree(path.parent, ignore_errors=True)
        ctx.media.put_file_async(p.source_path)
        return ctx.detail(p)

    @router.get("/api/projects/{pid}/audio")
    def get_audio(pid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        p = ctx.open_project(pid, user, check_access=True)
        return ctx.serve_media(p.audio_path, not_found_msg="Dự án không có tệp âm thanh gốc.", request=request)

    @router.get("/api/projects/{pid}/source.mid")
    def get_source_midi(pid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        p = ctx.open_project(pid, user, check_access=True)
        if not p.has_source and ctx.media.ensure_local(p.source_path) is None:
            raise HTTPException(404, "Chưa có tệp MIDI gốc cho dự án này.")
        return ctx.serve_media(
            p.source_path,
            not_found_msg="Chưa có tệp MIDI gốc cho dự án này.",
            media_type="audio/midi",
            filename=f"{safe_name(p.data['title'])}_source.mid",
            request=request,
        )

    @router.get("/api/projects/{pid}/source/view")
    def get_source_view(pid: str, request: Request):
        from ..midi_view import source_view

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        if not p.has_source:
            raise HTTPException(404, "Chưa có tệp MIDI gốc cho dự án này.")
        return source_view(p.source_path)

    # ------------------------------------------------------------ Styles
    def style_view(style: dict) -> dict:
        view = {k: v for k, v in style.items() if k != "vector"}
        job = next((j for j in ctx.runner.jobs("") if j.kind == "style" and j.takes[0] == style["id"]), None)
        if job is not None and job.active:
            view.update(job=job.id, state=job.state, progress=job.progress, message=job.message)
        if job is not None:
            view["log"] = job.log[-40:]
        return view

    def favorite_takes(user: AuthUser | None = None) -> list[dict]:
        out = []
        for p in projects(ctx.root, metadata_store=ctx.metadata):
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

    def find_style(sid: str, user: AuthUser | None = None, *, check_access: bool = False) -> dict:
        try:
            item = ctx.styles.get(sid)
        except KeyError as e:
            raise HTTPException(404, f"Không tìm thấy phong cách: {sid}") from e
        if check_access:
            assert_resource_access(item.get("owner_id"), user, "phong cách")
        return item

    @router.get("/api/styles")
    def list_styles(request: Request):
        user = resolve_request_user(request)
        visible_styles = [style_view(s) for s in ctx.styles.list() if can_view_owned_item(s.get("owner_id"), user)]
        return {"styles": visible_styles, "favorites": favorite_takes(user)}

    @router.post("/api/styles")
    def create_style(body: StyleIn, request: Request):
        user = resolve_request_user(request)
        try:
            entry = ctx.engine.entry(body.model)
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
        name = body.name.strip() or f"Phong cách {len(ctx.styles.list()) + 1}"
        style = ctx.styles.create(
            name,
            {"id": entry.id, "label": entry.label},
            [{"project": f["project"], "take": f["take"]} for f in favorites],
            init,
            owner_id=user.user_id if user else None,
            owner_email=user.email if user else None,
        )
        try:
            ctx.submit_tracked_job("style", "", [style["id"]], user=user)
        except HTTPException:
            ctx.styles.delete(style["id"])
            raise
        return style_view(style)

    @router.patch("/api/styles/{sid}")
    def rename_style(sid: str, body: StylePatch, request: Request):
        user = resolve_request_user(request)
        find_style(sid, user, check_access=True)
        if not body.name.strip():
            raise HTTPException(400, "Tên phong cách không được để trống.")
        return style_view(ctx.styles.update(sid, name=body.name.strip()))

    @router.delete("/api/styles/{sid}", status_code=204)
    def delete_style(sid: str, request: Request):
        user = resolve_request_user(request)
        find_style(sid, user, check_access=True)
        if any(j.kind == "style" and j.takes[0] == sid for j in ctx.runner.active_for("")):
            raise HTTPException(409, "Phong cách đang trong quá trình học, hãy dừng trước khi xóa.")
        ctx.styles.delete(sid)

    return router


"""Songscription (multilingual lyrics extraction, forced alignment & stem audio) routes."""

from __future__ import annotations

import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from ..auth_guard import (
    AuthUser,
    assert_resource_access,
    can_view_owned_item,
    client_identity,
    is_commercial_safe_mode,
    is_youtube_import_allowed,
    resolve_request_user,
)
from ..music_asr_engine import DEFAULT_MODEL_ID, normalize_model_id
from ..project import now
from ..schemas import (
    MEDIA_EXTS,
    SongscriptionAlignIn,
    SongscriptionPatch,
    SongscriptionRetranscribeIn,
)
from ..songscription import SONGSCRIPTION_MODELS
from ..usage_store import probe_media_duration_sec
from ..youtube import YouTubeImportError, extract_youtube_id, normalize_youtube_url
from .context import AppContext


def build_songscriptions_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    def songscription_view(item: dict) -> dict:
        view = dict(item)
        sha1 = view.get("audio_sha1")
        if sha1:
            view["vocal_cached"] = ctx.songscriptions.cache.has_vocal(sha1)
            view["instrumental_cached"] = ctx.songscriptions.has_instrumental_audio(sha1)
            view["available_streams"] = ctx.songscriptions.cache.available_streams(sha1)
        job = next((j for j in ctx.runner.jobs("") if j.kind == "songscription" and j.takes[0] == item["id"]), None)
        if job is not None and job.active:
            view.update(job=job.id, state=job.state, progress=job.progress, message=job.message)
        if job is not None:
            view["log"] = job.log[-50:]
        return view

    def find_songscription(sid: str, user: AuthUser | None = None, *, check_access: bool = False) -> dict:
        try:
            item = ctx.songscriptions.get(sid)
        except KeyError as e:
            raise HTTPException(404, f"Không tìm thấy Songscription: {sid}") from e
        if check_access:
            assert_resource_access(item.get("owner_id"), user, "phiên Songscription")
        return item

    @router.get("/api/songscriptions")
    def list_songscriptions(request: Request):
        user = resolve_request_user(request)
        ent = ctx.usage.get_user_entitlements(user)
        visible = [
            songscription_view(item)
            for item in ctx.songscriptions.list()
            if can_view_owned_item(item.get("owner_id"), user)
        ]
        owned_count = (
            sum(1 for item in ctx.songscriptions.list() if item.get("owner_id") == user.user_id)
            if user is not None
            else len(visible)
        )
        return {
            "models": list(SONGSCRIPTION_MODELS),
            "vocal_isolation_available": ctx.can_isolate_vocals(),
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

    @router.post("/api/songscriptions")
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
        ctx.rate_limiter.check("uploads", client_identity(request, user))
        ent = ctx.usage.get_user_entitlements(user)
        max_ss = ent.get("max_songscriptions")
        if user is not None and not user.is_admin and max_ss is not None:
            owned_count = sum(1 for item in ctx.songscriptions.list() if item.get("owner_id") == user.user_id)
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
                    proj = ctx.open_project(project_id, user, check_access=True)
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
                        source_audio, video_title = ctx.download_youtube_audio(yt_url, Path(temp_dir))
                    except YouTubeImportError as exc:
                        raise HTTPException(exc.status_code, str(exc)) from exc
                    resolved_title = title.strip() or video_title
                    source_kind = "youtube"
                else:
                    assert audio is not None
                    uploaded_path = ctx.save_upload(audio, MEDIA_EXTS)
                    source_audio = uploaded_path
                    resolved_title = title.strip() or Path(uploaded_path.name).stem
                    source_kind = "upload"

                record = ctx.songscriptions.create(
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
                if uploaded_path is not None and uploaded_path.is_relative_to(ctx.root / ".uploads"):
                    shutil.rmtree(uploaded_path.parent, ignore_errors=True)

        song_dur = record.get("duration") or probe_media_duration_sec(ctx.songscriptions.audio_path(record["id"]))
        try:
            ctx.submit_tracked_job(
                "songscription",
                "",
                [record["id"]],
                user=user,
                audio_duration_sec=song_dur,
                request=request,
            )
        except HTTPException:
            ctx.songscriptions.delete(record["id"])
            raise
        ctx.media.sync_dir_async(ctx.songscriptions.dir / record["id"])
        return songscription_view(ctx.songscriptions.get(record["id"]))

    @router.get("/api/songscriptions/{sid}")
    def get_songscription(sid: str, request: Request):
        user = resolve_request_user(request)
        return songscription_view(find_songscription(sid, user, check_access=True))

    @router.post("/api/songscriptions/{sid}/retry")
    def retry_songscription(sid: str, request: Request):
        user = resolve_request_user(request)
        cur = find_songscription(sid, user, check_access=True)
        if any(j.kind == "songscription" and j.takes[0] == sid for j in ctx.runner.active_for("")):
            raise HTTPException(409, "Tác vụ đang chạy.")
        ctx.songscriptions.update(
            sid,
            state="queued",
            mode="extract",
            model=normalize_model_id(cur.get("model")),
            isolate_vocals=True,
            error=None,
        )
        song_dur = cur.get("duration") or probe_media_duration_sec(ctx.songscriptions.audio_path(sid))
        try:
            ctx.submit_tracked_job("songscription", "", [sid], user=user, audio_duration_sec=song_dur, request=request)
        except HTTPException:
            ctx.songscriptions.update(sid, state=cur.get("state", "error"), error=cur.get("error"))
            raise
        return songscription_view(ctx.songscriptions.get(sid))

    @router.post("/api/songscriptions/{sid}/align")
    def align_existing_songscription(sid: str, body: SongscriptionAlignIn, request: Request):
        user = resolve_request_user(request)
        cur = find_songscription(sid, user, check_access=True)
        if not body.lyrics_text.strip():
            raise HTTPException(400, "Vui lòng nhập hoặc dán lời bài hát để căn chỉnh.")
        if any(j.kind == "songscription" and j.takes[0] == sid for j in ctx.runner.active_for("")):
            raise HTTPException(409, "Tác vụ đang chạy.")
        ctx.songscriptions.set_input_lyrics_text(sid, body.lyrics_text)
        ctx.songscriptions.update(
            sid,
            state="queued",
            mode="align",
            error=None,
            requested_language=body.language or "auto",
            model=normalize_model_id(body.model),
            isolate_vocals=bool(body.isolate_vocals),
        )
        song_dur = cur.get("duration") or probe_media_duration_sec(ctx.songscriptions.audio_path(sid))
        try:
            ctx.submit_tracked_job("songscription", "", [sid], user=user, audio_duration_sec=song_dur, request=request)
        except HTTPException:
            ctx.songscriptions.update(sid, state=cur.get("state", "done"), error=cur.get("error"))
            raise
        return songscription_view(ctx.songscriptions.get(sid))

    @router.patch("/api/songscriptions/{sid}")
    def update_songscription(sid: str, body: SongscriptionPatch, request: Request):
        user = resolve_request_user(request)
        find_songscription(sid, user, check_access=True)
        if body.segments is not None:
            saved = ctx.songscriptions.save_edited_segments(sid, body.segments, title=body.title)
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
        return songscription_view(ctx.songscriptions.update(sid, **updates))

    @router.post("/api/songscriptions/{sid}/retranscribe-flagged")
    def retranscribe_flagged_songscription(sid: str, request: Request, body: SongscriptionRetranscribeIn | None = None):
        user = resolve_request_user(request)
        find_songscription(sid, user, check_access=True)
        if any(j.kind == "songscription" and j.takes[0] == sid for j in ctx.runner.active_for("")):
            raise HTTPException(409, "Phiên Songscription này đang chạy tác vụ khác, vui lòng đợi hoàn tất.")
        payload = body or SongscriptionRetranscribeIn()
        sync_job_id = f"rt-{uuid.uuid4().hex[:10]}"
        backend = ctx.detect_compute_backend()
        ctx.usage.reserve_credits(
            job_id=sync_job_id,
            user=user,
            job_kind="retranscribe",
            project_id=sid,
            compute_backend=backend,
        )
        ctx.usage.mark_started(sync_job_id, compute_backend=backend)
        t0 = time.monotonic()
        try:
            out = ctx.songscriptions.retranscribe_flagged(
                sid,
                segment_ids=payload.segment_ids,
                model_id=payload.model,
                language_override=payload.language,
            )
        except ValueError as e:
            ctx.usage.mark_finished(
                job_id=sync_job_id,
                status="error",
                duration_sec=time.monotonic() - t0,
                compute_backend=backend,
                error=str(e),
            )
            raise HTTPException(400, str(e)) from e
        except FileNotFoundError as e:
            ctx.usage.mark_finished(
                job_id=sync_job_id,
                status="error",
                duration_sec=time.monotonic() - t0,
                compute_backend=backend,
                error=str(e),
            )
            raise HTTPException(404, str(e)) from e
        except Exception as e:
            ctx.usage.mark_finished(
                job_id=sync_job_id,
                status="error",
                duration_sec=time.monotonic() - t0,
                compute_backend=backend,
                error=str(e),
            )
            raise
        ctx.usage.mark_finished(
            job_id=sync_job_id,
            status="done",
            duration_sec=time.monotonic() - t0,
            compute_backend=backend,
        )
        out["item"] = songscription_view(out["item"])
        return out

    @router.get("/api/songscriptions/{sid}/audio")
    def get_songscription_audio(sid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        audio_file = ctx.songscriptions.audio_path(sid)
        return ctx.serve_media(audio_file, not_found_msg="Không tìm thấy tệp âm thanh.", request=request)

    @router.get("/api/songscriptions/{sid}/vocal-audio")
    def get_songscription_vocal_audio(sid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        vocal_file = ctx.songscriptions.vocal_audio_path(sid)
        return ctx.serve_media(
            vocal_file,
            not_found_msg="Chưa có kênh giọng hát tách riêng trong bộ nhớ đệm cho phiên này.",
            media_type="audio/wav",
            headers={"Cache-Control": "no-cache"},
            request=request,
        )

    @router.get("/api/songscriptions/{sid}/instrumental-audio")
    def get_songscription_instrumental_audio(sid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        inst_file = ctx.songscriptions.instrumental_audio_path(sid, engine=ctx.engine)
        media_type = "audio/mpeg" if (inst_file is not None and inst_file.suffix.lower() == ".mp3") else "audio/wav"
        return ctx.serve_media(
            inst_file,
            not_found_msg="Chưa có kênh nhạc nền (Instrumental) tách riêng cho phiên này.",
            media_type=media_type,
            headers={"Cache-Control": "no-cache"},
            request=request,
        )

    @router.get("/api/songscriptions/{sid}/streams/{stream_id}/audio")
    def get_songscription_stream_audio(sid: str, stream_id: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        find_songscription(sid, user, check_access=True)
        stream_file = ctx.songscriptions.stream_audio_path(sid, stream_id)
        return ctx.serve_media(
            stream_file,
            not_found_msg=f"Chưa có tệp âm thanh tách riêng cho luồng {stream_id}.",
            media_type="audio/wav",
            request=request,
        )

    @router.delete("/api/songscriptions/{sid}", status_code=204)
    def delete_songscription(sid: str, request: Request):
        user = resolve_request_user(request)
        find_songscription(sid, user, check_access=True)
        if any(j.kind == "songscription" and j.takes[0] == sid for j in ctx.runner.active_for("")):
            raise HTTPException(409, "Tác vụ đang chạy, hãy bấm dừng trước khi xóa.")
        s_dir = ctx.songscriptions.dir / sid
        r2_prefix = ctx.media.prefix_for_dir(s_dir)
        ctx.songscriptions.delete(sid)
        ctx.media.delete_prefix(s_dir, prefix_override=r2_prefix)

    return router


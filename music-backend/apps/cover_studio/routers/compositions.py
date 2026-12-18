"""AI Song Composer routes — Qwen3.5 Lyrics + ACE-Step 1.5 Music + Studio/Piano/Songscription bridges."""

from __future__ import annotations

import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from ..auth_guard import (
    AuthUser,
    assert_resource_access,
    client_identity,
    is_commercial_safe_mode,
    is_guest_gpu_allowed,
    is_production_env,
    resolve_request_user,
)
from ..modal_client import ModalConfigurationError, is_modal_enabled
from ..project import Project, safe_name
from ..schemas import (
    ComposeLyricsIn,
    CompositionCreateIn,
    CompositionGenerateIn,
    CompositionPatchIn,
    CompositionSendStudioIn,
)
from ..song_composer import (
    COMPOSE_GENRE_BY_ID,
    build_composition_piano_midi,
    count_lyric_lines,
    generate_offline_draft_lyrics,
    get_compose_presets,
    normalize_key_label,
    parse_lyrics_to_sections,
)
from ..usage_store import compute_job_credits, get_credit_pricing_meta, probe_media_duration_sec
from .context import AppContext


def _require_compose_user(ctx: AppContext, request: Request) -> AuthUser | None:
    user = resolve_request_user(request)
    backend = ctx.detect_compute_backend()
    if user is None and (backend == "modal-l4" or is_production_env()) and not is_guest_gpu_allowed():
        raise HTTPException(401, "Vui lòng đăng nhập để sử dụng Phòng Sáng tác AI.")
    return user


def _infer_beats_from_bpm(duration_sec: float, bpm: int, meter_num: int = 4) -> tuple[list[float], list[float]]:
    if bpm <= 0 or duration_sec <= 0:
        return [], []
    beat_dt = 60.0 / float(bpm)
    beats: list[float] = []
    downbeats: list[float] = []
    idx = 0
    t = 0.0
    while t <= duration_sec + 0.05 and idx < 2400:
        beats.append(round(t, 4))
        if idx % max(1, meter_num) == 0:
            downbeats.append(round(t, 4))
        t += beat_dt
        idx += 1
    return beats, downbeats


def _enrich_composition(ctx: AppContext, item: dict[str, Any]) -> dict[str, Any]:
    cid = item["id"]
    out = dict(item)
    comp_jobs = [
        j for j in ctx.runner.jobs(f"composition:{cid}") if j.kind in ("compose_song", "compose_lyrics")
    ]
    job = next((j for j in comp_jobs if j.active), None) or (comp_jobs[0] if comp_jobs else None)
    if job is not None:
        out["job"] = {
            "id": job.id,
            "kind": job.kind,
            "state": job.state,
            "progress": job.progress,
            "message": job.message,
            "log": job.log[-40:],
        }
        if job.active:
            out["state"] = "writing_lyrics" if job.kind == "compose_lyrics" else job.state
    else:
        out["job"] = None

    linked_pid = str(out.get("linked_project_id") or "").strip()
    linked_project: dict[str, Any] | None = None
    if linked_pid:
        try:
            proj = ctx.open_project(linked_pid, None, check_access=False)
            takes = proj.takes()
            done_takes = [t for t in takes if t.get("state") == "done"]
            linked_project = {
                "id": proj.id,
                "title": proj.data.get("title") or out["title"],
                "has_source": proj.has_source,
                "transcribe_state": (proj.data.get("transcribe") or {}).get("state"),
                "takes_count": len(takes),
                "done_takes_count": len(done_takes),
                "latest_done_take_id": done_takes[-1]["id"] if done_takes else None,
                "busy": bool(ctx.runner.active_for(proj.id)),
            }
        except HTTPException:
            linked_project = None
    out["linked_project"] = linked_project
    out["audio_url"] = f"/api/compositions/{cid}/audio" if out.get("has_audio") else None
    out["lyrics_credit_cost"] = compute_job_credits("compose_lyrics", 1, None)
    out["song_credit_cost"] = compute_job_credits("compose_song", 1, float(out.get("duration_sec") or 90))
    return out


def build_compositions_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    @router.get("/api/compositions/presets")
    def composition_presets():
        presets = get_compose_presets()
        presets["credit_pricing"] = get_credit_pricing_meta()
        presets["compute_backend"] = ctx.detect_compute_backend()
        presets["commercial_safe_mode"] = is_commercial_safe_mode()
        return presets

    @router.get("/api/compositions")
    def list_compositions(request: Request, limit: int = Query(default=40, ge=1, le=100)):
        user = resolve_request_user(request)
        items = ctx.compositions.list_for_user(user, limit=limit)
        return [_enrich_composition(ctx, item) for item in items]

    @router.get("/api/compositions/{cid}")
    def get_composition(cid: str, request: Request):
        user = resolve_request_user(request)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")
        return _enrich_composition(ctx, item)

    @router.post("/api/compositions/lyrics")
    def generate_composition_lyrics(body: ComposeLyricsIn, request: Request):
        """Generate structured song lyrics with exact line count using Qwen3 on Modal L4.

        Runs asynchronously via the durable Runner job queue in Modal GPU mode so long
        cold-starts / first-time weight downloads never hit Cloudflare's 100s HTTP timeout.
        """
        user = _require_compose_user(ctx, request)
        ctx.rate_limiter.check("gpu_jobs", client_identity(request, user))

        topic = body.topic.strip()
        section_tags = [] if body.instrumental else [tag.strip() for tag in body.section_tags]
        if any(not re.fullmatch(r"\[[^\[\]\r\n]{1,48}\]", tag) or not tag[1:-1].strip() for tag in section_tags):
            raise HTTPException(400, "Nhãn phân đoạn phải nằm trong dấu ngoặc vuông.")
        if len(section_tags) > body.line_count:
            raise HTTPException(400, "Mỗi đoạn cần ít nhất một câu lời.")
        if not topic and not section_tags:
            raise HTTPException(400, "Vui lòng nhập chủ đề hoặc ý tưởng bài hát.")

        existing_comp: dict[str, Any] | None = None
        if body.composition_id:
            try:
                existing_comp = ctx.compositions.get(body.composition_id)
            except KeyError as exc:
                raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {body.composition_id}") from exc
            assert_resource_access(existing_comp.get("owner_id"), user, "tác phẩm sáng tác")
            if ctx.runner.active_for(f"composition:{existing_comp['id']}"):
                raise HTTPException(409, "Tác phẩm đang được xử lý trên GPU, hãy chờ hoàn tất trước khi đổi lời.")

        provider = os.environ.get("LYRICS_LLM_PROVIDER", "").strip().lower()
        genre_info = COMPOSE_GENRE_BY_ID.get(body.genre, COMPOSE_GENRE_BY_ID["ballad"])

        # Fast synchronous path only when explicitly running in local mock/test mode
        if provider == "mock":
            job_id = f"lyr_{uuid.uuid4().hex[:10]}"
            ctx.usage.reserve_credits(
                job_id=job_id,
                user=user,
                job_kind="compose_lyrics",
                project_id=existing_comp["id"] if existing_comp else "compose",
                compute_backend="local-cpu",
                count=1,
                audio_duration_sec=None,
            )
            ctx.usage.mark_started(job_id, compute_backend="local-cpu")
            started = time.monotonic()
            lyrics_res = generate_offline_draft_lyrics(
                topic=topic,
                section_tags=section_tags,
                language=body.language,
                line_count=body.line_count,
                genre=body.genre,
                mood=body.mood,
                vocal_style=body.vocal_style,
                instrumental=body.instrumental,
            )
            ctx.usage.mark_finished(
                job_id=job_id,
                status="done",
                duration_sec=time.monotonic() - started,
                compute_backend="local-cpu",
                error=None,
            )
            if existing_comp is not None:
                comp = ctx.compositions.update(
                    existing_comp["id"],
                    title=lyrics_res["title"],
                    topic=topic,
                    language=body.language,
                    line_count=int(lyrics_res.get("line_count", 0)),
                    genre=body.genre,
                    mood=body.mood,
                    vocal_style=body.vocal_style,
                    instrumental=body.instrumental,
                    duration_sec=body.duration_sec,
                    bpm=int(lyrics_res.get("bpm") or 90),
                    key_label=str(lyrics_res.get("key_label") or "C major"),
                    chords=list(lyrics_res.get("chords") or []),
                    style_tags=str(lyrics_res.get("style_tags") or ""),
                    lyrics_text=str(lyrics_res.get("lyrics_text") or ""),
                    sections=list(lyrics_res.get("sections") or []),
                    lyrics_model=str(lyrics_res.get("model_id") or "Qwen/Qwen3-8B"),
                )
            else:
                comp = ctx.compositions.create(
                    user=user,
                    title=lyrics_res["title"],
                    topic=topic,
                    language=body.language,
                    line_count=int(lyrics_res.get("line_count", 0)),
                    genre=body.genre,
                    mood=body.mood,
                    vocal_style=body.vocal_style,
                    instrumental=body.instrumental,
                    duration_sec=body.duration_sec,
                    bpm=int(lyrics_res.get("bpm") or 90),
                    key_label=str(lyrics_res.get("key_label") or "C major"),
                    chords=list(lyrics_res.get("chords") or []),
                    style_tags=str(lyrics_res.get("style_tags") or ""),
                    lyrics_text=str(lyrics_res.get("lyrics_text") or ""),
                    sections=list(lyrics_res.get("sections") or []),
                    lyrics_model=str(lyrics_res.get("model_id") or "Qwen/Qwen3-8B"),
                    state="draft",
                )
            return {
                "pending": False,
                "composition": _enrich_composition(ctx, comp),
                "lyrics_result": lyrics_res,
            }

        # Real Modal GPU mode: enqueue non-blocking background job (immune to 100s Cloudflare timeout)
        try:
            modal_ready = is_modal_enabled()
        except ModalConfigurationError as exc:
            raise HTTPException(503, str(exc)) from exc
        if not modal_ready:
            raise HTTPException(
                503,
                "Tính năng viết lời AI (Qwen 3) cần bật Modal GPU (USE_MODAL_GPU=true và MODAL_TOKEN_ID/SECRET).",
            )

        draft_title = (existing_comp["title"] if existing_comp else topic[:48].rstrip(".,;:")) or "Sáng tác mới"
        # Persist the outline with the draft so a queued worker can read it after a restart.
        outline = "\n".join(section_tags)
        if existing_comp is not None:
            # An unstructured rewrite can keep its previous lyrics until the job succeeds.
            replace_outline = bool(section_tags) or not count_lyric_lines(existing_comp["lyrics_text"])
            comp = ctx.compositions.update(
                existing_comp["id"],
                topic=topic,
                language=body.language,
                line_count=0 if body.instrumental else int(body.line_count),
                genre=body.genre,
                mood=body.mood,
                vocal_style=body.vocal_style,
                instrumental=body.instrumental,
                duration_sec=body.duration_sec,
                **({"lyrics_text": outline, "sections": []} if replace_outline else {}),
                state="writing_lyrics",
                error=None,
            )
        else:
            comp = ctx.compositions.create(
                user=user,
                title=draft_title,
                topic=topic,
                language=body.language,
                line_count=0 if body.instrumental else int(body.line_count),
                genre=body.genre,
                mood=body.mood,
                vocal_style=body.vocal_style,
                instrumental=body.instrumental,
                duration_sec=body.duration_sec,
                bpm=int(genre_info["bpm"]),
                key_label=str(genre_info["key"]),
                chords=list(genre_info["chords"]),
                style_tags=str(genre_info["tags"]),
                lyrics_text=outline,
                sections=[],
                lyrics_model="Qwen/Qwen3-8B",
                state="writing_lyrics",
            )

        try:
            job = ctx.submit_tracked_job(
                "compose_lyrics",
                f"composition:{comp['id']}",
                [comp["id"]],
                user=user,
                request=request,
            )
        except HTTPException:
            if existing_comp is None:
                ctx.compositions.delete(comp["id"])
            else:
                ctx.compositions.update(
                    comp["id"],
                    state=existing_comp["state"],
                    lyrics_text=existing_comp["lyrics_text"],
                    sections=existing_comp["sections"],
                )
            raise

        return {
            "pending": True,
            "job": job.id,
            "composition": _enrich_composition(ctx, comp),
        }

    @router.post("/api/compositions")
    def create_composition(body: CompositionCreateIn, request: Request):
        """Create a manual draft composition (0 credits) ready for editing or music generation."""
        user = resolve_request_user(request)
        genre_info = COMPOSE_GENRE_BY_ID.get(body.genre, COMPOSE_GENRE_BY_ID["ballad"])
        lyrics_text = "[Instrumental]" if body.instrumental else body.lyrics_text.strip()
        sections = [] if body.instrumental else parse_lyrics_to_sections(lyrics_text)
        line_cnt = 0 if body.instrumental else (count_lyric_lines(lyrics_text) or body.line_count)
        title = body.title.strip() or (body.topic.strip()[:48] or "Sáng tác mới")
        chords = body.chords if body.chords else list(genre_info["chords"])
        style_tags = body.style_tags.strip() or str(genre_info["tags"])
        comp = ctx.compositions.create(
            user=user,
            title=title,
            topic=body.topic,
            language=body.language,
            line_count=line_cnt,
            genre=body.genre,
            mood=body.mood,
            vocal_style=body.vocal_style,
            instrumental=body.instrumental,
            duration_sec=body.duration_sec,
            bpm=body.bpm,
            key_label=normalize_key_label(body.key_label, str(genre_info["key"])),
            chords=chords,
            style_tags=style_tags,
            lyrics_text=lyrics_text,
            sections=sections,
            lyrics_model="manual",
            state="draft",
        )
        return _enrich_composition(ctx, comp)

    @router.patch("/api/compositions/{cid}")
    def patch_composition(cid: str, body: CompositionPatchIn, request: Request):
        user = resolve_request_user(request)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")

        updates: dict[str, Any] = {}
        if body.title is not None and body.title.strip():
            updates["title"] = body.title.strip()[:140]
        if body.topic is not None:
            updates["topic"] = body.topic.strip()[:1000]
        if body.language is not None:
            updates["language"] = body.language.strip().lower()[:16]
        if body.genre is not None:
            updates["genre"] = body.genre.strip().lower()[:32]
        if body.mood is not None:
            updates["mood"] = body.mood.strip().lower()[:32]
        if body.vocal_style is not None:
            updates["vocal_style"] = body.vocal_style.strip().lower()[:32]
        if body.instrumental is not None:
            updates["instrumental"] = bool(body.instrumental)
        if body.duration_sec is not None:
            updates["duration_sec"] = int(body.duration_sec)
        if body.bpm is not None:
            updates["bpm"] = int(body.bpm)
        if body.key_label is not None:
            updates["key_label"] = normalize_key_label(body.key_label, item.get("key_label") or "C major")
        if body.chords is not None:
            updates["chords"] = [str(c).strip() for c in body.chords if str(c).strip()][:12]
        if body.style_tags is not None:
            updates["style_tags"] = body.style_tags.strip()[:600]
        if body.lyrics_text is not None:
            txt = body.lyrics_text.strip()[:8000]
            updates["lyrics_text"] = txt
            updates["sections"] = parse_lyrics_to_sections(txt)
            updates["line_count"] = count_lyric_lines(txt)

        if updates:
            item = ctx.compositions.update(cid, **updates)
        return _enrich_composition(ctx, item)

    @router.post("/api/compositions/{cid}/generate")
    def generate_composition_song(cid: str, body: CompositionGenerateIn, request: Request):
        """Queue ACE-Step 1.5 music & melody generation with exact target duration."""
        user = _require_compose_user(ctx, request)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")

        if ctx.runner.active_for(f"composition:{cid}"):
            raise HTTPException(409, "Tác phẩm này đang được AI sinh nhạc. Vui lòng chờ hoàn tất.")

        # Apply any final edits submitted alongside the generate action
        updates: dict[str, Any] = {}
        if body.title is not None and body.title.strip():
            updates["title"] = body.title.strip()[:140]
        if body.language is not None:
            updates["language"] = body.language.strip().lower()[:16]
        if body.genre is not None:
            updates["genre"] = body.genre.strip().lower()[:32]
        if body.mood is not None:
            updates["mood"] = body.mood.strip().lower()[:32]
        if body.vocal_style is not None:
            updates["vocal_style"] = body.vocal_style.strip().lower()[:32]
        if body.instrumental is not None:
            updates["instrumental"] = bool(body.instrumental)
        if body.duration_sec is not None:
            updates["duration_sec"] = int(body.duration_sec)
        if body.bpm is not None:
            updates["bpm"] = int(body.bpm)
        if body.key_label is not None:
            updates["key_label"] = normalize_key_label(body.key_label, item.get("key_label") or "C major")
        if body.chords is not None:
            updates["chords"] = [str(c).strip() for c in body.chords if str(c).strip()][:12]
        if body.style_tags is not None:
            updates["style_tags"] = body.style_tags.strip()[:600]
        if body.lyrics_text is not None:
            txt = body.lyrics_text.strip()[:8000]
            updates["lyrics_text"] = txt
            updates["sections"] = parse_lyrics_to_sections(txt)
            updates["line_count"] = count_lyric_lines(txt)
        updates["seed"] = (
            ctx.compositions.reserve_unique_seed(cid) if int(body.seed) < 0 else int(body.seed)
        )

        item = ctx.compositions.update(cid, **updates)

        if not item.get("instrumental") and not (item.get("lyrics_text") or "").strip():
            raise HTTPException(400, "Vui lòng nhập hoặc tạo lời bài hát trước khi sinh nhạc (hoặc bật chế độ Không lời).")

        dur_sec = float(item.get("duration_sec") or 90)
        job = ctx.submit_tracked_job(
            "compose_song",
            f"composition:{cid}",
            [cid],
            user=user,
            audio_duration_sec=dur_sec,
            request=request,
        )
        item = ctx.compositions.update(cid, state="queued", error=None)
        return {
            "job": job.id,
            "composition": _enrich_composition(ctx, item),
        }

    @router.delete("/api/compositions/{cid}", status_code=204)
    def delete_composition(cid: str, request: Request):
        user = resolve_request_user(request)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")
        if ctx.runner.active_for(f"composition:{cid}"):
            raise HTTPException(409, "Tác phẩm đang được xử lý, hãy hủy tác vụ trước khi xóa.")
        comp_dir = ctx.compositions.item_dir(cid)
        r2_prefix = ctx.media.prefix_for_dir(comp_dir)
        ctx.compositions.delete(cid)
        ctx.media.delete_prefix(comp_dir, prefix_override=r2_prefix)
        ctx.runner.forget(f"composition:{cid}")

    @router.get("/api/compositions/{cid}/audio")
    def composition_audio(cid: str, request: Request, download: bool = False):
        user = resolve_request_user(request, allow_query_token=True)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")
        audio_path = ctx.compositions.audio_path(item)
        if audio_path is None:
            raise HTTPException(404, "Tác phẩm này chưa có bản nhạc âm thanh.")
        ext = audio_path.suffix.lower() or ".mp3"
        media_type = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".flac": "audio/flac"}.get(ext, "audio/mpeg")
        filename = f"{safe_name(item['title'])}{ext}" if download else None
        return ctx.serve_media(
            audio_path,
            not_found_msg="Không tìm thấy tệp âm thanh của tác phẩm.",
            media_type=media_type,
            filename=filename,
            request=request,
        )

    @router.get("/api/compositions/{cid}/play")
    def play_composition_on_piano(cid: str, request: Request, hand_size: str | None = None):
        """Return playable Piano MIDI + Viterbi fingered MusicXML + chord timeline + audio URL.

        Automatically upgrades to the real Studio transcribed MIDI / Piano Take if the user
        already sent this composition to Studio and transcription completed; otherwise delivers
        an instant two-hand Piano Guide MIDI synced to the composition's BPM, key & chords.
        """
        from ..midi_view import cover_view, source_view
        from ..piano_fingering import midi_to_fingered_musicxml, normalize_hand_size

        user = resolve_request_user(request, allow_query_token=True)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")

        eff_hand = normalize_hand_size(hand_size or "medium")
        midi_source = "piano_guide"
        midi_path: Path | None = None
        src_beats: list[float] = []
        src_downbeats: list[float] = []
        src_chords: list[list] = []

        # Priority 1 & 2: Reuse linked Studio project's real Piano Take or Transcribed Source MIDI
        linked_pid = str(item.get("linked_project_id") or "").strip()
        if linked_pid:
            try:
                proj = ctx.open_project(linked_pid, None, check_access=False)
                done_takes = [t for t in proj.takes() if t.get("state") == "done"]
                if done_takes:
                    latest_take = done_takes[-1]
                    t_mid = proj.take_midi(latest_take["id"])
                    if not t_mid.is_file():
                        ctx.media.ensure_local(t_mid)
                    if t_mid.is_file():
                        midi_path = t_mid
                        midi_source = "studio_take"
                if midi_path is None and proj.has_source:
                    s_mid = proj.source_path
                    if not s_mid.is_file():
                        ctx.media.ensure_local(s_mid)
                    if s_mid.is_file():
                        midi_path = s_mid
                        midi_source = "studio_source"
                if proj.has_source:
                    s_mid = proj.source_path
                    if not s_mid.is_file():
                        ctx.media.ensure_local(s_mid)
                    if s_mid.is_file():
                        sv = source_view(s_mid)
                        src_beats = list(sv.get("beats") or [])
                        src_downbeats = list(sv.get("downbeats") or [])
                        src_chords = [list(c) for c in (sv.get("chords") or [])]
            except Exception:
                midi_path = None

        # Priority 3: Instant two-hand Piano Guide MIDI synced to song BPM, key, chords & duration
        guide_meta: dict[str, Any] | None = None
        if midi_path is None:
            midi_source = "piano_guide"
            candidate = ctx.compositions.piano_midi_path(item)
            if candidate is not None and not candidate.is_file():
                ctx.media.ensure_local(candidate)
            if candidate is None or not candidate.is_file():
                comp_dir = ctx.compositions.item_dir(cid)
                comp_dir.mkdir(parents=True, exist_ok=True)
                candidate = comp_dir / "piano_guide.mid"
                guide_meta = build_composition_piano_midi(
                    candidate,
                    bpm=int(item.get("bpm") or 90),
                    key_label=str(item.get("key_label") or "C major"),
                    chords=list(item.get("chords") or []),
                    duration_sec=float(item.get("actual_duration_sec") or item.get("duration_sec") or 60.0),
                    genre=str(item.get("genre") or "ballad"),
                    seed_text=f"{cid}:{item.get('title')}:{item.get('seed', 0)}",
                )
                item = ctx.compositions.update(cid, piano_midi_filename="piano_guide.mid")
                ctx.media.sync_dir_async(comp_dir)
            midi_path = candidate

        cover = cover_view(midi_path)
        if not src_beats:
            if guide_meta is not None:
                src_beats = list(guide_meta.get("beats") or [])
                src_downbeats = list(guide_meta.get("downbeats") or [])
                src_chords = list(guide_meta.get("chords") or [])
            else:
                dur = float(cover.get("duration") or item.get("actual_duration_sec") or item.get("duration_sec") or 60.0)
                bpm = int(item.get("bpm") or 90)
                src_beats, src_downbeats = _infer_beats_from_bpm(dur, bpm, 4)
                chords = list(item.get("chords") or [])
                if chords and src_downbeats:
                    src_chords = [[round(t, 3), chords[i % len(chords)]] for i, t in enumerate(src_downbeats)]

        musicxml: str | None = None
        fingering_summary: dict[str, Any] | None = None
        try:
            musicxml, fingering_summary = midi_to_fingered_musicxml(
                midi_path,
                title=item["title"],
                hand_size=eff_hand,
                include_fingering=True,
            )
        except Exception:
            musicxml = None
            fingering_summary = None

        return {
            "composition": _enrich_composition(ctx, item),
            "midi_source": midi_source,
            "cover": cover,
            "source": {
                "beats": src_beats,
                "downbeats": src_downbeats,
                "chords": src_chords,
            },
            "musicxml": musicxml,
            "fingering_summary": fingering_summary,
            "audio_url": f"/api/compositions/{cid}/audio" if item.get("has_audio") else None,
        }

    @router.post("/api/compositions/{cid}/send-to-studio")
    def send_composition_to_studio(cid: str, body: CompositionSendStudioIn, request: Request):
        """Send an AI composition into Harmony Auralis Studio as a full editable Project.

        - In standard/Modal mode with `auto_transcribe=True`: imports generated audio and queues
          AI Audio-to-MIDI transcription so users can edit notes & arrange 4 piano difficulty levels.
        - In Commercial-Safe mode (or `auto_transcribe=False`): attaches the MIT/original Piano Guide
          MIDI directly alongside audio so Studio 4-level Adaptive Difficulty & MIDI Editor open instantly!
        """
        user = resolve_request_user(request)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")

        existing_pid = str(item.get("linked_project_id") or "").strip()
        if existing_pid and not body.force_new:
            try:
                existing_proj = ctx.open_project(existing_pid, user, check_access=True)
                return {
                    "reused": True,
                    "project": ctx.detail(existing_proj),
                    "composition": _enrich_composition(ctx, item),
                }
            except HTTPException:
                pass

        audio_path = ctx.compositions.audio_path(item)
        if audio_path is not None and not audio_path.is_file():
            ctx.media.ensure_local(audio_path)
        if audio_path is None or not audio_path.is_file():
            raise HTTPException(400, "Hãy sinh bản nhạc âm thanh trước khi gửi sang Studio.")

        use_audio_transcribe = (
            bool(body.auto_transcribe)
            and (not is_commercial_safe_mode())
            and ctx.can_transcribe_audio()
        )

        midi_path: Path | None = None
        if not use_audio_transcribe:
            candidate = ctx.compositions.piano_midi_path(item)
            if candidate is not None and not candidate.is_file():
                ctx.media.ensure_local(candidate)
            if candidate is None or not candidate.is_file():
                comp_dir = ctx.compositions.item_dir(cid)
                comp_dir.mkdir(parents=True, exist_ok=True)
                candidate = comp_dir / "piano_guide.mid"
                build_composition_piano_midi(
                    candidate,
                    bpm=int(item.get("bpm") or 90),
                    key_label=str(item.get("key_label") or "C major"),
                    chords=list(item.get("chords") or []),
                    duration_sec=float(item.get("actual_duration_sec") or item.get("duration_sec") or 60.0),
                    genre=str(item.get("genre") or "ballad"),
                    seed_text=f"{cid}:{item.get('title')}:{item.get('seed', 0)}",
                )
                item = ctx.compositions.update(cid, piano_midi_filename="piano_guide.mid")
            midi_path = candidate

        proj = Project.create(
            ctx.root,
            item["title"],
            audio_path,
            midi_path,
            owner_id=user.user_id if user else item.get("owner_id"),
            owner_email=user.email if user else item.get("owner_email"),
            metadata_store=ctx.metadata,
        )
        if use_audio_transcribe:
            try:
                ctx.submit_transcribe(proj, user=user)
            except HTTPException:
                proj.delete()
                raise

        ctx.media.sync_dir_async(proj.dir)
        item = ctx.compositions.update(cid, linked_project_id=proj.id)
        return {
            "reused": False,
            "transcribing": use_audio_transcribe,
            "project": ctx.detail(proj),
            "composition": _enrich_composition(ctx, item),
        }

    @router.post("/api/compositions/{cid}/send-to-songscription")
    def send_composition_to_songscription(cid: str, request: Request):
        """Send an AI composition + its exact lyrics to Songscription for word-by-word karaoke sync."""
        user = _require_compose_user(ctx, request)
        try:
            item = ctx.compositions.get(cid)
        except KeyError as exc:
            raise HTTPException(404, f"Không tìm thấy tác phẩm sáng tác: {cid}") from exc
        assert_resource_access(item.get("owner_id"), user, "tác phẩm sáng tác")

        existing_sid = str(item.get("linked_songscription_id") or "").strip()
        if existing_sid:
            try:
                existing_ss = ctx.songscriptions.get(existing_sid)
                return {
                    "reused": True,
                    "songscription": existing_ss,
                    "composition": _enrich_composition(ctx, item),
                }
            except KeyError:
                pass

        audio_path = ctx.compositions.audio_path(item)
        if audio_path is not None and not audio_path.is_file():
            ctx.media.ensure_local(audio_path)
        if audio_path is None or not audio_path.is_file():
            raise HTTPException(400, "Hãy sinh bản nhạc âm thanh trước khi chuyển sang Songscription.")

        # Respect free-plan Songscription quota consistently
        if user is not None and not user.is_admin:
            ent = ctx.usage.get_user_entitlements(user)
            max_ss = ent.get("max_songscriptions")
            if max_ss is not None:
                owned_ss = [s for s in ctx.songscriptions.list() if s.get("owner_id") == user.user_id]
                if len(owned_ss) >= int(max_ss):
                    raise HTTPException(
                        403,
                        f"Gói {ent['label']} cho phép tối đa {max_ss} bản Songscription. Nâng cấp Pro để không giới hạn.",
                    )

        lyrics_raw = "" if item.get("instrumental") else (item.get("lyrics_text") or "").strip()
        mode = "align" if lyrics_raw else "extract"
        ss_item = ctx.songscriptions.create(
            title=item["title"],
            source_audio=audio_path,
            source_kind="upload",
            project_id=item.get("linked_project_id") or None,
            mode=mode,
            lyrics_text=lyrics_raw,
            requested_language=str(item.get("language") or "auto"),
            isolate_vocals=True,
            owner_id=user.user_id if user else item.get("owner_id"),
            owner_email=user.email if user else item.get("owner_email"),
        )
        audio_dur = probe_media_duration_sec(audio_path) or float(item.get("actual_duration_sec") or item.get("duration_sec") or 90.0)
        try:
            ctx.submit_tracked_job(
                "songscription",
                f"songscription:{ss_item['id']}",
                [ss_item["id"]],
                user=user,
                audio_duration_sec=audio_dur,
                request=request,
            )
        except HTTPException:
            ctx.songscriptions.delete(ss_item["id"])
            raise

        ctx.media.sync_dir_async(ctx.songscriptions.dir / ss_item["id"])
        item = ctx.compositions.update(cid, linked_songscription_id=ss_item["id"])
        return {
            "reused": False,
            "songscription": ss_item,
            "composition": _enrich_composition(ctx, item),
        }

    return router

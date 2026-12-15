"""Public Explore Library, Public Domain Classics, Community Publishing & AI Coach Leaderboards."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request

from ..auth_guard import AuthUser, client_identity, resolve_request_user
from ..project import Project
from ..public_domain_samples import PUBLIC_DOMAIN_BY_ID, ensure_public_domain_midi
from ..schemas import ExplorePublishIn
from .context import AppContext


def _require_auth(request: Request) -> AuthUser:
    user = resolve_request_user(request, required=True)
    if user is None:
        raise HTTPException(401, "Vui lòng đăng nhập để thực hiện thao tác này.")
    return user


def _resolve_item_midi(ctx: AppContext, item: dict) -> tuple[Path, list[tuple[float, str]] | None, Path | None]:
    """Return (midi_path, custom_chords, source_midi_path_if_any) for an Explore item."""
    if item["kind"] == "classic":
        _, midi_path, chords = ensure_public_domain_midi(ctx.root, item["id"])
        return midi_path, chords, None

    pid = str(item.get("project_id") or "")
    tid = str(item.get("take_id") or "")
    if not pid or not tid:
        raise HTTPException(404, "Bản phối này không còn tệp MIDI khả dụng.")
    proj = ctx.open_project(pid, None, check_access=False)
    take = ctx.find_take(proj, tid)
    midi_path = proj.take_midi(tid)
    if not midi_path.is_file():
        ctx.media.ensure_local(midi_path)
    if take.get("state") != "done" or not midi_path.is_file():
        raise HTTPException(404, "Bản phối này không còn tồn tại.")
    src_path = proj.source_path if proj.has_source else None
    if src_path is not None and not src_path.is_file():
        ctx.media.ensure_local(src_path)
    return midi_path, None, src_path


def _infer_beats_from_bpm(duration_sec: float, bpm: int, meter_num: int = 4) -> tuple[list[float], list[float]]:
    if bpm <= 0 or duration_sec <= 0:
        return [], []
    beat_dt = 60.0 / float(bpm)
    beats: list[float] = []
    downbeats: list[float] = []
    idx = 0
    t = 0.0
    while t <= duration_sec + 0.05 and idx < 2000:
        beats.append(round(t, 4))
        if idx % max(1, meter_num) == 0:
            downbeats.append(round(t, 4))
        t += beat_dt
        idx += 1
    return beats, downbeats


def build_explore_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    @router.get("/api/explore")
    def list_explore_items(
        request: Request,
        q: str = "",
        genre: str = "all",
        level: str = "all",
        source: str = "all",
        sort: str = "featured",
        limit: int = Query(default=60, ge=1, le=120),
    ):
        user = resolve_request_user(request, required=False)
        return ctx.explore.list_items(
            q=q,
            genre=genre,
            level=level,
            source=source,
            sort=sort,
            viewer_user_id=user.user_id if user else None,
            limit=limit,
        )

    @router.get("/api/explore/{item_id}")
    def get_explore_detail(item_id: str, request: Request):
        user = resolve_request_user(request, required=False)
        detail = ctx.explore.get_item(item_id, viewer_user_id=user.user_id if user else None)
        if detail is None:
            raise HTTPException(404, "Không tìm thấy bản phối trong Thư viện Khám phá.")
        return detail

    @router.get("/api/explore/{item_id}/play")
    def play_explore_item(item_id: str, request: Request, hand_size: str | None = None):
        """Public playable MIDI + instant Viterbi fingered MusicXML + live leaderboard (no login required)."""
        from ..midi_view import cover_view, source_view
        from ..piano_fingering import (
            annotate_musicxml_with_fingering,
            midi_to_fingered_musicxml,
            normalize_hand_size,
        )

        ctx.rate_limiter.check("public_share", client_identity(request, None))
        user = resolve_request_user(request, required=False)
        detail = ctx.explore.get_item(item_id, viewer_user_id=user.user_id if user else None)
        if detail is None:
            raise HTTPException(404, "Không tìm thấy bản phối trong Thư viện Khám phá.")

        item = detail["item"]
        midi_path, classic_chords, src_path = _resolve_item_midi(ctx, item)
        ctx.explore.increment_plays(item_id)
        item["plays_count"] = int(item.get("plays_count") or 0) + 1

        cover = cover_view(midi_path)
        src_beats: list[float] = []
        src_downbeats: list[float] = []
        src_chords: list[list] = []

        if src_path is not None and src_path.is_file():
            sv = source_view(src_path)
            src_beats = sv.get("beats", [])
            src_downbeats = sv.get("downbeats", [])
            src_chords = sv.get("chords", [])
        else:
            spec = PUBLIC_DOMAIN_BY_ID.get(item_id)
            meter_num = spec.meter_num if spec else 4
            src_beats, src_downbeats = _infer_beats_from_bpm(
                float(cover.get("duration") or item.get("duration_sec") or 30.0),
                int(item.get("bpm") or 100),
                meter_num=meter_num,
            )
            if classic_chords:
                src_chords = [[t_sec, lbl] for t_sec, lbl in classic_chords]

        h_size = normalize_hand_size(hand_size or item.get("hand_size") or "medium")
        musicxml: str | None = None
        fingering_summary: dict | None = None

        if item["kind"] == "community" and item.get("project_id") and item.get("take_id"):
            try:
                proj = ctx.open_project(item["project_id"], None, check_access=False)
                score_file = proj.take_dir(item["take_id"]) / "score.musicxml"
                if not score_file.is_file():
                    ctx.media.ensure_local(score_file)
                if score_file.is_file():
                    musicxml, fingering_summary = annotate_musicxml_with_fingering(
                        score_file.read_text(encoding="utf-8"),
                        hand_size=h_size,
                        include_fingering=True,
                    )
            except Exception:
                musicxml = None

        if not musicxml:
            try:
                musicxml, fingering_summary = midi_to_fingered_musicxml(
                    midi_path,
                    title=item["title"],
                    hand_size=h_size,
                    include_fingering=True,
                )
            except Exception:
                musicxml = None

        return {
            "item": item,
            "cover": cover,
            "source": {
                "beats": src_beats,
                "downbeats": src_downbeats,
                "chords": src_chords,
            },
            "musicxml": musicxml,
            "fingering_summary": fingering_summary,
            "leaderboard": detail["leaderboard"],
            "my_best": detail["my_best"],
            "total_players": detail["total_players"],
        }

    @router.post("/api/explore/{item_id}/like")
    def toggle_explore_like(item_id: str, request: Request):
        user = _require_auth(request)
        res = ctx.explore.toggle_like(item_id, user.user_id)
        if res is None:
            raise HTTPException(404, "Không tìm thấy bản phối.")
        return res

    @router.post("/api/explore/{item_id}/clone", status_code=201)
    def clone_explore_to_studio(item_id: str, request: Request):
        """Clone a Public Domain classic or clonable community arrangement into the user's Studio (0 credits)."""
        from ..piano_fingering import midi_to_fingered_musicxml, normalize_hand_size

        user = _require_auth(request)
        item = ctx.explore.get_raw_item(item_id)
        if item is None:
            raise HTTPException(404, "Không tìm thấy bản phối để lưu về Studio.")
        if item["kind"] != "classic" and not item.get("allow_clone"):
            raise HTTPException(403, "Tác giả không bật quyền lưu bản phối này về Studio để phối lại.")

        midi_path, _, _ = _resolve_item_midi(ctx, item)
        title = item["title"] if not item.get("composer") else f"{item['title']} — {item['composer']}"
        proj = Project.create(
            ctx.root,
            title,
            midi=midi_path,
            owner_id=user.user_id,
            owner_email=user.email,
            metadata_store=ctx.metadata,
        )

        # Create an immediately ready Take + fingered MusicXML so user can jump straight into Studio,
        # Adaptive Difficulty (4 levels), MIDI Editor, and 88-key Piano!
        h_size = normalize_hand_size(item.get("hand_size") or "medium")
        take = proj.new_takes(
            1,
            {
                "params": {"channel": 0},
                "model": {
                    "id": "explore-public-domain" if item["kind"] == "classic" else "explore-community",
                    "label": "Thư viện Khám phá",
                },
                "seed": 0,
                "count": 1,
                "continue_from": None,
            },
        )[0]
        dst_midi = proj.take_midi(take["id"])
        dst_midi.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(midi_path, dst_midi)

        score_state = None
        try:
            xml_text, _ = midi_to_fingered_musicxml(
                dst_midi,
                title=item["title"],
                hand_size=h_size,
                include_fingering=True,
            )
            if xml_text:
                score_path = proj.take_dir(take["id"]) / "score.musicxml"
                score_path.write_text(xml_text, encoding="utf-8")
                score_state = {
                    "state": "done",
                    "model": {"id": "instant-viterbi", "label": "Bản nhạc tức thì + Ngón tay"},
                    "error": None,
                }
        except Exception:
            score_state = None

        proj.update_take(
            take["id"],
            state="done",
            name=f"Bản gốc · {item['title']}",
            duration=item.get("duration_sec") or 0.0,
            notes=item.get("note_count") or 0,
            difficulty_level=item.get("difficulty_level"),
            difficulty_score=item.get("difficulty_score"),
            ergonomic_score=item.get("ergonomic_score"),
            hand_size=h_size,
            score=score_state,
        )
        ctx.media.sync_dir_async(proj.dir)
        ctx.explore.increment_clones(item_id)
        return {
            "project_id": proj.id,
            "take_id": take["id"],
            "title": proj.data.get("title") or title,
        }

    @router.post("/api/explore/publish", status_code=201)
    def publish_arrangement(body: ExplorePublishIn, request: Request):
        """Publish a finished Studio Take to the public Explore Library."""
        from ..adaptive_difficulty import detect_musical_key, evaluate_piano_difficulty
        from ..midi_repair import _load_midi_elements

        user = _require_auth(request)
        proj = ctx.open_project(body.project_id, user, check_access=True)
        take = ctx.find_take(proj, body.take_id)
        midi_path = proj.take_midi(body.take_id)
        if not midi_path.is_file():
            ctx.media.ensure_local(midi_path)
        if take.get("state") != "done" or not midi_path.is_file():
            raise HTTPException(400, "Chỉ có thể đăng bản phối (Take) đã hoàn tất và có tệp MIDI.")

        take_lbl = (take.get("name") or f"Take {take['number']}").strip()
        resolved_title = (body.title or "").strip() or (proj.data.get("title") or body.project_id)
        h_size = str(take.get("hand_size") or "medium")

        duration_sec = float(take.get("duration") or 0.0)
        note_count = int(take.get("notes") or 0)
        diff_score = take.get("difficulty_score")
        ergo_score = take.get("ergonomic_score")
        key_label = ""
        bpm = 100

        try:
            notes, _pedals, dur = _load_midi_elements(midi_path)
            if dur > 0:
                duration_sec = dur
            if notes:
                note_count = len(notes)
                if diff_score is None or ergo_score is None:
                    metrics = evaluate_piano_difficulty(notes, duration_sec, hand_size=h_size)
                    diff_score = metrics.get("difficulty_score")
                    ergo_score = (metrics.get("fingering") or {}).get("ergonomic_score")
                key_info = detect_musical_key(notes)
                key_label = str(key_info.get("label_vi") or key_info.get("label") or "")
        except Exception:
            pass

        try:
            from symusic import Score as SyScore

            sc = SyScore(str(midi_path))
            if sc.tempos:
                bpm = max(30, min(260, int(round(float(sc.tempos[0].qpm)))))
        except Exception:
            bpm = 100

        share = ctx.usage.create_or_get_share(
            project_id=body.project_id,
            take_id=body.take_id,
            user=user,
            title=resolved_title,
            subtitle=take_lbl,
            difficulty_level=take.get("difficulty_level"),
            difficulty_score=diff_score,
            ergonomic_score=ergo_score,
            hand_size=h_size,
        )

        try:
            published = ctx.explore.publish_community_item(
                user=user,
                project_id=body.project_id,
                take_id=body.take_id,
                share_token=str(share.get("token") or ""),
                title=resolved_title,
                composer=body.composer,
                description=body.description,
                genre=body.genre,
                difficulty_level=take.get("difficulty_level"),
                difficulty_score=float(diff_score) if diff_score is not None else None,
                ergonomic_score=float(ergo_score) if ergo_score is not None else None,
                hand_size=h_size,
                duration_sec=duration_sec,
                note_count=note_count,
                key_label=key_label,
                bpm=bpm,
                allow_clone=body.allow_clone,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

        return {"item": published}

    @router.delete("/api/explore/{item_id}", status_code=204)
    def unpublish_arrangement(item_id: str, request: Request):
        user = _require_auth(request)
        existing = ctx.explore.get_raw_item(item_id)
        if existing is None:
            raise HTTPException(404, "Không tìm thấy bản phối.")
        if existing["kind"] == "classic":
            raise HTTPException(403, "Không thể xóa bài mẫu Cổ điển Public Domain mặc định.")
        if not user.is_admin and existing.get("owner_id") != user.user_id:
            raise HTTPException(403, "Bạn chỉ có thể gỡ bản phối do chính mình đăng.")
        ctx.explore.delete_community_item(item_id)

    return router


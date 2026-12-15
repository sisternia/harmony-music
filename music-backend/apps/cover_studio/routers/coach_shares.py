"""AI Piano Coach practice history and public read-only share routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..auth_guard import assert_resource_access, client_identity, resolve_request_user
from ..schemas import PracticeSessionIn
from .context import AppContext


def build_coach_shares_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    @router.post("/api/practice/sessions")
    def save_practice_session(body: PracticeSessionIn, request: Request):
        user = resolve_request_user(request, required=False)
        saved = ctx.usage.record_practice_session(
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
        history = ctx.usage.list_practice_sessions(user=user, project_id=body.project_id or None, limit=10)
        academy_submission = None
        if body.assignment_id is not None and user is not None:
            academy_submission = ctx.academy.record_submission(
                assignment_id=int(body.assignment_id),
                student=user,
                practice_session_id=int(saved["id"]) if saved.get("id") is not None else None,
                mode=body.mode,
                practice_hand=body.practice_hand,
                speed=body.speed,
                score_total=body.score_total,
                pitch_accuracy=body.pitch_accuracy,
                timing_accuracy=body.timing_accuracy,
                avg_timing_ms=body.avg_timing_ms,
                hits=body.hits,
                misses=body.misses,
                max_streak=body.max_streak,
                duration_sec=body.duration_sec,
                weak_spots=body.weak_spots,
            )
        return {
            "session": saved,
            "summary": history["summary"],
            "sessions": history["sessions"],
            "academy_submission": academy_submission,
        }

    @router.get("/api/practice/sessions")
    def get_practice_sessions(request: Request, project_id: str | None = None, limit: int = 15):
        user = resolve_request_user(request, required=False)
        return ctx.usage.list_practice_sessions(user=user, project_id=project_id, limit=limit)

    @router.post("/api/projects/{pid}/takes/{tid}/share")
    def create_take_share(pid: str, tid: str, request: Request):
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        take = ctx.find_take(p, tid)
        if take.get("state") != "done" or not p.take_midi(tid).is_file():
            raise HTTPException(400, "Chỉ có thể chia sẻ bản phối đã hoàn tất.")
        take_lbl = (take.get("name") or f"Take {take['number']}").strip()
        return ctx.usage.create_or_get_share(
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

    @router.delete("/api/shares/{token}", status_code=204)
    def revoke_take_share(token: str, request: Request):
        user = resolve_request_user(request)
        existing = ctx.usage.get_share(token, increment_views=False)
        if existing is None:
            raise HTTPException(404, "Không tìm thấy liên kết chia sẻ.")
        assert_resource_access(existing.get("owner_id"), user, "liên kết chia sẻ")
        ctx.usage.delete_share(token)

    @router.get("/api/public/shares/{token}")
    def get_public_share(token: str, request: Request):
        """Public read-only playback & practice payload for a shared Piano Take (no login required)."""
        from ..midi_view import cover_view, source_view
        from ..piano_fingering import annotate_musicxml_with_fingering, normalize_hand_size

        ctx.rate_limiter.check("public_share", client_identity(request, None))
        share = ctx.usage.get_share(token, increment_views=True)
        if share is None:
            raise HTTPException(404, "Liên kết chia sẻ không tồn tại hoặc đã bị thu hồi.")
        pid = share["project_id"]
        tid = share["take_id"]
        p = ctx.open_project(pid, None, check_access=False)
        take = ctx.find_take(p, tid)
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

    return router


"""Cover takes generation, MIDI download, MusicXML scoring, and fingering routes."""

from __future__ import annotations

import logging
import random

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from ..auth_guard import (
    assert_resource_access,
    is_commercial_safe_mode,
    is_non_commercial_model,
    resolve_request_user,
)
from ..project import now, safe_name
from ..schemas import GenerateIn, InstantScoreIn, ScoreIn, TakePatch, studio_params
from ..usage_store import probe_media_duration_sec
from .context import AppContext, attachment

log = logging.getLogger(__name__)


def build_takes_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    @router.post("/api/projects/{pid}/takes")
    def generate(pid: str, body: GenerateIn, request: Request):
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        if not p.has_source:
            raise HTTPException(400, "Chưa có MIDI gốc để tạo bản phối Piano.")
        ent = ctx.usage.get_user_entitlements(user)
        max_takes = int(ent.get("max_takes_per_batch") or 2)
        if user is not None and not user.is_admin and body.count > max_takes:
            raise HTTPException(
                403,
                f"Gói {ent['label']} cho phép tạo tối đa {max_takes} phiên bản mỗi lượt. "
                "Nâng cấp gói Pro Studio hoặc Học viện để tạo cùng lúc 3 phiên bản và ưu tiên hàng đợi "
                "(nạp lẻ credit không thay đổi giới hạn gói).",
            )
        try:
            entry = ctx.engine.entry(body.model)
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
                style = ctx.styles.get(params["style"])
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
            ctx.submit_tracked_job(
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
        return ctx.detail(p)

    @router.patch("/api/projects/{pid}/takes/{tid}")
    def update_take(pid: str, tid: str, body: TakePatch, request: Request):
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        ctx.find_take(p, tid)
        return p.update_take(tid, **body.model_dump(exclude_none=True))

    @router.delete("/api/projects/{pid}/takes/{tid}", status_code=204)
    def delete_take(pid: str, tid: str, request: Request):
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        ctx.find_take(p, tid)
        if any(tid in j.takes for j in ctx.runner.active_for(pid)):
            raise HTTPException(409, "Bản phối đang được tạo hoặc chờ xử lý, hãy dừng trước khi xóa.")
        t_dir = p.take_dir(tid)
        r2_prefix = ctx.media.prefix_for_dir(t_dir)
        p.delete_take(tid)
        ctx.media.delete_prefix(t_dir, prefix_override=r2_prefix)

    @router.get("/api/projects/{pid}/takes/{tid}/cover.mid")
    def get_take_midi(pid: str, tid: str, request: Request):
        user = resolve_request_user(request, allow_query_token=True)
        p = ctx.open_project(pid, user, check_access=True)
        take = ctx.find_take(p, tid)
        path = p.take_midi(tid)
        if not path.is_file():
            ctx.media.ensure_local(path)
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
        return ctx.serve_media(
            path,
            not_found_msg="Bản phối này chưa tạo xong tệp MIDI.",
            media_type="audio/midi",
            filename=name,
            request=request,
        )

    @router.post("/api/projects/{pid}/takes/{tid}/score")
    def score_take(pid: str, tid: str, body: ScoreIn, request: Request):
        """Xuất bản nhạc phổ (MusicXML) cho một bản phối đã hoàn tất."""
        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        take = ctx.find_take(p, tid)
        if take["state"] != "done":
            raise HTTPException(400, "Chỉ có thể xuất bản nhạc cho bản phối đã hoàn tất.")
        try:
            entry = ctx.engine.score_entry(body.model)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if is_commercial_safe_mode() and is_non_commercial_model(entry.id, entry.spec, entry.kind):
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: mô hình xuất Sheet bằng AI GPU (CC BY-NC 4.0) bị khóa. Hãy sử dụng tính năng 'Tạo Sheet & ngón tay' (CPU tức thì, bản quyền MIT).",
            )
        if p.audio_path is None and not (p.dir / "sheetsage.json").is_file():
            raise HTTPException(400, "Xuất bản nhạc cần thông tin nhịp từ âm thanh gốc. Vui lòng dùng dự án có tệp âm thanh.")
        if any(j.kind == "score" and tid in j.takes for j in ctx.runner.active_for(pid)):
            raise HTTPException(409, "Bản phối này đang được chuyển thành bản nhạc.")
        prev_score = take.get("score")
        score = {"state": "queued", "error": None, "model": {"id": entry.id, "label": entry.label}}
        p.update_take(tid, score={**(prev_score or {}), **score})
        take_dur = take.get("duration") or probe_media_duration_sec(p.take_midi(tid)) or probe_media_duration_sec(p.source_path)
        try:
            ctx.submit_tracked_job("score", pid, [tid], user=user, audio_duration_sec=take_dur, request=request)
        except HTTPException:
            p.update_take(tid, score=prev_score)
            raise
        return ctx.detail(p)

    @router.get("/api/projects/{pid}/takes/{tid}/score.musicxml")
    def get_take_score(
        pid: str,
        tid: str,
        request: Request,
        fingering: bool | None = None,
        hand_size: str | None = None,
    ):
        from ..piano_fingering import annotate_musicxml_with_fingering, normalize_hand_size

        user = resolve_request_user(request, allow_query_token=True)
        p = ctx.open_project(pid, user, check_access=True)
        take = ctx.find_take(p, tid)
        path = p.take_dir(tid) / "score.musicxml"
        if not path.is_file():
            ctx.media.ensure_local(path)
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
                    "Content-Disposition": attachment(name),
                    "Cache-Control": "no-cache",
                    "X-Fingering-Hand-Size": h_size,
                    "X-Fingering-Ergonomic-Score": str(report.get("ergonomic_score", "")),
                    "X-Fingering-Enabled": "1" if inc_f else "0",
                },
            )
        return ctx.serve_media(
            path,
            not_found_msg="Bản phối này chưa được xuất thành bản nhạc MusicXML.",
            media_type="application/vnd.recordare.musicxml+xml",
            filename=name,
            headers={"Cache-Control": "no-cache"},
            request=request,
        )

    @router.post("/api/projects/{pid}/takes/{tid}/instant-score")
    def instant_score_take(pid: str, tid: str, body: InstantScoreIn, request: Request):
        """Xuất tức thì bản nhạc Grand-Staff MusicXML kèm số ngón Viterbi (1–5) ngay trên CPU (<0.3s)."""
        from ..adaptive_difficulty import detect_musical_key
        from ..midi_repair import _load_midi_elements
        from ..piano_fingering import midi_to_fingered_musicxml, normalize_hand_size

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        take = ctx.find_take(p, tid)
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
        ctx.media.put_file_async(out_xml)
        return {"project": ctx.detail(p), "summary": xml_summary, "detected_key": key_info}

    @router.get("/api/projects/{pid}/takes/{tid}/fingering")
    def get_take_fingering(pid: str, tid: str, request: Request, hand_size: str = "medium"):
        """Phân tích độ khó 5 trục, nhận diện giọng Krumhansl-Schmuckler & gợi ý ngón tay Viterbi (1–5)."""
        from ..adaptive_difficulty import detect_musical_key, evaluate_piano_difficulty
        from ..midi_repair import _load_midi_elements
        from ..piano_fingering import compute_piano_fingering, normalize_hand_size

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        take = ctx.find_take(p, tid)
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

    @router.get("/api/projects/{pid}/takes/{tid}/view")
    def get_take_view(pid: str, tid: str, request: Request):
        from ..midi_view import cover_view

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        ctx.find_take(p, tid)
        path = p.take_midi(tid)
        if not path.is_file():
            raise HTTPException(404, "Bản phối này chưa tạo xong tệp MIDI.")
        return cover_view(path)

    return router


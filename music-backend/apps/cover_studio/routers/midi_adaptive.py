"""Smart MIDI Repair and Adaptive 4-Level Difficulty / Viterbi Fingering routes."""

from __future__ import annotations

import shutil

from fastapi import APIRouter, HTTPException, Request

from ..auth_guard import resolve_request_user
from ..project import Project, now
from ..schemas import (
    STUDIO_DEFAULTS,
    AdaptiveArrangeApplyIn,
    AdaptiveArrangeBatchIn,
    AdaptiveArrangePreviewIn,
    MidiRepairApplyIn,
    MidiRepairPreviewIn,
    MidiRepairRevertIn,
    studio_params,
)
from .context import AppContext


def build_midi_adaptive_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    def _resolve_repair_target(p: Project, target: str, take_id: str | None):
        from ..midi_view import source_view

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
        take = ctx.find_take(p, take_id)
        if take.get("state") != "done":
            raise HTTPException(400, "Chỉ hỗ trợ sửa MIDI cho Take đã tạo xong.")
        midi_path = p.take_midi(take_id)
        if not midi_path.is_file():
            raise HTTPException(404, "Không tìm thấy tệp MIDI của Take này.")
        return midi_path, False, p.take_dir(take_id) / "cover.orig.mid", take, source_beats, source_chords

    # ------------------------------------------------------------ Smart MIDI Repair
    @router.post("/api/projects/{pid}/midi-repair/preview")
    def preview_project_midi_repair(pid: str, body: MidiRepairPreviewIn, request: Request):
        from ..midi_repair import RepairOptions, preview_midi_repair

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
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

    @router.post("/api/projects/{pid}/midi-repair/apply")
    def apply_project_midi_repair(pid: str, body: MidiRepairApplyIn, request: Request):
        from ..midi_repair import RepairOptions, write_repaired_midi

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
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
            ctx.media.sync_dir_async(p.take_dir(new_tid))
            return {"project": ctx.detail(p), "created_take_id": new_tid, "summary": summary}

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
            ctx.media.sync_dir_async(p.take_dir(body.take_id))
            return {"project": ctx.detail(p), "updated_take_id": body.take_id, "has_backup": True, "summary": summary}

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
            ctx.media.put_file_async(midi_path)
            return {"project": ctx.detail(p), "has_backup": True, "summary": summary}

        raise HTTPException(400, f"Chế độ lưu không hợp lệ: {mode}")

    @router.post("/api/projects/{pid}/midi-repair/revert")
    def revert_project_midi_repair(pid: str, body: MidiRepairRevertIn, request: Request):
        from ..midi_view import cover_view

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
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
        ctx.media.put_file_async(midi_path)
        return {"project": ctx.detail(p), "reverted": True}

    # ------------------------------------------------------------ Adaptive Difficulty & Viterbi Auto-Fingering
    @router.get("/api/adaptive-difficulty/specs")
    def get_adaptive_difficulty_specs():
        from ..adaptive_difficulty import DIFFICULTY_SPECS
        from ..piano_fingering import VALID_HAND_SIZES

        return {
            "levels": list(DIFFICULTY_SPECS),
            "hand_sizes": [
                {"id": "small", "label": "Tay nhỏ (Small)", "desc": "Phù hợp học sinh / tầm tay gọn (~quãng 7–8)"},
                {"id": "medium", "label": "Tay vừa (Medium)", "desc": "Cỡ tay người trưởng thành tiêu chuẩn (~quãng 8–9)"},
                {"id": "large", "label": "Tay lớn (Large)", "desc": "Tầm tay rộng / nghệ sĩ biểu diễn (~quãng 9–10)"},
            ],
            "valid_hand_sizes": list(VALID_HAND_SIZES),
        }

    @router.post("/api/projects/{pid}/adaptive-difficulty/preview")
    def preview_project_adaptive_difficulty(pid: str, body: AdaptiveArrangePreviewIn, request: Request):
        from ..adaptive_difficulty import ArrangeOptions, preview_adaptive_arrangement

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
        midi_path, _is_src, _backup, _take, beats, chords = _resolve_repair_target(p, body.target, body.take_id)
        opts = ArrangeOptions.from_dict(body.model_dump())
        return preview_adaptive_arrangement(
            midi_path,
            opts,
            source_beats=beats,
            source_chords=chords,
        )

    @router.post("/api/projects/{pid}/adaptive-difficulty/apply")
    def apply_project_adaptive_difficulty(pid: str, body: AdaptiveArrangeApplyIn, request: Request):
        from ..adaptive_difficulty import DIFFICULTY_SPECS, ArrangeOptions, write_adaptive_arrangement

        user = resolve_request_user(request)
        p = ctx.open_project(pid, user, check_access=True)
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
        ctx.media.sync_dir_async(p.take_dir(new_tid))
        return {"project": ctx.detail(p), "created_take_id": new_tid, "summary": summary}

    @router.post("/api/projects/{pid}/adaptive-difficulty/batch")
    def apply_project_adaptive_difficulty_batch(pid: str, body: AdaptiveArrangeBatchIn, request: Request):
        """Academy-exclusive: generate all 4 difficulty levels + 4 fingered MusicXML scores in one click."""
        from ..adaptive_difficulty import DIFFICULTY_SPECS, ArrangeOptions, write_adaptive_arrangement

        user = resolve_request_user(request)
        ent = ctx.usage.get_user_entitlements(user)
        if not ent.get("batch_four_levels"):
            raise HTTPException(
                403,
                "Tính năng tạo trọn bộ học liệu 4 trình độ & 4 bản nhạc hàng loạt chỉ dành cho gói Học viện (Academy). "
                "Vui lòng nâng cấp gói Học viện để mở khóa (nạp lẻ credit không đổi gói).",
            )
        p = ctx.open_project(pid, user, check_access=True)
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
                ctx.media.sync_dir_async(p.take_dir(new_tid))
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

        return {"project": ctx.detail(p), "created_takes": created_takes, "count": len(created_takes)}

    return router


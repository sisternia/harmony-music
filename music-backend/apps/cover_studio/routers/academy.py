"""B2B Piano Academy / Classroom API routes (P3-02).

Endpoints:
- GET    /api/academy/overview                       : Teaching classrooms + enrolled classrooms + entitlements
- POST   /api/academy/classrooms                     : Create classroom (requires active Academy plan or ADMIN)
- GET    /api/academy/classrooms/{cid}               : Classroom detail, roster, assignments (+ viewer progress)
- PATCH  /api/academy/classrooms/{cid}               : Update classroom metadata or regenerate invite code
- DELETE /api/academy/classrooms/{cid}               : Delete classroom (teacher or ADMIN)
- POST   /api/academy/classrooms/join                : Join classroom via invite code (free for any authenticated student)
- DELETE /api/academy/classrooms/{cid}/students/{sid}: Remove student (teacher) or leave classroom (student)
- POST   /api/academy/classrooms/{cid}/assignments   : Assign a finished fingered piano take to the classroom
- DELETE /api/academy/assignments/{aid}              : Delete assignment (teacher or ADMIN)
- GET    /api/academy/assignments/{aid}/play         : Authorized PianoSong + fingered MusicXML payload for practice
- GET    /api/academy/classrooms/{cid}/gradebook     : Teacher AI Piano Coach progress matrix & analytics
- GET    /api/academy/classrooms/{cid}/gradebook.csv : UTF-8 BOM CSV export of student Coach progress
- POST   /api/academy/submissions/{sid}/feedback     : Teacher leaves written feedback on a student submission
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from ..auth_guard import AuthUser, resolve_request_user
from ..schemas import (
    AcademyAssignmentCreateIn,
    AcademyClassroomCreateIn,
    AcademyClassroomPatchIn,
    AcademyFeedbackIn,
    AcademyJoinIn,
)
from .context import AppContext, attachment


def _require_authenticated(request: Request) -> AuthUser:
    user = resolve_request_user(request, required=True)
    if user is None:
        raise HTTPException(401, "Vui lòng đăng nhập để sử dụng tính năng Lớp học & Học viện.")
    return user


def _require_academy_teacher(ctx: AppContext, user: AuthUser) -> dict:
    ent = ctx.usage.get_user_entitlements(user)
    if user.is_admin or ent.get("academy_classrooms"):
        return ent
    raise HTTPException(
        403,
        "Tính năng tạo và quản lý Lớp học Piano dành riêng cho gói Học viện (Academy). "
        "Học viên vẫn có thể tham gia lớp bằng mã mời hoàn toàn miễn phí.",
    )


def _assert_classroom_teacher(classroom: dict, user: AuthUser) -> None:
    if user.is_admin or int(classroom["teacher_id"]) == int(user.user_id):
        return
    raise HTTPException(403, "Chỉ giáo viên phụ trách lớp học này mới có quyền thực hiện thao tác này.")


def _assert_classroom_member(ctx: AppContext, classroom: dict, user: AuthUser) -> str:
    if user.is_admin or int(classroom["teacher_id"]) == int(user.user_id):
        return "teacher"
    if ctx.academy.is_enrolled(int(classroom["id"]), int(user.user_id)):
        return "student"
    raise HTTPException(403, "Bạn chưa tham gia lớp học này. Hãy nhập mã mời từ giáo viên để truy cập.")


def build_academy_router(ctx: AppContext) -> APIRouter:
    router = APIRouter()

    @router.get("/api/academy/overview")
    def academy_overview(request: Request):
        user = _require_authenticated(request)
        ent = ctx.usage.get_user_entitlements(user)
        overview = ctx.academy.list_user_overview(user)
        return {
            "can_create_classroom": bool(user.is_admin or ent.get("academy_classrooms")),
            "entitlements": ent,
            "teaching": overview["teaching"],
            "enrolled": overview["enrolled"],
        }

    @router.post("/api/academy/classrooms", status_code=201)
    def create_classroom(body: AcademyClassroomCreateIn, request: Request):
        user = _require_authenticated(request)
        ent = _require_academy_teacher(ctx, user)
        max_cls = int(ent.get("max_classrooms") or 20)
        if not user.is_admin and max_cls > 0:
            current = ctx.academy.count_teacher_classrooms(user.user_id)
            if current >= max_cls:
                raise HTTPException(
                    403,
                    f"Gói Học viện hiện cho phép tối đa {max_cls} lớp học đang hoạt động. "
                    "Hãy lưu trữ hoặc xóa bớt lớp cũ trước khi tạo thêm.",
                )
        try:
            classroom = ctx.academy.create_classroom(
                teacher=user,
                name=body.name,
                description=body.description,
                level_tag=body.level_tag,
                teacher_name=body.teacher_name,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"classroom": classroom}

    @router.post("/api/academy/classrooms/join")
    def join_classroom(body: AcademyJoinIn, request: Request):
        user = _require_authenticated(request)
        try:
            res = ctx.academy.join_by_invite_code(
                student=user,
                invite_code=body.invite_code,
                display_name=body.display_name,
                max_students=100,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except OverflowError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return res

    @router.get("/api/academy/classrooms/{cid}")
    def get_classroom_detail(cid: int, request: Request):
        user = _require_authenticated(request)
        cls = ctx.academy.get_classroom(cid)
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        role = _assert_classroom_member(ctx, cls, user)
        students = ctx.academy.list_classroom_students(cid)
        assignments = ctx.academy.list_assignments_for_classroom(
            cid,
            viewer_student_id=user.user_id if role == "student" else None,
        )
        return {
            "classroom": cls,
            "role": role,
            "students": students,
            "assignments": assignments,
        }

    @router.patch("/api/academy/classrooms/{cid}")
    def patch_classroom(cid: int, body: AcademyClassroomPatchIn, request: Request):
        user = _require_authenticated(request)
        cls = ctx.academy.get_classroom(cid)
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_teacher(cls, user)
        try:
            updated = ctx.academy.update_classroom(
                cid,
                name=body.name,
                description=body.description,
                level_tag=body.level_tag,
                archived=body.archived,
                regenerate_invite=body.regenerate_invite,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"classroom": updated}

    @router.delete("/api/academy/classrooms/{cid}", status_code=204)
    def delete_classroom(cid: int, request: Request):
        user = _require_authenticated(request)
        cls = ctx.academy.get_classroom(cid)
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_teacher(cls, user)
        ctx.academy.delete_classroom(cid)

    @router.delete("/api/academy/classrooms/{cid}/students/{student_id}", status_code=204)
    def remove_classroom_student(cid: int, student_id: int, request: Request):
        user = _require_authenticated(request)
        cls = ctx.academy.get_classroom(cid)
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        is_teacher = user.is_admin or int(cls["teacher_id"]) == int(user.user_id)
        is_self = int(user.user_id) == int(student_id)
        if not is_teacher and not is_self:
            raise HTTPException(403, "Bạn không có quyền gỡ học viên này khỏi lớp.")
        removed = ctx.academy.remove_student(cid, student_id)
        if not removed:
            raise HTTPException(404, "Học viên không có trong danh sách lớp.")

    @router.post("/api/academy/classrooms/{cid}/assignments", status_code=201)
    def create_assignment(cid: int, body: AcademyAssignmentCreateIn, request: Request):
        user = _require_authenticated(request)
        cls = ctx.academy.get_classroom(cid)
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_teacher(cls, user)
        _require_academy_teacher(ctx, user)

        project = ctx.open_project(body.project_id, user, check_access=True)
        take = ctx.find_take(project, body.take_id)
        midi_path = project.take_midi(body.take_id)
        if take.get("state") != "done" or not midi_path.is_file():
            raise HTTPException(400, "Chỉ có thể giao bản phối (Take) đã hoàn tất và có tệp MIDI.")

        take_lbl = (take.get("name") or f"Take {take['number']}").strip()
        default_title = f"{project.data.get('title') or body.project_id} · {take_lbl}"
        resolved_title = (body.title or "").strip() or default_title
        h_size = (body.hand_size or take.get("hand_size") or "medium").strip().lower()

        # Ensure an underlying share token exists for stable metadata reference
        share = ctx.usage.create_or_get_share(
            project_id=body.project_id,
            take_id=body.take_id,
            user=user,
            title=project.data.get("title") or body.project_id,
            subtitle=take_lbl,
            difficulty_level=take.get("difficulty_level"),
            difficulty_score=take.get("difficulty_score"),
            ergonomic_score=take.get("ergonomic_score"),
            hand_size=h_size,
        )

        assignment = ctx.academy.create_assignment(
            classroom_id=cid,
            teacher_id=user.user_id,
            title=resolved_title,
            instructions=body.instructions,
            project_id=body.project_id,
            take_id=body.take_id,
            share_token=str(share.get("token") or ""),
            difficulty_level=take.get("difficulty_level"),
            hand_size=h_size,
            include_fingering=body.include_fingering,
            target_score=body.target_score,
            target_tempo_pct=body.target_tempo_pct,
            practice_hand=body.practice_hand,
            due_at=body.due_at,
        )
        return {"assignment": assignment}

    @router.delete("/api/academy/assignments/{aid}", status_code=204)
    def delete_assignment(aid: int, request: Request):
        user = _require_authenticated(request)
        asn = ctx.academy.get_assignment(aid)
        if asn is None:
            raise HTTPException(404, "Không tìm thấy bài tập.")
        cls = ctx.academy.get_classroom(int(asn["classroom_id"]))
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_teacher(cls, user)
        ctx.academy.delete_assignment(aid)

    @router.get("/api/academy/assignments/{aid}/play")
    def play_assignment(aid: int, request: Request):
        """Return playable MIDI cover view + fingered MusicXML for an enrolled student or teacher."""
        from ..midi_view import cover_view, source_view
        from ..piano_fingering import (
            annotate_musicxml_with_fingering,
            midi_to_fingered_musicxml,
            normalize_hand_size,
        )

        user = _require_authenticated(request)
        asn = ctx.academy.get_assignment(aid)
        if asn is None:
            raise HTTPException(404, "Không tìm thấy bài tập.")
        cls = ctx.academy.get_classroom(int(asn["classroom_id"]))
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_member(ctx, cls, user)

        pid = str(asn["project_id"])
        tid = str(asn["take_id"])
        project = ctx.open_project(pid, None, check_access=False)
        take = ctx.find_take(project, tid)
        midi_path = project.take_midi(tid)
        if take.get("state") != "done" or not midi_path.is_file():
            raise HTTPException(404, "Bản phối MIDI của bài tập không còn tồn tại.")

        cover = cover_view(midi_path)
        src_view = source_view(project.source_path) if project.has_source else None
        h_size = normalize_hand_size(asn.get("hand_size") or take.get("hand_size") or "medium")
        want_fingering = bool(asn.get("include_fingering", True))

        musicxml: str | None = None
        fingering_summary: dict | None = None
        score_file = project.take_dir(tid) / "score.musicxml"
        if score_file.is_file():
            try:
                musicxml, fingering_summary = annotate_musicxml_with_fingering(
                    score_file.read_text(encoding="utf-8"),
                    hand_size=h_size,
                    include_fingering=want_fingering,
                )
            except Exception:
                musicxml = None

        if not musicxml:
            try:
                musicxml, fingering_summary = midi_to_fingered_musicxml(
                    midi_path,
                    title=asn["title"],
                    hand_size=h_size,
                    include_fingering=want_fingering,
                )
            except Exception:
                musicxml = None

        return {
            "assignment": {
                **asn,
                "classroom_name": cls["name"],
                "teacher_name": cls["teacher_name"],
            },
            "cover": cover,
            "source": {
                "beats": src_view.get("beats", []) if src_view else [],
                "downbeats": src_view.get("downbeats", []) if src_view else [],
                "chords": src_view.get("chords", []) if src_view else [],
            },
            "musicxml": musicxml,
            "fingering_summary": fingering_summary,
        }

    @router.get("/api/academy/classrooms/{cid}/gradebook")
    def get_gradebook(cid: int, request: Request):
        user = _require_authenticated(request)
        cls = ctx.academy.get_classroom(cid)
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_teacher(cls, user)
        gb = ctx.academy.build_gradebook(cid)
        if gb is None:
            raise HTTPException(404, "Không tìm thấy dữ liệu lớp học.")
        return gb

    @router.get("/api/academy/classrooms/{cid}/gradebook.csv")
    def export_gradebook_csv(cid: int, request: Request):
        user = _require_authenticated(request)
        cls = ctx.academy.get_classroom(cid)
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_teacher(cls, user)
        csv_text = ctx.academy.export_gradebook_csv(cid)
        if csv_text is None:
            raise HTTPException(404, "Không tìm thấy dữ liệu lớp học.")
        filename = f"harmony-academy-gradebook-{cid}.csv"
        return Response(
            content=csv_text.encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": attachment(filename)},
        )

    @router.post("/api/academy/submissions/{sid}/feedback")
    def save_submission_feedback(sid: int, body: AcademyFeedbackIn, request: Request):
        user = _require_authenticated(request)
        sub = ctx.academy.get_submission(sid)
        if sub is None:
            raise HTTPException(404, "Không tìm thấy lượt luyện tập của học viên.")
        cls = ctx.academy.get_classroom(int(sub["classroom_id"]))
        if cls is None:
            raise HTTPException(404, "Không tìm thấy lớp học.")
        _assert_classroom_teacher(cls, user)
        updated = ctx.academy.set_teacher_feedback(sid, body.feedback)
        return {"submission": updated}

    return router


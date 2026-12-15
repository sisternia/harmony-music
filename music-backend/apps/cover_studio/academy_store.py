"""B2B Piano Academy / Classroom persistence store (P3-02).

Supports both PostgreSQL 16 (shared with Django Accounts) and local SQLite WAL via
`cover_studio.db.Database`. Manages:
- `academy_classrooms`  : Teacher-owned piano classes with shareable invite codes (`HA-XXXXXX`)
- `academy_enrollments` : Student rosters (free to join for any authenticated student)
- `academy_assignments` : Assigned fingered piano takes with difficulty, hand size & Coach targets
- `academy_submissions` : Auto-captured AI Piano Coach practice scores + teacher feedback
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import json
import secrets
import threading
from typing import Any

from .auth_guard import AuthUser
from .db import Database

VALID_LEVEL_TAGS = frozenset({"beginner", "intermediate", "concert", "vocal", "mixed"})
VALID_HAND_SIZES = frozenset({"small", "medium", "large"})
VALID_PRACTICE_HANDS = frozenset({"both", "R", "L"})
_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _display_name_from_email(email: str) -> str:
    raw = (email or "").strip()
    if "@" in raw:
        return raw.split("@", 1)[0]
    return raw or "Học viên"


def _normalize_invite_code(code: str) -> str:
    cleaned = "".join(ch for ch in (code or "").strip().upper() if ch.isalnum())
    if cleaned.startswith("HA") and len(cleaned) == 8:
        return f"HA-{cleaned[2:]}"
    if len(cleaned) == 6:
        return f"HA-{cleaned}"
    return (code or "").strip().upper()


def _generate_invite_code() -> str:
    suffix = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(6))
    return f"HA-{suffix}"


class AcademyStore:
    """Thread-safe dual-backend store for B2B Piano Classrooms, Assignments & AI Coach Gradebook."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.RLock()
        self._init_schema()

    def _init_schema(self) -> None:
        pk = "BIGSERIAL PRIMARY KEY" if self.db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self._lock, self.db.connect() as conn:
            conn.executescript(
                f"""
                CREATE TABLE IF NOT EXISTS academy_classrooms (
                    id {pk},
                    teacher_id INTEGER NOT NULL,
                    teacher_email TEXT NOT NULL,
                    teacher_name TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    level_tag TEXT NOT NULL DEFAULT 'mixed',
                    invite_code TEXT NOT NULL UNIQUE,
                    archived INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_academy_classrooms_teacher
                    ON academy_classrooms (teacher_id, archived);
                CREATE INDEX IF NOT EXISTS idx_academy_classrooms_invite
                    ON academy_classrooms (invite_code);

                CREATE TABLE IF NOT EXISTS academy_enrollments (
                    id {pk},
                    classroom_id INTEGER NOT NULL,
                    student_id INTEGER NOT NULL,
                    student_email TEXT NOT NULL,
                    student_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'student',
                    status TEXT NOT NULL DEFAULT 'active',
                    joined_at TEXT NOT NULL,
                    UNIQUE (classroom_id, student_id)
                );
                CREATE INDEX IF NOT EXISTS idx_academy_enrollments_student
                    ON academy_enrollments (student_id, status);
                CREATE INDEX IF NOT EXISTS idx_academy_enrollments_classroom
                    ON academy_enrollments (classroom_id, status);

                CREATE TABLE IF NOT EXISTS academy_assignments (
                    id {pk},
                    classroom_id INTEGER NOT NULL,
                    teacher_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    instructions TEXT NOT NULL DEFAULT '',
                    project_id TEXT NOT NULL,
                    take_id TEXT NOT NULL,
                    share_token TEXT NOT NULL DEFAULT '',
                    difficulty_level TEXT,
                    hand_size TEXT NOT NULL DEFAULT 'medium',
                    include_fingering INTEGER NOT NULL DEFAULT 1,
                    target_score INTEGER NOT NULL DEFAULT 80,
                    target_tempo_pct INTEGER NOT NULL DEFAULT 100,
                    practice_hand TEXT NOT NULL DEFAULT 'both',
                    due_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_academy_assignments_classroom
                    ON academy_assignments (classroom_id, created_at);

                CREATE TABLE IF NOT EXISTS academy_submissions (
                    id {pk},
                    assignment_id INTEGER NOT NULL,
                    classroom_id INTEGER NOT NULL,
                    student_id INTEGER NOT NULL,
                    student_email TEXT NOT NULL,
                    student_name TEXT NOT NULL,
                    practice_session_id INTEGER,
                    mode TEXT NOT NULL DEFAULT 'wait',
                    practice_hand TEXT NOT NULL DEFAULT 'both',
                    speed REAL NOT NULL DEFAULT 1.0,
                    score_total INTEGER NOT NULL DEFAULT 0,
                    pitch_accuracy REAL NOT NULL DEFAULT 0.0,
                    timing_accuracy REAL NOT NULL DEFAULT 0.0,
                    avg_timing_ms REAL NOT NULL DEFAULT 0.0,
                    hits INTEGER NOT NULL DEFAULT 0,
                    misses INTEGER NOT NULL DEFAULT 0,
                    max_streak INTEGER NOT NULL DEFAULT 0,
                    duration_sec REAL NOT NULL DEFAULT 0.0,
                    weak_spots_json TEXT NOT NULL DEFAULT '[]',
                    passed INTEGER NOT NULL DEFAULT 0,
                    teacher_feedback TEXT NOT NULL DEFAULT '',
                    teacher_feedback_at TEXT,
                    submitted_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_academy_submissions_assignment_student
                    ON academy_submissions (assignment_id, student_id, submitted_at);
                CREATE INDEX IF NOT EXISTS idx_academy_submissions_classroom
                    ON academy_submissions (classroom_id, student_id);
                """
            )

    @staticmethod
    def _serialize_classroom(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "teacher_id": int(row["teacher_id"]),
            "teacher_email": str(row["teacher_email"]),
            "teacher_name": str(row["teacher_name"]),
            "name": str(row["name"]),
            "description": str(row.get("description") or ""),
            "level_tag": str(row.get("level_tag") or "mixed"),
            "invite_code": str(row["invite_code"]),
            "archived": bool(row.get("archived")),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _serialize_assignment(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "classroom_id": int(row["classroom_id"]),
            "teacher_id": int(row["teacher_id"]),
            "title": str(row["title"]),
            "instructions": str(row.get("instructions") or ""),
            "project_id": str(row["project_id"]),
            "take_id": str(row["take_id"]),
            "share_token": str(row.get("share_token") or ""),
            "difficulty_level": row.get("difficulty_level"),
            "hand_size": str(row.get("hand_size") or "medium"),
            "include_fingering": bool(row.get("include_fingering", 1)),
            "target_score": int(row.get("target_score") or 80),
            "target_tempo_pct": int(row.get("target_tempo_pct") or 100),
            "practice_hand": str(row.get("practice_hand") or "both"),
            "due_at": row.get("due_at"),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _serialize_submission(row: dict[str, Any]) -> dict[str, Any]:
        raw_spots = row.get("weak_spots_json") or "[]"
        try:
            spots = json.loads(raw_spots) if isinstance(raw_spots, str) else list(raw_spots)
        except Exception:
            spots = []
        return {
            "id": int(row["id"]),
            "assignment_id": int(row["assignment_id"]),
            "classroom_id": int(row["classroom_id"]),
            "student_id": int(row["student_id"]),
            "student_email": str(row["student_email"]),
            "student_name": str(row["student_name"]),
            "practice_session_id": int(row["practice_session_id"]) if row.get("practice_session_id") is not None else None,
            "mode": str(row.get("mode") or "wait"),
            "practice_hand": str(row.get("practice_hand") or "both"),
            "speed": float(row.get("speed") or 1.0),
            "score_total": int(row.get("score_total") or 0),
            "pitch_accuracy": float(row.get("pitch_accuracy") or 0.0),
            "timing_accuracy": float(row.get("timing_accuracy") or 0.0),
            "avg_timing_ms": float(row.get("avg_timing_ms") or 0.0),
            "hits": int(row.get("hits") or 0),
            "misses": int(row.get("misses") or 0),
            "max_streak": int(row.get("max_streak") or 0),
            "duration_sec": float(row.get("duration_sec") or 0.0),
            "weak_spots": spots,
            "passed": bool(row.get("passed")),
            "teacher_feedback": str(row.get("teacher_feedback") or ""),
            "teacher_feedback_at": row.get("teacher_feedback_at"),
            "submitted_at": str(row["submitted_at"]),
        }

    def _next_unique_invite_code(self, conn: Any) -> str:
        for _ in range(16):
            candidate = _generate_invite_code()
            exists = conn.execute(
                "SELECT 1 FROM academy_classrooms WHERE invite_code = ?",
                (candidate,),
            ).fetchone()
            if exists is None:
                return candidate
        raise RuntimeError("Không thể sinh mã mời lớp học duy nhất.")

    # ------------------------------------------------------------ Classrooms
    def count_teacher_classrooms(self, teacher_id: int) -> int:
        with self._lock, self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM academy_classrooms WHERE teacher_id = ? AND archived = 0",
                (teacher_id,),
            ).fetchone()
            return int(row["c"]) if row else 0

    def create_classroom(
        self,
        *,
        teacher: AuthUser,
        name: str,
        description: str = "",
        level_tag: str = "mixed",
        teacher_name: str = "",
    ) -> dict[str, Any]:
        clean_name = (name or "").strip()[:120]
        if not clean_name:
            raise ValueError("Tên lớp học không được để trống.")
        norm_level = level_tag if level_tag in VALID_LEVEL_TAGS else "mixed"
        t_name = (teacher_name or "").strip()[:80] or _display_name_from_email(teacher.email)
        now = _utc_now()
        with self._lock, self.db.connect() as conn:
            code = self._next_unique_invite_code(conn)
            cid = conn.insert_returning_id(
                """
                INSERT INTO academy_classrooms (
                    teacher_id, teacher_email, teacher_name, name, description,
                    level_tag, invite_code, archived, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    teacher.user_id,
                    teacher.email,
                    t_name,
                    clean_name,
                    (description or "").strip()[:500],
                    norm_level,
                    code,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM academy_classrooms WHERE id = ?", (cid,)).fetchone()
            item = self._serialize_classroom(dict(row))
            item["student_count"] = 0
            item["assignment_count"] = 0
            item["avg_score"] = None
            return item

    def get_classroom(self, classroom_id: int) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM academy_classrooms WHERE id = ?", (classroom_id,)).fetchone()
            return self._serialize_classroom(dict(row)) if row else None

    def update_classroom(
        self,
        classroom_id: int,
        *,
        name: str | None = None,
        description: str | None = None,
        level_tag: str | None = None,
        archived: bool | None = None,
        regenerate_invite: bool = False,
    ) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM academy_classrooms WHERE id = ?", (classroom_id,)).fetchone()
            if row is None:
                return None
            cur = dict(row)
            new_name = cur["name"]
            if name is not None:
                cleaned = name.strip()[:120]
                if not cleaned:
                    raise ValueError("Tên lớp học không được để trống.")
                new_name = cleaned
            new_desc = cur["description"] if description is None else description.strip()[:500]
            new_level = cur["level_tag"] if level_tag is None else (level_tag if level_tag in VALID_LEVEL_TAGS else cur["level_tag"])
            new_archived = int(bool(cur["archived"])) if archived is None else int(bool(archived))
            new_code = self._next_unique_invite_code(conn) if regenerate_invite else cur["invite_code"]
            now = _utc_now()
            conn.execute(
                """
                UPDATE academy_classrooms
                SET name = ?, description = ?, level_tag = ?, archived = ?, invite_code = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name, new_desc, new_level, new_archived, new_code, now, classroom_id),
            )
            updated = conn.execute("SELECT * FROM academy_classrooms WHERE id = ?", (classroom_id,)).fetchone()
            return self._serialize_classroom(dict(updated))

    def delete_classroom(self, classroom_id: int) -> bool:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT id FROM academy_classrooms WHERE id = ?", (classroom_id,)).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM academy_submissions WHERE classroom_id = ?", (classroom_id,))
            conn.execute("DELETE FROM academy_assignments WHERE classroom_id = ?", (classroom_id,))
            conn.execute("DELETE FROM academy_enrollments WHERE classroom_id = ?", (classroom_id,))
            conn.execute("DELETE FROM academy_classrooms WHERE id = ?", (classroom_id,))
            return True

    # ------------------------------------------------------------ Enrollments
    def is_enrolled(self, classroom_id: int, student_id: int) -> bool:
        with self._lock, self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM academy_enrollments
                WHERE classroom_id = ? AND student_id = ? AND status = 'active'
                """,
                (classroom_id, student_id),
            ).fetchone()
            return row is not None

    def count_active_students(self, classroom_id: int) -> int:
        with self._lock, self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM academy_enrollments WHERE classroom_id = ? AND status = 'active'",
                (classroom_id,),
            ).fetchone()
            return int(row["c"]) if row else 0

    def join_by_invite_code(
        self,
        *,
        student: AuthUser,
        invite_code: str,
        display_name: str = "",
        max_students: int = 100,
    ) -> dict[str, Any]:
        norm_code = _normalize_invite_code(invite_code)
        if not norm_code:
            raise ValueError("Vui lòng nhập mã mời lớp học hợp lệ.")
        s_name = (display_name or "").strip()[:80] or _display_name_from_email(student.email)
        now = _utc_now()
        with self._lock, self.db.connect() as conn:
            cls_row = conn.execute(
                "SELECT * FROM academy_classrooms WHERE invite_code = ?",
                (norm_code,),
            ).fetchone()
            if cls_row is None:
                raise LookupError("Không tìm thấy lớp học với mã mời này. Hãy kiểm tra lại với giáo viên.")
            cls = self._serialize_classroom(dict(cls_row))
            if cls["archived"]:
                raise ValueError("Lớp học này đã được lưu trữ và không còn nhận thêm học viên.")
            if cls["teacher_id"] == student.user_id:
                return {"classroom": cls, "already_member": True, "role": "teacher"}

            existing = conn.execute(
                "SELECT * FROM academy_enrollments WHERE classroom_id = ? AND student_id = ?",
                (cls["id"], student.user_id),
            ).fetchone()
            if existing is not None:
                if existing["status"] == "active":
                    return {"classroom": cls, "already_member": True, "role": "student"}
                # Re-activate previously removed/left student
                active_cnt = int(
                    conn.execute(
                        "SELECT COUNT(*) AS c FROM academy_enrollments WHERE classroom_id = ? AND status = 'active'",
                        (cls["id"],),
                    ).fetchone()["c"]
                )
                if max_students > 0 and active_cnt >= max_students:
                    raise OverflowError(f"Lớp học đã đạt tối đa {max_students} học viên.")
                conn.execute(
                    """
                    UPDATE academy_enrollments
                    SET status = 'active', student_email = ?, student_name = ?, joined_at = ?
                    WHERE id = ?
                    """,
                    (student.email, s_name, now, int(existing["id"])),
                )
                return {"classroom": cls, "already_member": False, "role": "student"}

            active_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM academy_enrollments WHERE classroom_id = ? AND status = 'active'",
                    (cls["id"],),
                ).fetchone()["c"]
            )
            if max_students > 0 and active_cnt >= max_students:
                raise OverflowError(f"Lớp học đã đạt tối đa {max_students} học viên.")

            conn.insert_returning_id(
                """
                INSERT INTO academy_enrollments (
                    classroom_id, student_id, student_email, student_name, role, status, joined_at
                ) VALUES (?, ?, ?, ?, 'student', 'active', ?)
                """,
                (cls["id"], student.user_id, student.email, s_name, now),
            )
            return {"classroom": cls, "already_member": False, "role": "student"}

    def remove_student(self, classroom_id: int, student_id: int) -> bool:
        with self._lock, self.db.connect() as conn:
            row = conn.execute(
                "SELECT id FROM academy_enrollments WHERE classroom_id = ? AND student_id = ? AND status = 'active'",
                (classroom_id, student_id),
            ).fetchone()
            if row is None:
                return False
            conn.execute(
                "UPDATE academy_enrollments SET status = 'removed' WHERE id = ?",
                (int(row["id"]),),
            )
            return True

    def list_classroom_students(self, classroom_id: int) -> list[dict[str, Any]]:
        with self._lock, self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM academy_enrollments
                WHERE classroom_id = ? AND status = 'active'
                ORDER BY joined_at ASC
                """,
                (classroom_id,),
            ).fetchall()
            return [
                {
                    "id": int(r["id"]),
                    "student_id": int(r["student_id"]),
                    "student_email": str(r["student_email"]),
                    "student_name": str(r["student_name"]),
                    "role": str(r["role"]),
                    "joined_at": str(r["joined_at"]),
                }
                for r in rows
            ]

    # ------------------------------------------------------------ Overview (Teaching + Enrolled)
    def list_user_overview(self, user: AuthUser) -> dict[str, Any]:
        with self._lock, self.db.connect() as conn:
            teaching_rows = conn.execute(
                """
                SELECT * FROM academy_classrooms
                WHERE teacher_id = ?
                ORDER BY archived ASC, created_at DESC
                """,
                (user.user_id,),
            ).fetchall()

            teaching: list[dict[str, Any]] = []
            for r in teaching_rows:
                cls = self._serialize_classroom(dict(r))
                cid = cls["id"]
                s_cnt = int(
                    conn.execute(
                        "SELECT COUNT(*) AS c FROM academy_enrollments WHERE classroom_id = ? AND status = 'active'",
                        (cid,),
                    ).fetchone()["c"]
                )
                a_cnt = int(
                    conn.execute(
                        "SELECT COUNT(*) AS c FROM academy_assignments WHERE classroom_id = ?",
                        (cid,),
                    ).fetchone()["c"]
                )
                sub_agg = conn.execute(
                    """
                    SELECT COUNT(*) AS attempts, AVG(score_total) AS avg_score
                    FROM academy_submissions WHERE classroom_id = ?
                    """,
                    (cid,),
                ).fetchone()
                cls["student_count"] = s_cnt
                cls["assignment_count"] = a_cnt
                cls["submission_count"] = int(sub_agg["attempts"] or 0)
                cls["avg_score"] = round(float(sub_agg["avg_score"]), 1) if sub_agg["avg_score"] is not None else None
                teaching.append(cls)

            enrolled_rows = conn.execute(
                """
                SELECT c.*, e.joined_at AS my_joined_at
                FROM academy_enrollments e
                JOIN academy_classrooms c ON c.id = e.classroom_id
                WHERE e.student_id = ? AND e.status = 'active'
                ORDER BY e.joined_at DESC
                """,
                (user.user_id,),
            ).fetchall()

            enrolled: list[dict[str, Any]] = []
            for r in enrolled_rows:
                row_d = dict(r)
                cls = self._serialize_classroom(row_d)
                cid = cls["id"]
                a_cnt = int(
                    conn.execute(
                        "SELECT COUNT(*) AS c FROM academy_assignments WHERE classroom_id = ?",
                        (cid,),
                    ).fetchone()["c"]
                )
                passed_cnt = int(
                    conn.execute(
                        """
                        SELECT COUNT(DISTINCT assignment_id) AS c
                        FROM academy_submissions
                        WHERE classroom_id = ? AND student_id = ? AND passed = 1
                        """,
                        (cid, user.user_id),
                    ).fetchone()["c"]
                )
                my_agg = conn.execute(
                    """
                    SELECT COUNT(*) AS attempts, AVG(score_total) AS avg_score, MAX(submitted_at) AS last_at
                    FROM academy_submissions
                    WHERE classroom_id = ? AND student_id = ?
                    """,
                    (cid, user.user_id),
                ).fetchone()
                cls["joined_at"] = str(row_d.get("my_joined_at") or cls["created_at"])
                cls["assignment_count"] = a_cnt
                cls["passed_count"] = passed_cnt
                cls["my_attempts"] = int(my_agg["attempts"] or 0)
                cls["my_avg_score"] = round(float(my_agg["avg_score"]), 1) if my_agg["avg_score"] is not None else None
                cls["last_practiced_at"] = my_agg["last_at"]
                enrolled.append(cls)

            return {"teaching": teaching, "enrolled": enrolled}

    # ------------------------------------------------------------ Assignments
    def create_assignment(
        self,
        *,
        classroom_id: int,
        teacher_id: int,
        title: str,
        instructions: str,
        project_id: str,
        take_id: str,
        share_token: str,
        difficulty_level: str | None,
        hand_size: str = "medium",
        include_fingering: bool = True,
        target_score: int = 80,
        target_tempo_pct: int = 100,
        practice_hand: str = "both",
        due_at: str | None = None,
    ) -> dict[str, Any]:
        clean_title = (title or "").strip()[:160]
        if not clean_title:
            raise ValueError("Tiêu đề bài tập không được để trống.")
        norm_hand_size = hand_size if hand_size in VALID_HAND_SIZES else "medium"
        norm_hand = practice_hand if practice_hand in VALID_PRACTICE_HANDS else "both"
        clamped_score = max(0, min(100, int(target_score)))
        clamped_tempo = max(25, min(150, int(target_tempo_pct)))
        clean_due = (due_at or "").strip()[:32] or None
        now = _utc_now()
        with self._lock, self.db.connect() as conn:
            aid = conn.insert_returning_id(
                """
                INSERT INTO academy_assignments (
                    classroom_id, teacher_id, title, instructions, project_id, take_id,
                    share_token, difficulty_level, hand_size, include_fingering,
                    target_score, target_tempo_pct, practice_hand, due_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    classroom_id,
                    teacher_id,
                    clean_title,
                    (instructions or "").strip()[:1000],
                    project_id,
                    take_id,
                    share_token,
                    difficulty_level,
                    norm_hand_size,
                    int(bool(include_fingering)),
                    clamped_score,
                    clamped_tempo,
                    norm_hand,
                    clean_due,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM academy_assignments WHERE id = ?", (aid,)).fetchone()
            return self._serialize_assignment(dict(row))

    def get_assignment(self, assignment_id: int) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM academy_assignments WHERE id = ?", (assignment_id,)).fetchone()
            return self._serialize_assignment(dict(row)) if row else None

    def delete_assignment(self, assignment_id: int) -> bool:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT id FROM academy_assignments WHERE id = ?", (assignment_id,)).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM academy_submissions WHERE assignment_id = ?", (assignment_id,))
            conn.execute("DELETE FROM academy_assignments WHERE id = ?", (assignment_id,))
            return True

    def list_assignments_for_classroom(
        self,
        classroom_id: int,
        *,
        viewer_student_id: int | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock, self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM academy_assignments WHERE classroom_id = ? ORDER BY created_at DESC",
                (classroom_id,),
            ).fetchall()
            student_total = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM academy_enrollments WHERE classroom_id = ? AND status = 'active'",
                    (classroom_id,),
                ).fetchone()["c"]
            )
            out: list[dict[str, Any]] = []
            for r in rows:
                a = self._serialize_assignment(dict(r))
                aid = a["id"]
                agg = conn.execute(
                    """
                    SELECT
                        COUNT(DISTINCT student_id) AS attempted_students,
                        COUNT(DISTINCT CASE WHEN passed = 1 THEN student_id END) AS passed_students,
                        COUNT(*) AS total_attempts,
                        AVG(score_total) AS avg_score
                    FROM academy_submissions
                    WHERE assignment_id = ?
                    """,
                    (aid,),
                ).fetchone()
                a["stats"] = {
                    "total_students": student_total,
                    "attempted_students": int(agg["attempted_students"] or 0),
                    "passed_students": int(agg["passed_students"] or 0),
                    "total_attempts": int(agg["total_attempts"] or 0),
                    "avg_score": round(float(agg["avg_score"]), 1) if agg["avg_score"] is not None else None,
                }
                if viewer_student_id is not None:
                    my_rows = conn.execute(
                        """
                        SELECT * FROM academy_submissions
                        WHERE assignment_id = ? AND student_id = ?
                        ORDER BY submitted_at DESC
                        """,
                        (aid, viewer_student_id),
                    ).fetchall()
                    if my_rows:
                        serialized = [self._serialize_submission(dict(sr)) for sr in my_rows]
                        best = max(serialized, key=lambda x: (x["passed"], x["score_total"], x["pitch_accuracy"]))
                        latest = serialized[0]
                        feedback_item = next((x for x in serialized if x["teacher_feedback"]), None)
                        a["my_progress"] = {
                            "attempts": len(serialized),
                            "passed": any(x["passed"] for x in serialized),
                            "best_score": best["score_total"],
                            "latest_score": latest["score_total"],
                            "best_pitch_accuracy": best["pitch_accuracy"],
                            "best_timing_accuracy": best["timing_accuracy"],
                            "best_speed": best["speed"],
                            "last_submitted_at": latest["submitted_at"],
                            "teacher_feedback": feedback_item["teacher_feedback"] if feedback_item else "",
                            "teacher_feedback_at": feedback_item["teacher_feedback_at"] if feedback_item else None,
                        }
                    else:
                        a["my_progress"] = {
                            "attempts": 0,
                            "passed": False,
                            "best_score": None,
                            "latest_score": None,
                            "best_pitch_accuracy": None,
                            "best_timing_accuracy": None,
                            "best_speed": None,
                            "last_submitted_at": None,
                            "teacher_feedback": "",
                            "teacher_feedback_at": None,
                        }
                out.append(a)
            return out

    # ------------------------------------------------------------ Submissions (Auto-captured from AI Piano Coach)
    def record_submission(
        self,
        *,
        assignment_id: int,
        student: AuthUser,
        practice_session_id: int | None,
        mode: str,
        practice_hand: str,
        speed: float,
        score_total: int,
        pitch_accuracy: float,
        timing_accuracy: float,
        avg_timing_ms: float,
        hits: int,
        misses: int,
        max_streak: int,
        duration_sec: float,
        weak_spots: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            a_row = conn.execute("SELECT * FROM academy_assignments WHERE id = ?", (assignment_id,)).fetchone()
            if a_row is None:
                return None
            assignment = self._serialize_assignment(dict(a_row))
            cid = assignment["classroom_id"]

            # Verify student is either actively enrolled or the teacher testing their own assignment
            enr = conn.execute(
                """
                SELECT student_name FROM academy_enrollments
                WHERE classroom_id = ? AND student_id = ? AND status = 'active'
                """,
                (cid, student.user_id),
            ).fetchone()
            is_teacher = assignment["teacher_id"] == student.user_id
            if enr is None and not is_teacher and not student.is_admin:
                return None

            s_name = str(enr["student_name"]) if enr is not None else _display_name_from_email(student.email)
            norm_mode = mode if mode in ("wait", "flow") else "wait"
            norm_hand = practice_hand if practice_hand in VALID_PRACTICE_HANDS else "both"
            norm_speed = round(max(0.25, min(2.0, float(speed))), 2)
            norm_score = max(0, min(100, int(score_total)))
            speed_pct = int(round(norm_speed * 100))
            passed = int(norm_score >= assignment["target_score"] and speed_pct >= assignment["target_tempo_pct"])
            spots_json = json.dumps(list(weak_spots or [])[:5], ensure_ascii=False)
            now = _utc_now()

            sid = conn.insert_returning_id(
                """
                INSERT INTO academy_submissions (
                    assignment_id, classroom_id, student_id, student_email, student_name,
                    practice_session_id, mode, practice_hand, speed, score_total,
                    pitch_accuracy, timing_accuracy, avg_timing_ms, hits, misses,
                    max_streak, duration_sec, weak_spots_json, passed, submitted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    assignment_id,
                    cid,
                    student.user_id,
                    student.email,
                    s_name,
                    practice_session_id,
                    norm_mode,
                    norm_hand,
                    norm_speed,
                    norm_score,
                    round(max(0.0, min(100.0, float(pitch_accuracy))), 1),
                    round(max(0.0, min(100.0, float(timing_accuracy))), 1),
                    round(max(0.0, float(avg_timing_ms)), 1),
                    max(0, int(hits)),
                    max(0, int(misses)),
                    max(0, int(max_streak)),
                    round(max(0.0, float(duration_sec)), 2),
                    spots_json,
                    passed,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM academy_submissions WHERE id = ?", (sid,)).fetchone()
            out = self._serialize_submission(dict(row))
            out["target_score"] = assignment["target_score"]
            out["target_tempo_pct"] = assignment["target_tempo_pct"]
            out["assignment_title"] = assignment["title"]
            return out

    def get_submission(self, submission_id: int) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM academy_submissions WHERE id = ?", (submission_id,)).fetchone()
            return self._serialize_submission(dict(row)) if row else None

    def set_teacher_feedback(self, submission_id: int, feedback: str) -> dict[str, Any] | None:
        clean = (feedback or "").strip()[:1000]
        now = _utc_now()
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT id FROM academy_submissions WHERE id = ?", (submission_id,)).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE academy_submissions SET teacher_feedback = ?, teacher_feedback_at = ? WHERE id = ?",
                (clean, now if clean else None, submission_id),
            )
            updated = conn.execute("SELECT * FROM academy_submissions WHERE id = ?", (submission_id,)).fetchone()
            return self._serialize_submission(dict(updated))

    # ------------------------------------------------------------ Teacher Gradebook & Progress Report
    def build_gradebook(self, classroom_id: int) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            cls_row = conn.execute("SELECT * FROM academy_classrooms WHERE id = ?", (classroom_id,)).fetchone()
            if cls_row is None:
                return None
            cls = self._serialize_classroom(dict(cls_row))

            students = [
                {
                    "student_id": int(r["student_id"]),
                    "student_email": str(r["student_email"]),
                    "student_name": str(r["student_name"]),
                    "joined_at": str(r["joined_at"]),
                }
                for r in conn.execute(
                    """
                    SELECT * FROM academy_enrollments
                    WHERE classroom_id = ? AND status = 'active'
                    ORDER BY student_name ASC, joined_at ASC
                    """,
                    (classroom_id,),
                ).fetchall()
            ]
            assignments = [
                self._serialize_assignment(dict(r))
                for r in conn.execute(
                    "SELECT * FROM academy_assignments WHERE classroom_id = ? ORDER BY created_at ASC",
                    (classroom_id,),
                ).fetchall()
            ]
            sub_rows = [
                self._serialize_submission(dict(r))
                for r in conn.execute(
                    "SELECT * FROM academy_submissions WHERE classroom_id = ? ORDER BY submitted_at DESC",
                    (classroom_id,),
                ).fetchall()
            ]

        # Group submissions by (student_id, assignment_id)
        by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for sub in sub_rows:
            key = (sub["student_id"], sub["assignment_id"])
            by_pair.setdefault(key, []).append(sub)

        rows_out: list[dict[str, Any]] = []
        total_cells = len(students) * len(assignments)
        passed_cells = 0
        all_best_scores: list[int] = []
        total_duration_sec = 0.0

        for stu in students:
            sid = stu["student_id"]
            cells: list[dict[str, Any]] = []
            stu_scores: list[int] = []
            stu_passed = 0
            stu_attempts = 0
            stu_duration = 0.0
            stu_last_at: str | None = None

            for asn in assignments:
                aid = asn["id"]
                attempts_list = by_pair.get((sid, aid), [])
                if attempts_list:
                    best = max(attempts_list, key=lambda x: (x["passed"], x["score_total"], x["pitch_accuracy"]))
                    latest = attempts_list[0]
                    is_passed = any(x["passed"] for x in attempts_list)
                    feedback_sub = next((x for x in attempts_list if x["teacher_feedback"]), latest)
                    if is_passed:
                        stu_passed += 1
                        passed_cells += 1
                    stu_scores.append(best["score_total"])
                    all_best_scores.append(best["score_total"])
                    stu_attempts += len(attempts_list)
                    pair_dur = sum(float(x["duration_sec"]) for x in attempts_list)
                    stu_duration += pair_dur
                    total_duration_sec += pair_dur
                    if stu_last_at is None or latest["submitted_at"] > stu_last_at:
                        stu_last_at = latest["submitted_at"]
                    cells.append(
                        {
                            "assignment_id": aid,
                            "status": "passed" if is_passed else "in_progress",
                            "attempts": len(attempts_list),
                            "best_score": best["score_total"],
                            "latest_score": latest["score_total"],
                            "best_pitch_accuracy": best["pitch_accuracy"],
                            "best_timing_accuracy": best["timing_accuracy"],
                            "avg_timing_ms": best["avg_timing_ms"],
                            "best_speed": best["speed"],
                            "max_streak": best["max_streak"],
                            "weak_spots": best["weak_spots"],
                            "latest_submission_id": latest["id"],
                            "best_submission_id": best["id"],
                            "teacher_feedback": feedback_sub["teacher_feedback"],
                            "teacher_feedback_at": feedback_sub["teacher_feedback_at"],
                            "last_submitted_at": latest["submitted_at"],
                        }
                    )
                else:
                    cells.append(
                        {
                            "assignment_id": aid,
                            "status": "not_started",
                            "attempts": 0,
                            "best_score": None,
                            "latest_score": None,
                            "best_pitch_accuracy": None,
                            "best_timing_accuracy": None,
                            "avg_timing_ms": None,
                            "best_speed": None,
                            "max_streak": None,
                            "weak_spots": [],
                            "latest_submission_id": None,
                            "best_submission_id": None,
                            "teacher_feedback": "",
                            "teacher_feedback_at": None,
                            "last_submitted_at": None,
                        }
                    )

            rows_out.append(
                {
                    **stu,
                    "passed_count": stu_passed,
                    "total_assignments": len(assignments),
                    "completion_rate": round((stu_passed / len(assignments)) * 100, 1) if assignments else 0.0,
                    "avg_best_score": round(sum(stu_scores) / len(stu_scores), 1) if stu_scores else None,
                    "total_attempts": stu_attempts,
                    "practice_minutes": round(stu_duration / 60.0, 1),
                    "last_practiced_at": stu_last_at,
                    "cells": cells,
                }
            )

        summary = {
            "total_students": len(students),
            "total_assignments": len(assignments),
            "total_submissions": len(sub_rows),
            "passed_cells": passed_cells,
            "total_cells": total_cells,
            "completion_rate": round((passed_cells / total_cells) * 100, 1) if total_cells > 0 else 0.0,
            "avg_score": round(sum(all_best_scores) / len(all_best_scores), 1) if all_best_scores else None,
            "total_practice_minutes": round(total_duration_sec / 60.0, 1),
        }

        return {
            "classroom": cls,
            "summary": summary,
            "assignments": assignments,
            "students": rows_out,
        }

    def export_gradebook_csv(self, classroom_id: int) -> str | None:
        gb = self.build_gradebook(classroom_id)
        if gb is None:
            return None
        buf = io.StringIO()
        writer = csv.writer(buf)
        header = [
            "Học viên",
            "Email",
            "Hoàn thành",
            "Điểm TB cao nhất",
            "Số lượt luyện",
            "Thời lượng (phút)",
        ] + [f"{a['title']} (Mục tiêu {a['target_score']}đ / {a['target_tempo_pct']}%)" for a in gb["assignments"]]
        writer.writerow(header)

        for row in gb["students"]:
            line = [
                row["student_name"],
                row["student_email"],
                f"{row['passed_count']}/{row['total_assignments']} ({row['completion_rate']}%)",
                "" if row["avg_best_score"] is None else row["avg_best_score"],
                row["total_attempts"],
                row["practice_minutes"],
            ]
            for cell in row["cells"]:
                if cell["status"] == "not_started":
                    line.append("Chưa tập")
                else:
                    tag = "Đạt" if cell["status"] == "passed" else "Đang luyện"
                    spd = int(round(float(cell["best_speed"] or 1.0) * 100))
                    line.append(f"{cell['best_score']}đ ({tag} · {spd}% · {cell['attempts']} lượt)")
            writer.writerow(line)

        # Prefix UTF-8 BOM so Microsoft Excel renders Vietnamese diacritics cleanly
        return "\ufeff" + buf.getvalue()


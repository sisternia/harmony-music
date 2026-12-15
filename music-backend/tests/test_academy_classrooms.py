"""Tests for B2B Piano Academy / Classroom management, fingered homework, and AI Coach gradebook (P3-02)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from symusic import Note, Score, Tempo, TimeSignature, Track

from cover_studio.app import create_app
from cover_studio.project import Project


def _make_jwt(user_id: int, email: str, role: str, secret: str) -> str:
    def _b64(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj, separators=(",", ":")).encode()).rstrip(b"=").decode()

    head = _b64({"alg": "HS256", "typ": "JWT"})
    body = _b64(
        {
            "token_type": "access",
            "user_id": user_id,
            "email": email,
            "role": role,
            "exp": int(time.time()) + 3600,
        }
    )
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    return f"{head}.{body}.{sig}"


def _write_two_hand_midi(path: Path) -> None:
    score = Score(ttype="second")
    score.tempos.append(Tempo(0.0, 120.0, ttype="second"))
    score.time_signatures.append(TimeSignature(0.0, 4, 4, ttype="second"))
    track = Track(name="Piano", program=0, ttype="second")
    # Right hand melody + left hand bass accompaniment
    rh = [60, 62, 64, 65, 67, 69, 71, 72]
    lh = [48, 48, 52, 52, 55, 55, 48, 48]
    for i, (r_pitch, l_pitch) in enumerate(zip(rh, lh)):
        track.notes.append(Note(i * 0.5, 0.45, r_pitch, 88, "second"))
        track.notes.append(Note(i * 0.5, 0.45, l_pitch, 72, "second"))
    score.tracks.append(track)
    score.dump_midi(str(path))


class AcademyClassroomsTests(unittest.TestCase):
    def _build_client(self, root: Path, secret: str = "academy-classrooms-test-secret-key-32chars"):
        fake_engine = MagicMock()
        fake_engine.status.return_value = {
            "loaded": None,
            "device": "cpu",
            "tsumugi": False,
            "models": [],
            "score_models": [],
        }
        env = patch.dict(
            os.environ,
            {
                "ENVIRONMENT": "test",
                "DEBUG": "True",
                "USE_MODAL_GPU": "false",
                "SECRET_KEY": secret,
                "COVER_STUDIO_REQUIRE_AUTH": "true",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        app = create_app(root, fake_engine)
        return TestClient(app), secret

    def test_entitlement_gate_academy_plan_required_to_create_but_students_join_free(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client, secret = self._build_client(root)

            tok_admin = _make_jwt(1, "admin@harmony.vn", "ADMIN", secret)
            tok_teacher = _make_jwt(101, "teacher@academy.vn", "User", secret)
            tok_student = _make_jwt(202, "student@gmail.com", "User", secret)
            tok_outsider = _make_jwt(303, "outsider@gmail.com", "User", secret)

            # Free user cannot create a classroom
            r_free = client.post(
                "/api/academy/classrooms",
                headers={"Authorization": f"Bearer {tok_teacher}"},
                json={"name": "Piano Cơ bản K1"},
            )
            self.assertEqual(r_free.status_code, 403)

            # Upgrade to Pro — still not eligible for Academy classrooms
            r_pro_up = client.post(
                "/api/admin/wallets/101/credits",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"add_credits": 0, "plan": "pro", "email": "teacher@academy.vn"},
            )
            self.assertEqual(r_pro_up.status_code, 200)
            r_pro = client.post(
                "/api/academy/classrooms",
                headers={"Authorization": f"Bearer {tok_teacher}"},
                json={"name": "Piano Cơ bản K1"},
            )
            self.assertEqual(r_pro.status_code, 403)

            # Upgrade to Academy — now teacher can create classrooms
            r_ac_up = client.post(
                "/api/admin/wallets/101/credits",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"add_credits": 0, "plan": "academy", "email": "teacher@academy.vn"},
            )
            self.assertEqual(r_ac_up.status_code, 200)

            r_ov = client.get("/api/academy/overview", headers={"Authorization": f"Bearer {tok_teacher}"})
            self.assertEqual(r_ov.status_code, 200)
            self.assertTrue(r_ov.json()["can_create_classroom"])

            r_create = client.post(
                "/api/academy/classrooms",
                headers={"Authorization": f"Bearer {tok_teacher}"},
                json={
                    "name": "Lớp Piano Cổ điển K12",
                    "level_tag": "beginner",
                    "description": "Học tối Thứ 3 và Thứ 5",
                    "teacher_name": "Cô Minh Thư",
                },
            )
            self.assertEqual(r_create.status_code, 201)
            cls = r_create.json()["classroom"]
            self.assertTrue(cls["invite_code"].startswith("HA-"))
            cid = cls["id"]

            # Free student joins using lowercase + spaces invite code
            r_join = client.post(
                "/api/academy/classrooms/join",
                headers={"Authorization": f"Bearer {tok_student}"},
                json={"invite_code": f"  {cls['invite_code'].lower()}  ", "display_name": "Nguyễn Bảo An"},
            )
            self.assertEqual(r_join.status_code, 200)
            self.assertFalse(r_join.json()["already_member"])
            self.assertEqual(r_join.json()["role"], "student")

            # Student sees the classroom under enrolled overview (even with can_create_classroom=False)
            r_stu_ov = client.get("/api/academy/overview", headers={"Authorization": f"Bearer {tok_student}"})
            self.assertEqual(r_stu_ov.status_code, 200)
            self.assertFalse(r_stu_ov.json()["can_create_classroom"])
            self.assertEqual(len(r_stu_ov.json()["enrolled"]), 1)
            self.assertEqual(r_stu_ov.json()["enrolled"][0]["id"], cid)

            # Outsider is blocked from viewing the classroom
            r_out = client.get(
                f"/api/academy/classrooms/{cid}",
                headers={"Authorization": f"Bearer {tok_outsider}"},
            )
            self.assertEqual(r_out.status_code, 403)

    def test_assignment_fingered_play_auto_coach_submit_gradebook_feedback_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project.create(root, "Canon in D", owner_id=101, owner_email="teacher@academy.vn")
            take = proj.new_takes(
                1,
                {
                    "params": {"channel": 0},
                    "model": {"id": "test", "label": "Test"},
                    "seed": 42,
                    "count": 1,
                    "continue_from": None,
                },
            )[0]
            _write_two_hand_midi(proj.take_midi(take["id"]))
            proj.update_take(
                take["id"],
                state="done",
                name="Bản Nhập môn C Major",
                duration=4.0,
                notes=16,
                difficulty_level="beginner",
                difficulty_score=32.5,
                ergonomic_score=91.0,
                hand_size="small",
            )

            client, secret = self._build_client(root)
            tok_admin = _make_jwt(1, "admin@harmony.vn", "ADMIN", secret)
            tok_teacher = _make_jwt(101, "teacher@academy.vn", "User", secret)
            tok_student = _make_jwt(202, "student@gmail.com", "User", secret)
            tok_outsider = _make_jwt(303, "outsider@gmail.com", "User", secret)

            # Grant Academy plan to teacher
            client.post(
                "/api/admin/wallets/101/credits",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"add_credits": 0, "plan": "academy", "email": "teacher@academy.vn"},
            )

            # Create classroom & enroll student
            cls = client.post(
                "/api/academy/classrooms",
                headers={"Authorization": f"Bearer {tok_teacher}"},
                json={"name": "Lớp Thiếu nhi A1", "level_tag": "beginner"},
            ).json()["classroom"]
            cid = cls["id"]

            client.post(
                "/api/academy/classrooms/join",
                headers={"Authorization": f"Bearer {tok_student}"},
                json={"invite_code": cls["invite_code"], "display_name": "Trần Gia Huy"},
            )

            # Assign take with small hand fingering & target criteria
            r_asn = client.post(
                f"/api/academy/classrooms/{cid}/assignments",
                headers={"Authorization": f"Bearer {tok_teacher}"},
                json={
                    "project_id": proj.id,
                    "take_id": take["id"],
                    "title": "Tuần 1 · Canon in D (Nhập môn)",
                    "instructions": "Tập đều 2 tay ở tốc độ 90% trở lên.",
                    "hand_size": "small",
                    "include_fingering": True,
                    "target_score": 80,
                    "target_tempo_pct": 90,
                    "practice_hand": "both",
                    "due_at": "2026-12-31",
                },
            )
            self.assertEqual(r_asn.status_code, 201)
            aid = r_asn.json()["assignment"]["id"]

            # Outsider cannot play the assignment
            r_play_forbid = client.get(
                f"/api/academy/assignments/{aid}/play",
                headers={"Authorization": f"Bearer {tok_outsider}"},
            )
            self.assertEqual(r_play_forbid.status_code, 403)

            # Enrolled student plays assignment and receives instant fingered MusicXML (even with no pre-saved score.musicxml)
            r_play = client.get(
                f"/api/academy/assignments/{aid}/play",
                headers={"Authorization": f"Bearer {tok_student}"},
            )
            self.assertEqual(r_play.status_code, 200)
            play_body = r_play.json()
            self.assertEqual(play_body["assignment"]["classroom_name"], "Lớp Thiếu nhi A1")
            self.assertGreaterEqual(len(play_body["cover"]["notes"]), 8)
            self.assertIsNotNone(play_body["musicxml"])
            self.assertIn("<score-partwise", play_body["musicxml"])
            self.assertIn("<fingering", play_body["musicxml"])
            self.assertIn("</fingering>", play_body["musicxml"])

            # Attempt 1: below target score & tempo -> auto-recorded as not passed
            r_sub1 = client.post(
                "/api/practice/sessions",
                headers={"Authorization": f"Bearer {tok_student}"},
                json={
                    "project_id": proj.id,
                    "take_id": take["id"],
                    "assignment_id": aid,
                    "song_title": "Tuần 1 · Canon in D (Nhập môn)",
                    "mode": "wait",
                    "practice_hand": "both",
                    "speed": 0.75,
                    "score_total": 72,
                    "pitch_accuracy": 81.5,
                    "timing_accuracy": 70.0,
                    "avg_timing_ms": 88.0,
                    "hits": 12,
                    "misses": 4,
                    "extra_notes": 1,
                    "max_streak": 6,
                    "duration_sec": 30.0,
                    "weak_spots": [{"start": 2.0, "end": 4.0, "misses": 3, "label": "0:02 – 0:04"}],
                },
            )
            self.assertEqual(r_sub1.status_code, 200)
            sub1 = r_sub1.json()["academy_submission"]
            self.assertIsNotNone(sub1)
            self.assertFalse(sub1["passed"])

            # Attempt 2: meets target score >= 80 and speed >= 90% -> passed!
            r_sub2 = client.post(
                "/api/practice/sessions",
                headers={"Authorization": f"Bearer {tok_student}"},
                json={
                    "project_id": proj.id,
                    "take_id": take["id"],
                    "assignment_id": aid,
                    "song_title": "Tuần 1 · Canon in D (Nhập môn)",
                    "mode": "flow",
                    "practice_hand": "both",
                    "speed": 1.0,
                    "score_total": 91,
                    "pitch_accuracy": 95.0,
                    "timing_accuracy": 89.5,
                    "avg_timing_ms": 41.2,
                    "hits": 15,
                    "misses": 1,
                    "extra_notes": 0,
                    "max_streak": 14,
                    "duration_sec": 28.5,
                    "weak_spots": [{"start": 3.0, "end": 4.0, "misses": 1, "label": "0:03 – 0:04"}],
                },
            )
            self.assertEqual(r_sub2.status_code, 200)
            sub2 = r_sub2.json()["academy_submission"]
            self.assertIsNotNone(sub2)
            self.assertTrue(sub2["passed"])
            sid = sub2["id"]

            # Student cannot view teacher's class gradebook
            r_gb_stu = client.get(
                f"/api/academy/classrooms/{cid}/gradebook",
                headers={"Authorization": f"Bearer {tok_student}"},
            )
            self.assertEqual(r_gb_stu.status_code, 403)

            # Teacher views gradebook
            r_gb = client.get(
                f"/api/academy/classrooms/{cid}/gradebook",
                headers={"Authorization": f"Bearer {tok_teacher}"},
            )
            self.assertEqual(r_gb.status_code, 200)
            gb = r_gb.json()
            self.assertEqual(gb["summary"]["total_students"], 1)
            self.assertEqual(gb["summary"]["total_assignments"], 1)
            self.assertEqual(gb["summary"]["passed_cells"], 1)
            self.assertEqual(gb["summary"]["completion_rate"], 100.0)
            self.assertEqual(gb["summary"]["avg_score"], 91.0)
            cell = gb["students"][0]["cells"][0]
            self.assertEqual(cell["status"], "passed")
            self.assertEqual(cell["best_score"], 91)
            self.assertEqual(cell["attempts"], 2)

            # Teacher sends written feedback on submission
            r_fb = client.post(
                f"/api/academy/submissions/{sid}/feedback",
                headers={"Authorization": f"Bearer {tok_teacher}"},
                json={"feedback": "Nhịp rất chắc, tuần sau nâng sang bản Trung cấp nhé!"},
            )
            self.assertEqual(r_fb.status_code, 200)
            self.assertIn("Nhịp rất chắc", r_fb.json()["submission"]["teacher_feedback"])

            # Student sees their progress & teacher feedback in classroom detail
            r_stu_detail = client.get(
                f"/api/academy/classrooms/{cid}",
                headers={"Authorization": f"Bearer {tok_student}"},
            )
            self.assertEqual(r_stu_detail.status_code, 200)
            prog = r_stu_detail.json()["assignments"][0]["my_progress"]
            self.assertTrue(prog["passed"])
            self.assertEqual(prog["best_score"], 91)
            self.assertEqual(prog["attempts"], 2)
            self.assertIn("Nhịp rất chắc", prog["teacher_feedback"])

            # Teacher downloads UTF-8 BOM CSV gradebook report
            r_csv = client.get(
                f"/api/academy/classrooms/{cid}/gradebook.csv",
                headers={"Authorization": f"Bearer {tok_teacher}"},
            )
            self.assertEqual(r_csv.status_code, 200)
            self.assertIn("text/csv", r_csv.headers.get("content-type", ""))
            csv_text = r_csv.content.decode("utf-8")
            self.assertTrue(csv_text.startswith("\ufeff"))
            self.assertIn("Trần Gia Huy", csv_text)
            self.assertIn("91đ (Đạt", csv_text)

    def test_invite_regeneration_student_leave_and_classroom_deletion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client, secret = self._build_client(root)
            tok_admin = _make_jwt(1, "admin@harmony.vn", "ADMIN", secret)
            tok_student = _make_jwt(202, "learner@gmail.com", "User", secret)

            # Admin can also create classrooms directly
            cls = client.post(
                "/api/academy/classrooms",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"name": "Lớp Thực hành Piano"},
            ).json()["classroom"]
            cid = cls["id"]
            old_code = cls["invite_code"]

            # Regenerate invite code
            r_patch = client.patch(
                f"/api/academy/classrooms/{cid}",
                headers={"Authorization": f"Bearer {tok_admin}"},
                json={"regenerate_invite": True, "name": "Lớp Thực hành Piano Nâng cao"},
            )
            self.assertEqual(r_patch.status_code, 200)
            new_code = r_patch.json()["classroom"]["invite_code"]
            self.assertNotEqual(old_code, new_code)

            # Old code rejected
            r_old = client.post(
                "/api/academy/classrooms/join",
                headers={"Authorization": f"Bearer {tok_student}"},
                json={"invite_code": old_code},
            )
            self.assertEqual(r_old.status_code, 404)

            # New code accepted
            r_new = client.post(
                "/api/academy/classrooms/join",
                headers={"Authorization": f"Bearer {tok_student}"},
                json={"invite_code": new_code},
            )
            self.assertEqual(r_new.status_code, 200)

            # Student leaves classroom voluntarily
            r_leave = client.delete(
                f"/api/academy/classrooms/{cid}/students/202",
                headers={"Authorization": f"Bearer {tok_student}"},
            )
            self.assertEqual(r_leave.status_code, 204)

            # Student can no longer read classroom after leaving
            r_after_leave = client.get(
                f"/api/academy/classrooms/{cid}",
                headers={"Authorization": f"Bearer {tok_student}"},
            )
            self.assertEqual(r_after_leave.status_code, 403)

            # Teacher deletes classroom
            r_del = client.delete(
                f"/api/academy/classrooms/{cid}",
                headers={"Authorization": f"Bearer {tok_admin}"},
            )
            self.assertEqual(r_del.status_code, 204)

            r_gone = client.get(
                f"/api/academy/classrooms/{cid}",
                headers={"Authorization": f"Bearer {tok_admin}"},
            )
            self.assertEqual(r_gone.status_code, 404)


if __name__ == "__main__":
    unittest.main()


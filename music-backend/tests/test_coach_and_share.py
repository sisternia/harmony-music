"""Tests for AI Piano Coach Practice Session history and Public Share Links."""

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


def _write_sample_midi(path: Path) -> None:
    score = Score(ttype="second")
    score.tempos.append(Tempo(0.0, 120.0, ttype="second"))
    score.time_signatures.append(TimeSignature(0.0, 4, 4, ttype="second"))
    track = Track(name="Piano", program=0, ttype="second")
    for i, pitch in enumerate((60, 64, 67, 72)):
        track.notes.append(Note(i * 0.5, 0.45, pitch, 85, "second"))
    score.tracks.append(track)
    score.dump_midi(str(path))


class CoachHistoryAndShareTests(unittest.TestCase):
    def test_practice_sessions_persist_and_isolate_by_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_engine = MagicMock()
            fake_engine.status.return_value = {"loaded": None, "device": "cpu", "tsumugi": False, "models": [], "score_models": []}
            with patch.dict(os.environ, {"SECRET_KEY": "coach-test-secret", "COVER_STUDIO_REQUIRE_AUTH": "true"}):
                app = create_app(root, fake_engine)
                client = TestClient(app)

                tok_a = _make_jwt(101, "alice@demo.vn", "User", "coach-test-secret")
                tok_b = _make_jwt(202, "bob@demo.vn", "User", "coach-test-secret")

                r1 = client.post(
                    "/api/practice/sessions",
                    headers={"Authorization": f"Bearer {tok_a}"},
                    json={
                        "project_id": "proj-1",
                        "take_id": "t0001",
                        "song_title": "Memosepia Beginner",
                        "mode": "wait",
                        "practice_hand": "R",
                        "speed": 0.75,
                        "score_total": 88,
                        "pitch_accuracy": 92.5,
                        "timing_accuracy": 84.0,
                        "avg_timing_ms": 62.3,
                        "hits": 44,
                        "misses": 3,
                        "extra_notes": 1,
                        "max_streak": 18,
                        "duration_sec": 45.2,
                        "weak_spots": [{"start": 12.0, "end": 16.0, "misses": 2, "label": "0:12 – 0:16"}],
                    },
                )
                self.assertEqual(r1.status_code, 200)
                body = r1.json()
                self.assertEqual(body["session"]["score_total"], 88)
                self.assertEqual(body["summary"]["total_sessions"], 1)
                self.assertEqual(body["summary"]["best_score"], 88)
                self.assertEqual(len(body["session"]["weak_spots"]), 1)

                # User B must not see User A's practice sessions
                rb = client.get("/api/practice/sessions", headers={"Authorization": f"Bearer {tok_b}"})
                self.assertEqual(rb.status_code, 200)
                self.assertEqual(rb.json()["summary"]["total_sessions"], 0)
                self.assertEqual(rb.json()["sessions"], [])

                # User A sees their session
                ra = client.get("/api/practice/sessions?project_id=proj-1", headers={"Authorization": f"Bearer {tok_a}"})
                self.assertEqual(ra.status_code, 200)
                self.assertEqual(ra.json()["summary"]["total_sessions"], 1)

    def test_public_share_create_read_unauthenticated_and_revoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project.create(root, "Demo Song", owner_id=101, owner_email="alice@demo.vn")
            take = proj.new_takes(
                1,
                {
                    "params": {"channel": 0},
                    "model": {"id": "test", "label": "Test"},
                    "seed": 7,
                    "count": 1,
                    "continue_from": None,
                },
            )[0]
            _write_sample_midi(proj.take_midi(take["id"]))
            proj.update_take(
                take["id"],
                state="done",
                name="Bản Nhập môn",
                duration=2.0,
                notes=4,
                difficulty_level="beginner",
                difficulty_score=3.2,
                ergonomic_score=86,
            )

            fake_engine = MagicMock()
            fake_engine.status.return_value = {"loaded": None, "device": "cpu", "tsumugi": False, "models": [], "score_models": []}
            with patch.dict(os.environ, {"SECRET_KEY": "share-test-secret", "COVER_STUDIO_REQUIRE_AUTH": "true"}):
                app = create_app(root, fake_engine)
                client = TestClient(app)

                tok_owner = _make_jwt(101, "alice@demo.vn", "User", "share-test-secret")
                tok_other = _make_jwt(202, "bob@demo.vn", "User", "share-test-secret")

                # Non-owner cannot share someone else's take
                r_forbid = client.post(
                    f"/api/projects/{proj.id}/takes/{take['id']}/share",
                    headers={"Authorization": f"Bearer {tok_other}"},
                )
                self.assertEqual(r_forbid.status_code, 403)

                # Owner creates share link (idempotent on repeat calls)
                r_create = client.post(
                    f"/api/projects/{proj.id}/takes/{take['id']}/share",
                    headers={"Authorization": f"Bearer {tok_owner}"},
                )
                self.assertEqual(r_create.status_code, 200)
                token = r_create.json()["token"]
                self.assertTrue(len(token) >= 8)

                r_create2 = client.post(
                    f"/api/projects/{proj.id}/takes/{take['id']}/share",
                    headers={"Authorization": f"Bearer {tok_owner}"},
                )
                self.assertEqual(r_create2.json()["token"], token)

                # Public reader (NO Authorization header!) can load cover notes & increments views
                r_pub = client.get(f"/api/public/shares/{token}")
                self.assertEqual(r_pub.status_code, 200)
                pub = r_pub.json()
                self.assertEqual(pub["share"]["title"], "Demo Song")
                self.assertEqual(pub["share"]["author"], "alice")
                self.assertEqual(pub["share"]["views"], 1)
                self.assertEqual(len(pub["cover"]["notes"]), 4)

                # Non-owner cannot revoke
                r_del_forbid = client.delete(
                    f"/api/shares/{token}",
                    headers={"Authorization": f"Bearer {tok_other}"},
                )
                self.assertEqual(r_del_forbid.status_code, 403)

                # Owner revokes -> public link returns 404
                r_del = client.delete(
                    f"/api/shares/{token}",
                    headers={"Authorization": f"Bearer {tok_owner}"},
                )
                self.assertEqual(r_del.status_code, 204)
                r_gone = client.get(f"/api/public/shares/{token}")
                self.assertEqual(r_gone.status_code, 404)


if __name__ == "__main__":
    unittest.main()

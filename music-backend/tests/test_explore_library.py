"""Tests for Explore Library, Public Domain Starter Classics (P1-03), Clone-to-Studio, Likes & AI Coach Leaderboard."""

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
    score.tempos.append(Tempo(0.0, 112.0, ttype="second"))
    score.time_signatures.append(TimeSignature(0.0, 4, 4, ttype="second"))
    track = Track(name="Piano", program=0, ttype="second")
    for i, (rh, lh) in enumerate(zip((60, 62, 64, 67, 69, 67, 64, 60), (48, 48, 52, 55, 53, 55, 52, 48))):
        track.notes.append(Note(i * 0.5, 0.45, rh, 86, "second"))
        track.notes.append(Note(i * 0.5, 0.45, lh, 70, "second"))
    score.tracks.append(track)
    score.dump_midi(str(path))


class ExploreLibraryTests(unittest.TestCase):
    def _build_client(self, root: Path, secret: str = "explore-library-test-secret-key-32chars"):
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

    def test_public_domain_classics_seeded_playable_unauthenticated_and_fingered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client, _ = self._build_client(root)

            # Public Explore listing works without auth
            r_list = client.get("/api/explore")
            self.assertEqual(r_list.status_code, 200)
            body = r_list.json()
            self.assertEqual(body["stats"]["classic_count"], 5)
            ids = {item["id"] for item in body["items"]}
            self.assertIn("pd-canon-in-d", ids)
            self.assertIn("pd-fur-elise", ids)
            self.assertIn("pd-gymnopedie-1", ids)
            self.assertIn("pd-moonlight-sonata", ids)
            self.assertIn("pd-ode-to-joy-concert", ids)

            # Search & difficulty filters
            r_beeth = client.get("/api/explore?q=beethoven&level=beginner")
            self.assertEqual(r_beeth.status_code, 200)
            self.assertEqual([it["id"] for it in r_beeth.json()["items"]], ["pd-fur-elise"])

            # Play Public Domain classic unauthenticated -> real MIDI + Viterbi fingered MusicXML
            r_play = client.get("/api/explore/pd-canon-in-d/play?hand_size=small")
            self.assertEqual(r_play.status_code, 200)
            play = r_play.json()
            self.assertEqual(play["item"]["plays_count"], 1)
            self.assertGreater(len(play["cover"]["notes"]), 50)
            self.assertGreater(len(play["source"]["chords"]), 5)
            self.assertIsNotNone(play["musicxml"])
            self.assertIn("<score-partwise", play["musicxml"])
            self.assertIn("<fingering", play["musicxml"])
            self.assertIn("</fingering>", play["musicxml"])

    def test_clone_public_domain_to_studio_is_free_and_ready_for_adaptive_difficulty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            client, secret = self._build_client(root)
            tok_user = _make_jwt(101, "pianist@demo.vn", "User", secret)

            # Wallet before clone
            w_before = client.get("/api/usage/me", headers={"Authorization": f"Bearer {tok_user}"}).json()["wallet"]

            # Clone Für Elise into Studio (0 credits)
            r_clone = client.post(
                "/api/explore/pd-fur-elise/clone",
                headers={"Authorization": f"Bearer {tok_user}"},
            )
            self.assertEqual(r_clone.status_code, 201)
            cloned = r_clone.json()
            pid = cloned["project_id"]
            tid = cloned["take_id"]

            # Zero credits charged
            w_after = client.get("/api/usage/me", headers={"Authorization": f"Bearer {tok_user}"}).json()["wallet"]
            self.assertEqual(w_after["credits_balance"], w_before["credits_balance"])

            # Cloned project has source MIDI, done take, and fingered score ready immediately
            r_proj = client.get(f"/api/projects/{pid}", headers={"Authorization": f"Bearer {tok_user}"})
            self.assertEqual(r_proj.status_code, 200)
            proj_data = r_proj.json()
            self.assertIsNotNone(proj_data["source"])
            self.assertEqual(len(proj_data["takes"]), 1)
            self.assertEqual(proj_data["takes"][0]["state"], "done")

            # Adaptive difficulty preview works immediately on the cloned classic
            r_prev = client.post(
                f"/api/projects/{pid}/adaptive-difficulty/preview",
                headers={"Authorization": f"Bearer {tok_user}"},
                json={"target": "take", "take_id": tid, "level": "beginner", "hand_size": "medium"},
            )
            self.assertEqual(r_prev.status_code, 200)
            self.assertIn("after", r_prev.json())

            # Clones counter incremented
            r_det = client.get("/api/explore/pd-fur-elise")
            self.assertEqual(r_det.json()["item"]["clones_count"], 1)

    def test_community_publish_like_coach_leaderboard_and_unpublish_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = Project.create(root, "Sakura Melody", owner_id=101, owner_email="alice@demo.vn")
            take = proj.new_takes(
                1,
                {
                    "params": {"channel": 0},
                    "model": {"id": "test", "label": "Test"},
                    "seed": 11,
                    "count": 1,
                    "continue_from": None,
                },
            )[0]
            _write_sample_midi(proj.take_midi(take["id"]))
            proj.update_take(
                take["id"],
                state="done",
                name="Bản Trung cấp",
                duration=4.0,
                notes=16,
                difficulty_level="intermediate",
            )

            client, secret = self._build_client(root)
            tok_alice = _make_jwt(101, "alice@demo.vn", "User", secret)
            tok_bob = _make_jwt(202, "bob@demo.vn", "User", secret)

            # Bob cannot publish Alice's project
            r_forbid = client.post(
                "/api/explore/publish",
                headers={"Authorization": f"Bearer {tok_bob}"},
                json={"project_id": proj.id, "take_id": take["id"], "genre": "anime"},
            )
            self.assertEqual(r_forbid.status_code, 403)

            # Alice publishes her finished Take
            r_pub = client.post(
                "/api/explore/publish",
                headers={"Authorization": f"Bearer {tok_alice}"},
                json={
                    "project_id": proj.id,
                    "take_id": take["id"],
                    "title": "Sakura Melody Piano",
                    "composer": "Alice Studio",
                    "description": "Phối nhẹ nhàng cho tay vừa",
                    "genre": "anime",
                    "allow_clone": True,
                },
            )
            self.assertEqual(r_pub.status_code, 201)
            item_id = r_pub.json()["item"]["id"]
            self.assertEqual(r_pub.json()["item"]["genre"], "anime")

            # Re-publishing the same (project_id, take_id) updates cleanly instead of duplicating
            r_pub2 = client.post(
                "/api/explore/publish",
                headers={"Authorization": f"Bearer {tok_alice}"},
                json={
                    "project_id": proj.id,
                    "take_id": take["id"],
                    "title": "Sakura Melody Piano (v2)",
                    "genre": "anime",
                    "allow_clone": True,
                },
            )
            self.assertEqual(r_pub2.status_code, 201)
            self.assertEqual(r_pub2.json()["item"]["id"], item_id)

            # Bob likes and unlikes
            r_like = client.post(f"/api/explore/{item_id}/like", headers={"Authorization": f"Bearer {tok_bob}"})
            self.assertEqual(r_like.status_code, 200)
            self.assertTrue(r_like.json()["liked"])
            self.assertEqual(r_like.json()["likes_count"], 1)

            # AI Piano Coach leaderboard submissions: Alice 84, Bob 95, Alice improves to 97
            r_s1 = client.post(
                "/api/practice/sessions",
                headers={"Authorization": f"Bearer {tok_alice}"},
                json={
                    "explore_id": item_id,
                    "song_title": "Sakura Melody Piano (v2)",
                    "mode": "wait",
                    "practice_hand": "both",
                    "speed": 1.0,
                    "score_total": 84,
                    "pitch_accuracy": 88.0,
                    "timing_accuracy": 80.0,
                    "avg_timing_ms": 55.0,
                    "hits": 14,
                    "misses": 2,
                    "max_streak": 10,
                    "duration_sec": 20.0,
                },
            )
            self.assertEqual(r_s1.status_code, 200)
            self.assertEqual(r_s1.json()["leaderboard_entry"]["rank"], 1)
            self.assertTrue(r_s1.json()["leaderboard_entry"]["is_new_best"])

            r_s2 = client.post(
                "/api/practice/sessions",
                headers={"Authorization": f"Bearer {tok_bob}"},
                json={
                    "explore_id": item_id,
                    "song_title": "Sakura Melody Piano (v2)",
                    "mode": "flow",
                    "practice_hand": "both",
                    "speed": 1.0,
                    "score_total": 95,
                    "pitch_accuracy": 96.5,
                    "timing_accuracy": 93.0,
                    "avg_timing_ms": 32.0,
                    "hits": 16,
                    "misses": 0,
                    "max_streak": 16,
                    "duration_sec": 18.0,
                },
            )
            self.assertEqual(r_s2.status_code, 200)
            self.assertEqual(r_s2.json()["leaderboard_entry"]["rank"], 1)
            self.assertEqual(r_s2.json()["leaderboard_entry"]["total_players"], 2)

            # Alice beats Bob with 97
            r_s3 = client.post(
                "/api/practice/sessions",
                headers={"Authorization": f"Bearer {tok_alice}"},
                json={
                    "explore_id": item_id,
                    "song_title": "Sakura Melody Piano (v2)",
                    "mode": "flow",
                    "practice_hand": "both",
                    "speed": 1.0,
                    "score_total": 97,
                    "pitch_accuracy": 98.0,
                    "timing_accuracy": 96.0,
                    "avg_timing_ms": 24.0,
                    "hits": 16,
                    "misses": 0,
                    "max_streak": 16,
                    "duration_sec": 18.0,
                },
            )
            self.assertEqual(r_s3.status_code, 200)
            self.assertEqual(r_s3.json()["leaderboard_entry"]["rank"], 1)
            self.assertTrue(r_s3.json()["leaderboard_entry"]["is_new_best"])

            # Detail leaderboard reflects Alice #1 (97), Bob #2 (95)
            r_det = client.get(f"/api/explore/{item_id}", headers={"Authorization": f"Bearer {tok_bob}"})
            self.assertEqual(r_det.status_code, 200)
            det = r_det.json()
            self.assertEqual(len(det["leaderboard"]), 2)
            self.assertEqual(det["leaderboard"][0]["score_total"], 97)
            self.assertEqual(det["leaderboard"][1]["score_total"], 95)
            self.assertEqual(det["my_best"]["rank"], 2)

            # Ownership checks for unpublish & classic protection
            self.assertEqual(
                client.delete("/api/explore/pd-canon-in-d", headers={"Authorization": f"Bearer {tok_alice}"}).status_code,
                403,
            )
            self.assertEqual(
                client.delete(f"/api/explore/{item_id}", headers={"Authorization": f"Bearer {tok_bob}"}).status_code,
                403,
            )
            self.assertEqual(
                client.delete(f"/api/explore/{item_id}", headers={"Authorization": f"Bearer {tok_alice}"}).status_code,
                204,
            )
            self.assertEqual(client.get(f"/api/explore/{item_id}").status_code, 404)


if __name__ == "__main__":
    unittest.main()


"""Tests for unified Django->FastAPI JWT auth, multi-tenant ownership, and GPU credit metering."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps"))

from fastapi.testclient import TestClient

from cover_studio.app import create_app
from cover_studio.auth_guard import encode_hs256_jwt
from cover_studio.engine import Engine


class _DummyEngine(Engine):
    def __init__(self) -> None:
        super().__init__(models=[], device="cpu", tsumugi=None)


def _sample_midi_bytes() -> bytes:
    """Minimal valid single-track Format 0 SMF MIDI file."""
    header = b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0"
    track_data = (
        b"\x00\xff\x51\x03\x07\xa1\x20"  # 120 BPM
        b"\x00\x90\x3c\x64"  # C4 note on
        b"\x83\x60\x80\x3c\x00"  # C4 note off
        b"\x00\xff\x2f\x00"  # End of track
    )
    track = b"MTrk" + len(track_data).to_bytes(4, "big") + track_data
    return header + track


def _make_token(user_id: int, email: str, role: str = "USER", *, exp_offset: int = 3600, token_type: str = "access") -> str:
    return encode_hs256_jwt(
        {
            "token_type": token_type,
            "exp": int(time.time()) + exp_offset,
            "user_id": user_id,
            "email": email,
            "role": role,
        }
    )


class AuthAndUsageMeteringTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old_req_auth = os.environ.get("COVER_STUDIO_REQUIRE_AUTH")
        os.environ["COVER_STUDIO_REQUIRE_AUTH"] = "false"
        self.tmpdir = tempfile.TemporaryDirectory(prefix="auralis-auth-test-")
        self.app = create_app(self.tmpdir.name, _DummyEngine())
        self.client = TestClient(self.app)
        self.token_a = _make_token(101, "alice@harmony.vn", "USER")
        self.token_b = _make_token(202, "bob@harmony.vn", "USER")
        self.token_admin = _make_token(1, "admin@harmony.vn", "ADMIN")

    def tearDown(self) -> None:
        self.app.state.runner.close()
        self.tmpdir.cleanup()
        if self._old_req_auth is None:
            os.environ.pop("COVER_STUDIO_REQUIRE_AUTH", None)
        else:
            os.environ["COVER_STUDIO_REQUIRE_AUTH"] = self._old_req_auth

    def _create_midi_project(self, title: str, token: str | None = None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        files = {"midi": ("demo.mid", io.BytesIO(_sample_midi_bytes()), "audio/midi")}
        return self.client.post("/api/projects", data={"title": title}, files=files, headers=headers)

    def test_token_validation_rejects_expired_tampered_and_refresh(self) -> None:
        expired = _make_token(101, "alice@harmony.vn", exp_offset=-60)
        res_exp = self.client.get("/api/projects", headers={"Authorization": f"Bearer {expired}"})
        self.assertEqual(res_exp.status_code, 401)

        refresh = _make_token(101, "alice@harmony.vn", token_type="refresh")
        res_ref = self.client.get("/api/projects", headers={"Authorization": f"Bearer {refresh}"})
        self.assertEqual(res_ref.status_code, 401)

        tampered = self.token_a[:-4] + "AAAA"
        res_bad = self.client.get("/api/projects", headers={"Authorization": f"Bearer {tampered}"})
        self.assertEqual(res_bad.status_code, 401)

    def test_project_ownership_isolation_between_users_and_admin(self) -> None:
        res = self._create_midi_project("Alice Ballad", token=self.token_a)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        pid = body["id"]
        self.assertEqual(body["owner_id"], 101)
        self.assertEqual(body["owner_email"], "alice@harmony.vn")

        # Anonymous cannot list or access Alice's owned project
        self.assertEqual(self.client.get("/api/projects").json(), [])
        self.assertEqual(self.client.get(f"/api/projects/{pid}").status_code, 401)

        # Bob cannot list, read, rename, or delete Alice's project
        bob_headers = {"Authorization": f"Bearer {self.token_b}"}
        self.assertEqual(self.client.get("/api/projects", headers=bob_headers).json(), [])
        self.assertEqual(self.client.get(f"/api/projects/{pid}", headers=bob_headers).status_code, 403)
        self.assertEqual(
            self.client.patch(f"/api/projects/{pid}", json={"title": "Hacked"}, headers=bob_headers).status_code,
            403,
        )
        self.assertEqual(self.client.delete(f"/api/projects/{pid}", headers=bob_headers).status_code, 403)

        # Query-param token works for media download for owner, blocked for Bob
        self.assertEqual(self.client.get(f"/api/projects/{pid}/source.mid?token={self.token_a}").status_code, 200)
        self.assertEqual(self.client.get(f"/api/projects/{pid}/source.mid?token={self.token_b}").status_code, 403)

        # Admin can list and inspect Alice's project
        admin_headers = {"Authorization": f"Bearer {self.token_admin}"}
        admin_list = self.client.get("/api/projects", headers=admin_headers).json()
        self.assertEqual([p["id"] for p in admin_list], [pid])
        self.assertEqual(self.client.get(f"/api/projects/{pid}", headers=admin_headers).status_code, 200)

        # Alice can rename and delete her own project
        alice_headers = {"Authorization": f"Bearer {self.token_a}"}
        renamed = self.client.patch(f"/api/projects/{pid}", json={"title": "Alice Ballad v2"}, headers=alice_headers)
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.json()["title"], "Alice Ballad v2")
        self.assertEqual(self.client.delete(f"/api/projects/{pid}", headers=alice_headers).status_code, 204)

    def test_usage_wallet_credit_enforcement_and_admin_unit_economics(self) -> None:
        alice_headers = {"Authorization": f"Bearer {self.token_a}"}
        admin_headers = {"Authorization": f"Bearer {self.token_admin}"}

        # Wallet initializes with 100 credits on free plan
        me = self.client.get("/api/usage/me", headers=alice_headers)
        self.assertEqual(me.status_code, 200)
        self.assertTrue(me.json()["authenticated"])
        self.assertEqual(me.json()["wallet"]["plan"], "free")
        self.assertEqual(me.json()["wallet"]["credits_balance"], 100)

        # Admin usage endpoint enforces RBAC (401 guest, 403 user, 200 admin)
        self.assertEqual(self.client.get("/api/admin/usage").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/usage", headers=alice_headers).status_code, 403)
        admin_res = self.client.get("/api/admin/usage", headers=admin_headers)
        self.assertEqual(admin_res.status_code, 200)
        self.assertIn("summary", admin_res.json())
        self.assertIn("rates_usd_per_hour", admin_res.json())

        # Drain Alice's wallet via admin adjustment and verify 402 on GPU job reservation
        drain = self.client.post(
            "/api/admin/wallets/101/credits",
            json={"add_credits": -100, "plan": "free"},
            headers=admin_headers,
        )
        self.assertEqual(drain.status_code, 200)
        self.assertEqual(drain.json()["credits_balance"], 0)

        # Direct usage store reserve check triggers 402
        from fastapi import HTTPException

        from cover_studio.auth_guard import AuthUser

        with self.assertRaises(HTTPException) as ctx:
            self.app.state.usage.reserve_credits(
                job_id="job-low-bal",
                user=AuthUser(user_id=101, email="alice@harmony.vn", role="USER"),
                job_kind="transcribe",
                project_id="demo",
                compute_backend="modal-l4",
            )
        self.assertEqual(ctx.exception.status_code, 402)

        # Top up wallet & test auto-refund on failed job
        topup = self.client.post(
            "/api/admin/wallets/101/credits",
            json={"add_credits": 50, "plan": "pro"},
            headers=admin_headers,
        )
        self.assertEqual(topup.status_code, 200)
        self.assertEqual(topup.json()["plan"], "pro")
        self.assertEqual(topup.json()["credits_balance"], 50)

        self.app.state.usage.reserve_credits(
            job_id="job-fail-refund",
            user=AuthUser(user_id=101, email="alice@harmony.vn", role="USER"),
            job_kind="transcribe",
            project_id="demo",
            compute_backend="modal-l4",
        )
        self.assertEqual(self.client.get("/api/usage/me", headers=alice_headers).json()["wallet"]["credits_balance"], 45)
        self.app.state.usage.mark_finished(
            job_id="job-fail-refund",
            status="error",
            duration_sec=12.5,
            compute_backend="modal-l4",
            error="Simulated GPU error",
        )
        after_refund = self.client.get("/api/usage/me", headers=alice_headers).json()
        self.assertEqual(after_refund["wallet"]["credits_balance"], 50)
        self.assertEqual(after_refund["recent_jobs"][0]["credits_refunded"], 5)
        self.assertGreater(after_refund["recent_jobs"][0]["estimated_cost_usd"], 0.0)

    def test_engine_unload_requires_admin_when_authenticated(self) -> None:
        alice_headers = {"Authorization": f"Bearer {self.token_a}"}
        admin_headers = {"Authorization": f"Bearer {self.token_admin}"}

        # Regular logged-in user cannot evict shared VRAM
        res_user = self.client.post("/api/engine/unload", headers=alice_headers)
        self.assertEqual(res_user.status_code, 403)

        # Admin is allowed to unload VRAM
        res_admin = self.client.post("/api/engine/unload", headers=admin_headers)
        self.assertEqual(res_admin.status_code, 200)

    def test_modal_gpu_enables_audio_transcription_without_local_tsumugi(self) -> None:
        from unittest.mock import patch

        with patch("cover_studio.modal_client.is_modal_enabled", return_value=True):
            cfg = self.client.get("/api/config").json()
            self.assertEqual(cfg["compute_backend"], "modal-l4")
            self.assertTrue(cfg["tsumugi"])

    def test_admin_analytics_includes_practice_shares_and_email_topup(self) -> None:
        alice_headers = {"Authorization": f"Bearer {self.token_a}"}
        admin_headers = {"Authorization": f"Bearer {self.token_admin}"}

        # Top up a user wallet that does not exist yet, passing email
        created = self.client.post(
            "/api/admin/wallets/303/credits",
            json={"add_credits": 25, "plan": "pro", "email": "charlie@harmony.vn"},
            headers=admin_headers,
        )
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["email"], "charlie@harmony.vn")
        self.assertEqual(created.json()["plan"], "pro")
        self.assertEqual(created.json()["credits_balance"], 525)

        # Record a practice session
        sess = self.client.post(
            "/api/practice/sessions",
            json={
                "project_id": "demo-song",
                "take_id": "take-1",
                "song_title": "Nocturne Op.9",
                "mode": "wait",
                "practice_hand": "both",
                "speed": 0.85,
                "score_total": 91,
                "pitch_accuracy": 95.0,
                "timing_accuracy": 88.0,
                "avg_timing_ms": 22.0,
                "hits": 40,
                "misses": 2,
                "extra_notes": 1,
                "max_streak": 18,
                "duration_sec": 45.0,
                "weak_spots": [],
            },
            headers=alice_headers,
        )
        self.assertEqual(sess.status_code, 200)

        analytics = self.client.get("/api/admin/usage", headers=admin_headers)
        self.assertEqual(analytics.status_code, 200)
        body = analytics.json()
        self.assertEqual(body["practice_summary"]["total_sessions"], 1)
        self.assertEqual(body["practice_summary"]["avg_score"], 91.0)
        self.assertEqual(len(body["practice_summary"]["recent_sessions"]), 1)
        self.assertIn("shares_summary", body)
        self.assertIsInstance(body["public_shares"], list)

    def test_production_guard_rejects_default_secret_and_enforces_cors_and_auth(self) -> None:
        from unittest.mock import patch

        from cover_studio.auth_guard import (
            DEFAULT_DEV_SECRET_KEY,
            get_cors_config,
            is_auth_required,
            validate_security_config,
        )

        with patch.dict(
            os.environ,
            {
                "ENVIRONMENT": "production",
                "SECRET_KEY": DEFAULT_DEV_SECRET_KEY,
            },
            clear=False,
        ):
            with self.assertRaises(RuntimeError):
                validate_security_config()

        with patch.dict(
            os.environ,
            {
                "ENVIRONMENT": "production",
                "SECRET_KEY": "a-very-strong-random-production-secret-key-2026",
                "CORS_ALLOWED_ORIGINS": "https://app.harmonyauralis.vn,null,*",
                "COVER_STUDIO_REQUIRE_AUTH": "",
            },
            clear=False,
        ):
            validate_security_config()
            origins, regex = get_cors_config()
            self.assertEqual(origins, ["https://app.harmonyauralis.vn"])
            self.assertIsNone(regex)
            with patch("cover_studio.auth_guard._load_backend_dotenv_value", return_value=None):
                self.assertTrue(is_auth_required())

    def test_guest_blocked_from_modal_cloud_gpu_jobs(self) -> None:
        from unittest.mock import patch

        # When Modal L4 cloud GPU is active, unauthenticated guests cannot submit cloud GPU jobs
        with (
            patch("cover_studio.modal_client.is_modal_enabled", return_value=True),
            patch.dict(os.environ, {"COVER_STUDIO_ALLOW_GUEST_GPU": "false"}, clear=False),
        ):
            res_audio = self.client.post(
                "/api/projects",
                data={"title": "Guest Cloud Audio"},
                files={"audio": ("song.mp3", b"fake-mp3", "audio/mpeg")},
            )
            self.assertEqual(res_audio.status_code, 401)

            res_song = self.client.post(
                "/api/songscriptions",
                files={"audio": ("song.wav", b"RIFF" + b"\x00" * 64, "audio/wav")},
            )
            self.assertEqual(res_song.status_code, 401)

    def test_rate_limiter_enforces_429_with_retry_after(self) -> None:
        self.app.state.rate_limiter.reset()
        self.app.state.rate_limiter.limits["uploads"] = (2, 60.0)
        try:
            r1 = self._create_midi_project("Rate Test 1", token=self.token_a)
            r2 = self._create_midi_project("Rate Test 2", token=self.token_a)
            r3 = self._create_midi_project("Rate Test 3", token=self.token_a)
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r3.status_code, 429)
            self.assertIn("retry-after", {k.lower() for k in r3.headers.keys()})
        finally:
            self.app.state.rate_limiter.limits["uploads"] = (30, 60.0)
            self.app.state.rate_limiter.reset()

    def test_healthz_accessible_without_auth(self) -> None:
        from unittest.mock import patch

        with patch.dict(os.environ, {"COVER_STUDIO_REQUIRE_AUTH": "true"}, clear=False):
            res = self.client.get("/healthz")
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertEqual(body["status"], "ok")
            self.assertEqual(body["service"], "cover-studio")
            self.assertIn("api_version", body)
            self.assertIn("commercial_safe_mode", body)


if __name__ == "__main__":
    unittest.main()


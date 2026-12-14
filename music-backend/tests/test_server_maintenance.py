"""Tests for Admin Server Open/Close (Maintenance Gate) persistence and access control."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from cover_studio.app import create_app
from cover_studio.auth_guard import encode_hs256_jwt
from cover_studio.usage_store import UsageStore


class _DummyEngine:
    tsumugi = None
    device = "cpu"

    def describe(self) -> dict:
        return {"models": [], "score_models": [], "loaded": None, "device": "cpu"}

    def unload(self) -> None:
        pass


def _make_token(user_id: int, email: str, role: str = "USER", *, exp_minutes: int = 30) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "token_type": "access",
        "user_id": user_id,
        "email": email,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=exp_minutes)).timestamp()),
    }
    return encode_hs256_jwt(payload)


class ServerMaintenanceGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_admin_close_and_reopen_server_blocks_users_persists_and_exempts_admin(self) -> None:
        app = create_app(self.root, _DummyEngine())
        client = TestClient(app)
        admin_headers = {"Authorization": f"Bearer {_make_token(1, 'admin@harmony.vn', 'ADMIN')}"}
        user_headers = {"Authorization": f"Bearer {_make_token(2, 'student@harmony.vn', 'USER')}"}
        expired_admin_headers = {
            "Authorization": f"Bearer {_make_token(1, 'admin@harmony.vn', 'ADMIN', exp_minutes=-5)}"
        }

        # 1. Default state is open
        st = client.get("/api/system/status")
        self.assertEqual(st.status_code, 200)
        self.assertFalse(st.json()["is_closed"])
        self.assertEqual(st.json()["status"], "open")
        self.assertEqual(client.get("/api/projects", headers=user_headers).status_code, 200)

        # 2. Guest and non-admin cannot view/toggle admin server-status
        self.assertEqual(client.get("/api/admin/server-status").status_code, 401)
        self.assertEqual(client.post("/api/admin/server-status", json={"is_closed": True}).status_code, 401)
        self.assertEqual(
            client.post("/api/admin/server-status", json={"is_closed": True}, headers=user_headers).status_code,
            403,
        )

        # 3. Admin closes server with custom notice + ETA
        closed = client.post(
            "/api/admin/server-status",
            json={
                "is_closed": True,
                "message": "Đang nâng cấp máy chủ AI Piano.",
                "estimated_reopen": "22:30 hôm nay",
                "cancel_queued_jobs": False,
            },
            headers=admin_headers,
        )
        self.assertEqual(closed.status_code, 200)
        closed_body = closed.json()
        self.assertTrue(closed_body["is_closed"])
        self.assertEqual(closed_body["status"], "closed")
        self.assertEqual(closed_body["message"], "Đang nâng cấp máy chủ AI Piano.")
        self.assertEqual(closed_body["estimated_reopen"], "22:30 hôm nay")
        self.assertEqual(closed_body["updated_by"], "admin@harmony.vn")

        # 4. Non-admin users & guests get 503 SERVER_CLOSED on business APIs
        for path in ("/api/projects", "/api/songscriptions", "/api/usage/me", "/api/billing/catalog"):
            res_user = client.get(path, headers=user_headers)
            self.assertEqual(res_user.status_code, 503, f"Expected 503 on {path} for USER")
            self.assertEqual(res_user.json()["code"], "SERVER_CLOSED")
            self.assertEqual(res_user.json()["detail"], "Đang nâng cấp máy chủ AI Piano.")
            res_guest = client.get(path)
            self.assertEqual(res_guest.status_code, 503, f"Expected 503 on {path} for Guest")

        # 5. Healthz, config, system status & webhook remain reachable
        health = client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["server_status"]["is_closed"])

        cfg = client.get("/api/config")
        self.assertEqual(cfg.status_code, 200)
        self.assertTrue(cfg.json()["server_status"]["is_closed"])

        pub_st = client.get("/api/system/status")
        self.assertEqual(pub_st.status_code, 200)
        self.assertTrue(pub_st.json()["is_closed"])

        # Webhook is NOT intercepted by 503 (reaches route handler even while closed)
        wh = client.post("/api/billing/webhook/payos", json={"code": "00", "data": {}})
        self.assertNotEqual(wh.status_code, 503)

        # 6. Admin bypasses maintenance lock; expired admin token still returns 401 for auto-refresh
        self.assertEqual(client.get("/api/admin/server-status", headers=admin_headers).status_code, 200)
        self.assertEqual(client.get("/api/admin/usage", headers=admin_headers).status_code, 200)
        self.assertEqual(client.get("/api/projects", headers=admin_headers).status_code, 200)
        self.assertEqual(client.get("/api/admin/server-status", headers=expired_admin_headers).status_code, 401)

        # 7. State persists across fresh UsageStore / server restart
        fresh_store = UsageStore(self.root)
        persisted = fresh_store.get_server_status()
        self.assertTrue(persisted["is_closed"])
        self.assertEqual(persisted["message"], "Đang nâng cấp máy chủ AI Piano.")
        self.assertEqual(persisted["estimated_reopen"], "22:30 hôm nay")

        # 8. Admin re-opens server -> regular users immediately regain 200 access
        reopened = client.post(
            "/api/admin/server-status",
            json={"is_closed": False},
            headers=admin_headers,
        )
        self.assertEqual(reopened.status_code, 200)
        self.assertFalse(reopened.json()["is_closed"])
        self.assertEqual(reopened.json()["status"], "open")
        self.assertEqual(client.get("/api/projects", headers=user_headers).status_code, 200)
        self.assertEqual(client.get("/api/billing/catalog").status_code, 200)

    def test_admin_lock_and_unlock_user_blocks_studio_api_immediately(self) -> None:
        app = create_app(self.root, _DummyEngine())
        client = TestClient(app)
        admin_headers = {"Authorization": f"Bearer {_make_token(1, 'admin@harmony.vn', 'ADMIN')}"}
        user_headers = {"Authorization": f"Bearer {_make_token(2, 'student@harmony.vn', 'USER')}"}

        # Before lock: user can access APIs normally
        self.assertEqual(client.get("/api/projects", headers=user_headers).status_code, 200)
        self.assertEqual(client.get("/api/usage/me", headers=user_headers).status_code, 200)

        # Admin cannot self-lock
        self.assertEqual(
            client.post("/api/admin/users/1/lock", json={"locked": True}, headers=admin_headers).status_code,
            400,
        )

        # Non-admin cannot lock anyone
        self.assertEqual(
            client.post("/api/admin/users/2/lock", json={"locked": True}, headers=user_headers).status_code,
            403,
        )

        # Admin locks user #2 -> immediately blocked with 403 ACCOUNT_LOCKED on Studio APIs
        locked = client.post(
            "/api/admin/users/2/lock",
            json={"locked": True, "reason": "Tài khoản vi phạm"},
            headers=admin_headers,
        )
        self.assertEqual(locked.status_code, 200)
        self.assertTrue(locked.json()["locked"])

        res_proj = client.get("/api/projects", headers=user_headers)
        self.assertEqual(res_proj.status_code, 403)
        self.assertEqual(res_proj.json()["code"], "ACCOUNT_LOCKED")
        self.assertEqual(client.get("/api/usage/me", headers=user_headers).status_code, 403)
        # Admin unaffected
        self.assertEqual(client.get("/api/projects", headers=admin_headers).status_code, 200)

        # Persists across fresh UsageStore
        fresh = UsageStore(self.root)
        self.assertIsNotNone(fresh.is_user_locked(2))

        # Admin unlocks user #2 -> immediately regains 200 access
        unlocked = client.post(
            "/api/admin/users/2/lock",
            json={"locked": False},
            headers=admin_headers,
        )
        self.assertEqual(unlocked.status_code, 200)
        self.assertFalse(unlocked.json()["locked"])
        self.assertEqual(client.get("/api/projects", headers=user_headers).status_code, 200)
        self.assertEqual(client.get("/api/usage/me", headers=user_headers).status_code, 200)


if __name__ == "__main__":
    unittest.main()


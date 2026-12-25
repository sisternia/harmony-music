"""Tests for P1-01 (Self-serve Billing, VietQR/SePay/HMAC Webhooks, Wallet Ledger)
and P1-02 (Duration-based Credit Pricing & Margin Protection).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps"))

from fastapi.testclient import TestClient
from symusic import Note, Score, Tempo, TimeSignature, Track

from cover_studio.app import create_app
from cover_studio.auth_guard import AuthUser, encode_hs256_jwt
from cover_studio.billing_mailer import build_billing_email, send_billing_notification
from cover_studio.engine import Engine
from cover_studio.jobs import Job, Runner
from cover_studio.payos_client import (
    sign_payos_data,
    sign_payos_payment_request,
    verify_payos_webhook_payload,
)
from cover_studio.project import Project
from cover_studio.songscription import SongscriptionStore
from cover_studio.usage_store import (
    compute_duration_tier,
    compute_job_credits,
    probe_media_duration_sec,
)


def _write_sample_midi(path: Path) -> None:
    score = Score(ttype="second")
    score.tempos.append(Tempo(0.0, 120.0, ttype="second"))
    score.time_signatures.append(TimeSignature(0.0, 4, 4, ttype="second"))
    track = Track(name="Piano", program=0, ttype="second")
    for i, pitch in enumerate((60, 64, 67, 72, 67, 64, 60, 62)):
        track.notes.append(Note(i * 0.5, 0.45, pitch, 85, "second"))
    score.tracks.append(track)
    score.dump_midi(str(path))


class _DummyEngine(Engine):
    def __init__(self) -> None:
        super().__init__(models=[], device="cpu", tsumugi=None)


def _make_token(user_id: int, email: str, role: str = "USER") -> str:
    return encode_hs256_jwt(
        {
            "token_type": "access",
            "exp": int(time.time()) + 3600,
            "user_id": user_id,
            "email": email,
            "role": role,
        }
    )


class BillingAndDurationCreditsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "COVER_STUDIO_REQUIRE_AUTH",
                "PAYOS_CLIENT_ID",
                "PAYOS_API_KEY",
                "PAYOS_CHECKSUM_KEY",
                "PAYMENT_SANDBOX_ENABLED",
                "EMAIL_BACKEND",
                "EMAIL_HOST",
                "EMAIL_PORT",
                "EMAIL_HOST_USER",
                "EMAIL_HOST_PASSWORD",
                "EMAIL_USE_TLS",
                "DEFAULT_FROM_EMAIL",
                "APP_BASE_URL",
            )
        }
        os.environ["COVER_STUDIO_REQUIRE_AUTH"] = "false"
        # Isolate non-PayOS/non-SMTP tests from developer's local music-backend/.env credentials
        os.environ["PAYOS_CLIENT_ID"] = ""
        os.environ["PAYOS_API_KEY"] = ""
        os.environ["PAYOS_CHECKSUM_KEY"] = ""
        os.environ["PAYMENT_SANDBOX_ENABLED"] = "true"
        os.environ["EMAIL_BACKEND"] = "disabled"
        self.tmpdir = tempfile.TemporaryDirectory(prefix="auralis-billing-test-")
        self.app = create_app(self.tmpdir.name, _DummyEngine())
        self.client = TestClient(self.app)
        self.alice_token = _make_token(501, "alice@harmony.vn", "USER")
        self.bob_token = _make_token(502, "bob@harmony.vn", "USER")
        self.admin_token = _make_token(1, "admin@harmony.vn", "ADMIN")
        self.alice_headers = {"Authorization": f"Bearer {self.alice_token}"}
        self.bob_headers = {"Authorization": f"Bearer {self.bob_token}"}
        self.admin_headers = {"Authorization": f"Bearer {self.admin_token}"}

    def tearDown(self) -> None:
        self.app.state.runner.close()
        self.tmpdir.cleanup()
        for k, val in self._env_backup.items():
            if val is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = val

    def test_duration_tier_scaling_and_margin_protection(self) -> None:
        # 4-minute tiers: <=240s -> 1x, 241..480s -> 2x, 481..720s -> 3x, 18min (1080s) -> 5x
        self.assertEqual(compute_duration_tier(None, "transcribe"), 1)
        self.assertEqual(compute_duration_tier(180, "transcribe"), 1)
        self.assertEqual(compute_duration_tier(240, "transcribe"), 1)
        self.assertEqual(compute_duration_tier(241, "transcribe"), 2)
        self.assertEqual(compute_duration_tier(480, "transcribe"), 2)
        self.assertEqual(compute_duration_tier(540, "transcribe"), 3)
        self.assertEqual(compute_duration_tier(1080, "transcribe"), 5)
        self.assertEqual(compute_duration_tier(99999, "transcribe"), 10)  # capped

        # Non-scaled job kinds stay flat regardless of duration
        self.assertEqual(compute_duration_tier(1080, "style"), 1)
        self.assertEqual(compute_job_credits("style", duration_sec=1080), 5)
        self.assertEqual(compute_job_credits("retranscribe", duration_sec=1080), 2)

        # Scaled job kinds multiply accurately
        self.assertEqual(compute_job_credits("transcribe", duration_sec=180), 5)
        self.assertEqual(compute_job_credits("transcribe", duration_sec=540), 15)
        self.assertEqual(compute_job_credits("songscription", duration_sec=360), 8)
        self.assertEqual(compute_job_credits("generate", count=2, duration_sec=120), 4)
        self.assertEqual(compute_job_credits("generate", count=2, duration_sec=300), 8)

        # Estimation endpoint matches backend formula
        est = self.client.get("/api/usage/estimate?kind=generate&count=2&duration_sec=500")
        self.assertEqual(est.status_code, 200)
        body = est.json()
        self.assertEqual(body["duration_tier"], 3)
        self.assertEqual(body["credits"], 12)
        self.assertEqual(body["tier_unit_sec"], 240)

        # Reserve duration-scaled credits -> logs duration_tier & ledger -> auto-refunds full amount on error
        alice = AuthUser(user_id=501, email="alice@harmony.vn", role="USER")
        # Initialize Alice's starter wallet (10 cr signup_bonus) then top up +20 -> 30 cr for a 9-minute tier-3 job (15 cr)
        self.app.state.usage.get_user_entitlements(alice)
        self.app.state.usage.topup_wallet(501, add_credits=20, email="alice@harmony.vn")
        charged = self.app.state.usage.reserve_credits(
            job_id="job-long-song",
            user=alice,
            job_kind="transcribe",
            project_id="symphony",
            compute_backend="modal-l4",
            audio_duration_sec=540.0,
        )
        self.assertEqual(charged, 15)

        me_after = self.client.get("/api/usage/me", headers=self.alice_headers).json()
        self.assertEqual(me_after["wallet"]["credits_balance"], 15)
        self.assertEqual(me_after["recent_jobs"][0]["duration_tier"], 3)
        self.assertEqual(me_after["recent_jobs"][0]["audio_duration_sec"], 540.0)
        tx_types = [t["tx_type"] for t in me_after["recent_transactions"]]
        self.assertIn("signup_bonus", tx_types)
        self.assertIn("job_charge", tx_types)

        self.app.state.usage.mark_finished(
            job_id="job-long-song",
            status="cancelled",
            duration_sec=5.0,
            compute_backend="modal-l4",
        )
        me_refunded = self.client.get("/api/usage/me", headers=self.alice_headers).json()
        self.assertEqual(me_refunded["wallet"]["credits_balance"], 30)
        self.assertEqual(me_refunded["recent_transactions"][0]["tx_type"], "job_refund")
        self.assertEqual(me_refunded["recent_transactions"][0]["credits_delta"], 15)

    def test_probe_midi_duration_uses_symusic(self) -> None:
        import symusic

        score = symusic.Score(480)
        score.tempos.append(symusic.Tempo(0, 120.0))
        track = symusic.Track(program=0, is_drum=False, name="Piano")
        # 600 beats at 120 BPM = 300 seconds (5 minutes -> tier 2)
        track.notes.append(symusic.Note(time=0, duration=480 * 600, pitch=60, velocity=80))
        score.tracks.append(track)
        midi_path = Path(self.tmpdir.name) / "five_min.mid"
        score.dump_midi(str(midi_path))

        dur = probe_media_duration_sec(midi_path)
        self.assertIsNotNone(dur)
        assert dur is not None
        self.assertAlmostEqual(dur, 300.0, delta=1.5)
        self.assertEqual(compute_duration_tier(dur, "generate"), 2)

    def test_billing_catalog_sandbox_checkout_isolation_and_idempotency(self) -> None:
        with patch.dict(os.environ, {"PAYMENT_SANDBOX_ENABLED": "true"}, clear=False):
            cat = self.client.get("/api/billing/catalog")
            self.assertEqual(cat.status_code, 200)
            cat_body = cat.json()
            skus = {item["sku"] for item in cat_body["items"]}
            self.assertTrue({"pro_monthly", "pro_yearly", "academy_monthly", "pack_standard"}.issubset(skus))
            self.assertTrue(cat_body["gateway"]["sandbox_enabled"])
            self.assertNotIn("PAYMENT_WEBHOOK_SECRET", json.dumps(cat_body))

            # Unauthenticated user cannot create an order
            self.assertEqual(self.client.post("/api/billing/orders", json={"sku": "pro_monthly"}).status_code, 401)

            # Alice creates a Pro Monthly order
            ord_res = self.client.post("/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers)
            self.assertEqual(ord_res.status_code, 200)
            order = ord_res.json()
            code = order["order_code"]
            self.assertTrue(code.startswith("HA"))
            self.assertEqual(order["amount_vnd"], 149_000)
            self.assertEqual(order["credits_grant"], 200)
            self.assertEqual(order["status"], "pending")

            # Bob cannot inspect, cancel, or simulate Alice's order
            self.assertEqual(self.client.get(f"/api/billing/orders/{code}", headers=self.bob_headers).status_code, 403)
            self.assertEqual(
                self.client.post(f"/api/billing/orders/{code}/cancel", headers=self.bob_headers).status_code, 403
            )
            self.assertEqual(
                self.client.post(f"/api/billing/orders/{code}/simulate-paid", headers=self.bob_headers).status_code, 403
            )

            # Alice simulates payment in Sandbox -> wallet upgraded to Pro +200 credits
            sim1 = self.client.post(f"/api/billing/orders/{code}/simulate-paid", headers=self.alice_headers)
            self.assertEqual(sim1.status_code, 200)
            sim1_body = sim1.json()
            self.assertFalse(sim1_body["already_paid"])
            self.assertEqual(sim1_body["order"]["status"], "paid")
            self.assertEqual(sim1_body["wallet"]["plan"], "pro")
            self.assertEqual(sim1_body["wallet"]["credits_balance"], 210)

            # Second confirmation is strictly idempotent (no double credit!)
            sim2 = self.client.post(f"/api/billing/orders/{code}/simulate-paid", headers=self.alice_headers)
            self.assertEqual(sim2.status_code, 200)
            self.assertTrue(sim2.json()["already_paid"])
            self.assertEqual(sim2.json()["wallet"]["credits_balance"], 210)

            # Transaction ledger records purchase
            txs = self.client.get("/api/billing/transactions", headers=self.alice_headers).json()["transactions"]
            self.assertEqual(txs[0]["tx_type"], "purchase")
            self.assertEqual(txs[0]["credits_delta"], 200)
            self.assertEqual(txs[0]["amount_vnd"], 149_000)
            self.assertEqual(txs[0]["reference_id"], code)

            # Cancel flow works for pending orders and blocks later confirmation
            ord2 = self.client.post("/api/billing/orders", json={"sku": "pack_starter"}, headers=self.alice_headers).json()
            c_res = self.client.post(
                f"/api/billing/orders/{ord2['order_code']}/cancel", headers=self.alice_headers
            )
            self.assertEqual(c_res.status_code, 200)
            self.assertEqual(c_res.json()["status"], "cancelled")
            self.assertEqual(
                self.client.post(
                    f"/api/billing/orders/{ord2['order_code']}/simulate-paid", headers=self.alice_headers
                ).status_code,
                409,
            )

        # When sandbox is disabled, simulate-paid is blocked with 403
        with patch.dict(os.environ, {"PAYMENT_SANDBOX_ENABLED": "false"}, clear=False):
            ord3 = self.client.post("/api/billing/orders", json={"sku": "pack_starter"}, headers=self.alice_headers).json()
            blocked = self.client.post(
                f"/api/billing/orders/{ord3['order_code']}/simulate-paid", headers=self.alice_headers
            )
            self.assertEqual(blocked.status_code, 403)

    def test_payment_webhooks_sepay_hmac_and_admin_revenue_analytics(self) -> None:
        secret = "test-sepay-payos-webhook-secret-2026"
        with patch.dict(
            os.environ,
            {
                "PAYMENT_WEBHOOK_SECRET": secret,
                "VIETQR_BANK_ID": "MB",
                "VIETQR_ACCOUNT_NO": "0987654321",
                "VIETQR_ACCOUNT_NAME": "HARMONY AURALIS",
                "PAYMENT_SANDBOX_ENABLED": "false",
            },
            clear=False,
        ):
            # Create pack_standard order -> verifies real VietQR URL is built
            ord1 = self.client.post("/api/billing/orders", json={"sku": "pack_standard"}, headers=self.alice_headers).json()
            code1 = ord1["order_code"]
            self.assertIn("img.vietqr.io/image/MB-0987654321", ord1["qr_url"])

            # Invalid auth rejected with 401
            self.assertEqual(
                self.client.post("/api/billing/webhooks/payment", json={"content": code1, "transferAmount": 119000}).status_code,
                401,
            )

            # Outgoing transfer ignored cleanly
            out_res = self.client.post(
                "/api/billing/webhooks/payment",
                json={"transferType": "out", "content": code1, "transferAmount": 119000},
                headers={"Authorization": f"Apikey {secret}"},
            )
            self.assertEqual(out_res.status_code, 200)
            self.assertTrue(out_res.json().get("ignored"))

            # Underpayment rejected with 400
            under_res = self.client.post(
                "/api/billing/webhooks/payment",
                json={"transferType": "in", "content": f"MBVCB.{code1}.UNDER", "transferAmount": 50000, "id": "TX-LOW"},
                headers={"Authorization": f"Apikey {secret}"},
            )
            self.assertEqual(under_res.status_code, 400)

            # Valid SePay Apikey webhook settles order
            sepay_payload = {
                "id": "SEPAY-90001",
                "gateway": "MBBank",
                "transferType": "in",
                "transferAmount": 119000,
                "content": f"MBVCB.889911.{code1}.NAP CREDIT",
            }
            wh1 = self.client.post(
                "/api/billing/webhooks/payment",
                json=sepay_payload,
                headers={"Authorization": f"Apikey {secret}"},
            )
            self.assertEqual(wh1.status_code, 200)
            self.assertTrue(wh1.json()["ok"])
            self.assertEqual(wh1.json()["wallet"]["credits_balance"], 150)  # 10 initial + 140 pack

            # Replay same SePay webhook -> idempotent, balance stays 150
            wh1_dup = self.client.post(
                "/api/billing/webhooks/payment",
                json=sepay_payload,
                headers={"Authorization": f"Apikey {secret}"},
            )
            self.assertEqual(wh1_dup.status_code, 200)
            self.assertTrue(wh1_dup.json()["already_paid"])
            self.assertEqual(wh1_dup.json()["wallet"]["credits_balance"], 150)

            # Valid HMAC-SHA256 webhook settles Academy order for Bob
            ord2 = self.client.post("/api/billing/orders", json={"sku": "academy_monthly"}, headers=self.bob_headers).json()
            code2 = ord2["order_code"]
            raw_payos = json.dumps(
                {
                    "provider": "payos",
                    "data": {
                        "description": f"Thanh toan {code2}",
                        "amount": 690000,
                        "reference": "PAYOS-77002",
                    },
                }
            ).encode("utf-8")
            sig = hmac.new(secret.encode("utf-8"), raw_payos, hashlib.sha256).hexdigest()

            # Wrong signature rejected
            self.assertEqual(
                self.client.post(
                    "/api/billing/webhooks/payment",
                    content=raw_payos,
                    headers={"Content-Type": "application/json", "X-Webhook-Signature": "deadbeef"},
                ).status_code,
                401,
            )

            wh2 = self.client.post(
                "/api/billing/webhooks/payment",
                content=raw_payos,
                headers={"Content-Type": "application/json", "X-Webhook-Signature": f"sha256={sig}"},
            )
            self.assertEqual(wh2.status_code, 200)
            self.assertEqual(wh2.json()["wallet"]["plan"], "academy")
            self.assertEqual(wh2.json()["wallet"]["credits_balance"], 1210)

            # Admin analytics reports revenue summary & gross margin
            admin_stats = self.client.get("/api/admin/usage", headers=self.admin_headers).json()
            rev = admin_stats["revenue_summary"]
            self.assertEqual(rev["paid_orders"], 2)
            self.assertEqual(rev["total_revenue_vnd"], 809_000)
            self.assertEqual(rev["total_credits_sold"], 1340)
            self.assertEqual(rev["gross_margin_pct"], 100.0)
            self.assertEqual(len(admin_stats["recent_orders"]), 2)

    def test_payos_v2_create_sync_cancel_and_webhook_verification(self) -> None:
        checksum = "payos-test-checksum-key-2026"
        # 1. Signature algorithm matches PayOS v2 sorted-key HMAC-SHA256 spec
        expected_raw = "amount=149000&cancelUrl=https://a.vn/c&description=HA261213TEST01&orderCode=123456&returnUrl=https://a.vn/r"
        expected_sig = hmac.new(checksum.encode("utf-8"), expected_raw.encode("utf-8"), hashlib.sha256).hexdigest()
        actual_sig = sign_payos_payment_request(
            amount=149000,
            cancel_url="https://a.vn/c",
            description="HA261213TEST01",
            order_code=123456,
            return_url="https://a.vn/r",
            checksum_key=checksum,
        )
        self.assertEqual(actual_sig, expected_sig)

        with patch.dict(
            os.environ,
            {
                "PAYOS_CLIENT_ID": "client-test-id",
                "PAYOS_API_KEY": "api-test-key",
                "PAYOS_CHECKSUM_KEY": checksum,
                "PAYMENT_SANDBOX_ENABLED": "false",
            },
            clear=False,
        ):
            # Catalog advertises PayOS as active provider and disables sandbox
            cat = self.client.get("/api/billing/catalog").json()
            self.assertEqual(cat["gateway"]["active_provider"], "payos")
            self.assertTrue(cat["gateway"]["payos_configured"])
            self.assertFalse(cat["gateway"]["sandbox_enabled"])

            # 2. Official PayOS webhook test probe (orderCode=123) verifies cleanly with 200 OK
            probe_data = {
                "orderCode": 123,
                "amount": 3000,
                "description": "VQRIO123",
                "accountNumber": "12345678",
                "reference": "TF230204212323",
                "code": "00",
                "desc": "Thành công",
            }
            probe_payload = {
                "code": "00",
                "desc": "success",
                "success": True,
                "data": probe_data,
                "signature": sign_payos_data(probe_data, checksum),
            }
            self.assertTrue(verify_payos_webhook_payload(probe_payload, checksum))
            probe_res = self.client.post("/api/billing/webhooks/payos", json=probe_payload)
            self.assertEqual(probe_res.status_code, 200)
            self.assertTrue(probe_res.json()["verified"])

            # Invalid signature rejected with 401
            bad_probe = {**probe_payload, "signature": "00" * 32}
            self.assertEqual(self.client.post("/api/billing/webhooks/payos", json=bad_probe).status_code, 401)

            # 3. Create PayOS order (mocking PayOS HTTP call)
            def _fake_create(_cfg, **kwargs):
                return {
                    "bin": "970422",
                    "accountNumber": "VQRQ00112233",
                    "accountName": "NGUYEN DINH ANH VU",
                    "amount": kwargs["amount_vnd"],
                    "description": f"CS {kwargs['description']}",
                    "orderCode": kwargs["payos_order_code"],
                    "paymentLinkId": "plink_abc123",
                    "checkoutUrl": "https://pay.payos.vn/web/plink_abc123",
                    "qrCode": "00020101021238570010A000000727...",
                    "status": "PENDING",
                }

            with patch("cover_studio.usage_store.create_payos_payment_link", side_effect=_fake_create):
                ord_res = self.client.post(
                    "/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers
                )
            self.assertEqual(ord_res.status_code, 200)
            order = ord_res.json()
            self.assertEqual(order["provider"], "payos")
            self.assertEqual(order["bank_id"], "MBBank")
            self.assertEqual(order["account_no"], "VQRQ00112233")
            self.assertEqual(order["checkout_url"], "https://pay.payos.vn/web/plink_abc123")
            self.assertIn("img.vietqr.io/image/970422-VQRQ00112233", order["qr_url"])
            payos_int_code = order["payos_order_code"]
            self.assertIsInstance(payos_int_code, int)

            # 4. Settle order via signed PayOS webhook + verify idempotency on duplicate replay
            paid_data = {
                "orderCode": payos_int_code,
                "amount": 149000,
                "description": order["transfer_content"],
                "accountNumber": "VQRQ00112233",
                "reference": "FT261213PAYOS01",
                "paymentLinkId": "plink_abc123",
                "code": "00",
                "desc": "Thành công",
            }
            paid_webhook = {
                "code": "00",
                "desc": "success",
                "success": True,
                "data": paid_data,
                "signature": sign_payos_data(paid_data, checksum),
            }
            wh_res = self.client.post("/api/billing/webhooks/payos", json=paid_webhook)
            self.assertEqual(wh_res.status_code, 200)
            self.assertFalse(wh_res.json()["already_paid"])
            self.assertEqual(wh_res.json()["wallet"]["plan"], "pro")
            self.assertEqual(wh_res.json()["wallet"]["credits_balance"], 210)

            wh_dup = self.client.post("/api/billing/webhooks/payos", json=paid_webhook)
            self.assertEqual(wh_dup.status_code, 200)
            self.assertTrue(wh_dup.json()["already_paid"])
            self.assertEqual(wh_dup.json()["wallet"]["credits_balance"], 210)

            # 5. Live gateway polling sync (works on localhost without webhook tunnel!)
            with patch("cover_studio.usage_store.create_payos_payment_link", side_effect=_fake_create):
                ord2 = self.client.post(
                    "/api/billing/orders", json={"sku": "pack_starter"}, headers=self.bob_headers
                ).json()
            payos_code2 = ord2["payos_order_code"]
            with patch(
                "cover_studio.usage_store.get_payos_payment_link",
                return_value={
                    "id": "plink_bob",
                    "orderCode": payos_code2,
                    "amount": 49000,
                    "amountPaid": 49000,
                    "status": "PAID",
                    "transactions": [{"reference": "FT261213BOB02", "amount": 49000}],
                },
            ):
                synced = self.client.post(
                    f"/api/billing/orders/sync-payos/{payos_code2}", headers=self.bob_headers
                )
            self.assertEqual(synced.status_code, 200)
            self.assertEqual(synced.json()["status"], "paid")
            bob_me = self.client.get("/api/usage/me", headers=self.bob_headers).json()
            self.assertEqual(bob_me["wallet"]["credits_balance"], 60)  # 10 initial + 50 pack

            # 6. Cancel pending PayOS order calls cancel upstream
            with patch("cover_studio.usage_store.create_payos_payment_link", side_effect=_fake_create):
                ord3 = self.client.post(
                    "/api/billing/orders", json={"sku": "pack_starter"}, headers=self.bob_headers
                ).json()
            with patch("cover_studio.usage_store.cancel_payos_payment_link") as mock_cancel:
                c_res = self.client.post(
                    f"/api/billing/orders/{ord3['order_code']}/cancel", headers=self.bob_headers
                )
            self.assertEqual(c_res.status_code, 200)
            self.assertEqual(c_res.json()["status"], "cancelled")
            mock_cancel.assert_called_once()

    def _buy_sandbox(self, sku: str, headers: dict[str, str]) -> dict:
        ord_res = self.client.post("/api/billing/orders", json={"sku": sku}, headers=headers)
        self.assertEqual(ord_res.status_code, 200, ord_res.text)
        code = ord_res.json()["order_code"]
        sim_res = self.client.post(f"/api/billing/orders/{code}/simulate-paid", headers=headers)
        self.assertEqual(sim_res.status_code, 200, sim_res.text)
        return sim_res.json()

    def _create_midi_project_with_takes(self, owner_id: int, owner_email: str, num_takes: int = 1) -> tuple[Project, list[str]]:
        p = Project.create(self.tmpdir.name, "Plan Gate Song", owner_id=owner_id, owner_email=owner_email)
        _write_sample_midi(p.source_path)
        p.update(source={"created": "2026-12-13T00:00:00Z", "notes": 8, "duration": 4.0})
        tids: list[str] = []
        for idx in range(num_takes):
            take = p.new_takes(
                1,
                {
                    "params": {},
                    "model": {"id": "dummy", "label": "Dummy"},
                    "seed": 100 + idx,
                    "count": 1,
                    "continue_from": None,
                },
            )[0]
            tid = take["id"]
            _write_sample_midi(p.take_midi(tid))
            p.update_take(tid, name=f"Take {idx + 1}", state="done", duration=4.0, notes=8)
            tids.append(tid)
        return p, tids

    def test_credit_pack_does_not_upgrade_plan_or_unlock_entitlements(self) -> None:
        # Catalog exposes structured plan_entitlements matrix
        cat = self.client.get("/api/billing/catalog").json()
        self.assertIn("plan_entitlements", cat)
        self.assertEqual(cat["plan_entitlements"]["free"]["max_takes_per_batch"], 2)
        self.assertEqual(cat["plan_entitlements"]["pro"]["max_takes_per_batch"], 3)
        self.assertTrue(cat["plan_entitlements"]["academy"]["batch_four_levels"])

        # Alice buys the largest credit pack (400 cr) while on Free
        settled = self._buy_sandbox("pack_studio", self.alice_headers)
        self.assertEqual(settled["wallet"]["plan"], "free")
        self.assertIsNone(settled["wallet"]["plan_expires_at"])
        self.assertEqual(settled["wallet"]["credits_balance"], 410)  # 10 + 400

        # Usage summary & storage quota remain strictly Free
        me = self.client.get("/api/usage/me", headers=self.alice_headers).json()
        ent = me["entitlements"]
        self.assertEqual(ent["plan"], "free")
        self.assertFalse(ent["priority_queue"])
        self.assertEqual(ent["max_takes_per_batch"], 2)
        self.assertEqual(ent["max_public_shares"], 3)
        self.assertEqual(ent["max_songscriptions"], 2)
        self.assertEqual(ent["storage_quota_mb"], 500)
        self.assertFalse(ent["batch_four_levels"])
        self.assertFalse(ent["commercial_license"])

        storage = self.client.get("/api/storage/me", headers=self.alice_headers).json()
        self.assertEqual(storage["quota_mb"], 500)

        # Free user with 1,300 credits is STILL blocked from count=3 generate & Academy 4-level batch
        p, tids = self._create_midi_project_with_takes(501, "alice@harmony.vn", num_takes=1)
        gen3 = self.client.post(
            f"/api/projects/{p.id}/takes",
            json={"count": 3},
            headers=self.alice_headers,
        )
        self.assertEqual(gen3.status_code, 403)
        self.assertIn("Pro Studio", gen3.json()["detail"])

        batch_res = self.client.post(
            f"/api/projects/{p.id}/adaptive-difficulty/batch",
            json={"target": "take", "take_id": tids[0], "hand_size": "medium"},
            headers=self.alice_headers,
        )
        self.assertEqual(batch_res.status_code, 403)
        self.assertIn("Học viện", batch_res.json()["detail"])

    def test_plan_subscription_unlocks_full_entitlements_stacks_expiry_and_academy_batch(self) -> None:
        # 1. Subscribe Pro Monthly (+200 cr, 30 days)
        pro1 = self._buy_sandbox("pro_monthly", self.alice_headers)
        self.assertEqual(pro1["wallet"]["plan"], "pro")
        self.assertEqual(pro1["wallet"]["credits_balance"], 210)
        exp1_str = pro1["wallet"]["plan_expires_at"]
        self.assertIsNotNone(exp1_str)
        exp1 = datetime.fromisoformat(exp1_str)
        now_utc = datetime.now(timezone.utc)
        self.assertGreater((exp1 - now_utc).total_seconds(), 29 * 86400)

        me_pro = self.client.get("/api/usage/me", headers=self.alice_headers).json()
        self.assertEqual(me_pro["entitlements"]["plan"], "pro")
        self.assertTrue(me_pro["entitlements"]["priority_queue"])
        self.assertEqual(me_pro["entitlements"]["queue_priority"], 1)
        self.assertEqual(me_pro["entitlements"]["max_takes_per_batch"], 3)
        self.assertIsNone(me_pro["entitlements"]["max_public_shares"])
        self.assertIsNone(me_pro["entitlements"]["max_songscriptions"])
        self.assertEqual(me_pro["entitlements"]["storage_quota_mb"], 2048)
        self.assertFalse(me_pro["entitlements"]["batch_four_levels"])
        self.assertEqual(self.client.get("/api/storage/me", headers=self.alice_headers).json()["quota_mb"], 2048)

        # 2. Active Pro user cannot re-subscribe to Pro (409), but can still top up one-time credit packs
        dup_pro = self.client.post("/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers)
        self.assertEqual(dup_pro.status_code, 409)
        topup = self._buy_sandbox("pack_starter", self.alice_headers)
        self.assertEqual(topup["wallet"]["plan"], "pro")
        self.assertEqual(topup["wallet"]["credits_balance"], 260)

        # 3. Pro still cannot call Academy 4-level batch
        p, tids = self._create_midi_project_with_takes(501, "alice@harmony.vn", num_takes=1)
        pro_batch = self.client.post(
            f"/api/projects/{p.id}/adaptive-difficulty/batch",
            json={"target": "take", "take_id": tids[0], "hand_size": "medium"},
            headers=self.alice_headers,
        )
        self.assertEqual(pro_batch.status_code, 403)

        # 4. Upgrade to Academy Monthly -> unlocks 10 GB, priority 2, commercial license, 4-level batch!
        acad = self._buy_sandbox("academy_monthly", self.alice_headers)
        self.assertEqual(acad["wallet"]["plan"], "academy")
        self.assertEqual(acad["wallet"]["credits_balance"], 1460)
        me_acad = self.client.get("/api/usage/me", headers=self.alice_headers).json()
        self.assertEqual(me_acad["entitlements"]["queue_priority"], 2)
        self.assertTrue(me_acad["entitlements"]["batch_four_levels"])
        self.assertTrue(me_acad["entitlements"]["commercial_license"])
        self.assertEqual(self.client.get("/api/storage/me", headers=self.alice_headers).json()["quota_mb"], 10240)

        acad_batch = self.client.post(
            f"/api/projects/{p.id}/adaptive-difficulty/batch",
            json={"target": "take", "take_id": tids[0], "hand_size": "small", "include_fingering": True},
            headers=self.alice_headers,
        )
        self.assertEqual(acad_batch.status_code, 200, acad_batch.text)
        body = acad_batch.json()
        self.assertEqual(body["count"], 4)
        self.assertEqual(
            [item["level"] for item in body["created_takes"]],
            ["beginner", "intermediate", "concert", "vocal_accompaniment"],
        )
        for item in body["created_takes"]:
            self.assertTrue((p.take_dir(item["id"]) / "score.musicxml").is_file())
            self.assertTrue(p.take_midi(item["id"]).is_file())

    def test_expired_plan_auto_downgrades_while_preserving_all_credits(self) -> None:
        self._buy_sandbox("pro_monthly", self.alice_headers)  # 210 cr, plan=pro
        self._buy_sandbox("pack_starter", self.alice_headers)  # +50 cr -> 260 cr, still plan=pro

        # Backdate plan_expires_at in SQLite to simulate expiry (explicitly close for Windows file lock)
        db_path = self.app.state.usage.db_path
        conn = sqlite3.connect(db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE user_wallets SET plan_expires_at = ? WHERE user_id = ?",
                    ("2020-01-01T00:00:00+00:00", 501),
                )
        finally:
            conn.close()

        me = self.client.get("/api/usage/me", headers=self.alice_headers).json()
        self.assertEqual(me["wallet"]["plan"], "free")
        self.assertIsNone(me["wallet"]["plan_expires_at"])
        # 100% of credits preserved even after subscription expires!
        self.assertEqual(me["wallet"]["credits_balance"], 260)
        self.assertEqual(me["entitlements"]["plan"], "free")
        self.assertEqual(me["entitlements"]["max_takes_per_batch"], 2)
        self.assertEqual(me["entitlements"]["storage_quota_mb"], 500)
        tx_types = [t["tx_type"] for t in me["recent_transactions"]]
        self.assertIn("plan_expired", tx_types)

    def test_free_share_and_songscription_quotas_enforced_until_pro_upgrade(self) -> None:
        p, tids = self._create_midi_project_with_takes(501, "alice@harmony.vn", num_takes=4)

        # Free user can create 3 public shares
        for i in range(3):
            res = self.client.post(f"/api/projects/{p.id}/takes/{tids[i]}/share", headers=self.alice_headers)
            self.assertEqual(res.status_code, 200, res.text)
        # Re-sharing an already shared take still works at cap
        res_dup = self.client.post(f"/api/projects/{p.id}/takes/{tids[0]}/share", headers=self.alice_headers)
        self.assertEqual(res_dup.status_code, 200)

        # Buying a credit pack does NOT raise the 3-share Free cap
        self._buy_sandbox("pack_starter", self.alice_headers)
        res4_blocked = self.client.post(f"/api/projects/{p.id}/takes/{tids[3]}/share", headers=self.alice_headers)
        self.assertEqual(res4_blocked.status_code, 403)
        self.assertIn("tối đa 3", res4_blocked.json()["detail"])

        # Seed 2 Songscriptions owned by Alice -> hits Free cap (2)
        ss_store = SongscriptionStore(self.tmpdir.name)
        dummy_audio = Path(self.tmpdir.name) / "dummy_vocal.wav"
        dummy_audio.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        for idx in range(2):
            ss_store.create(
                f"Song {idx + 1}",
                dummy_audio,
                source_kind="upload",
                project_id=None,
                requested_language="vi",
                model_id="qwen3-asr-1.7b",
                isolate_vocals=True,
                owner_id=501,
                owner_email="alice@harmony.vn",
            )
        ss_list = self.client.get("/api/songscriptions", headers=self.alice_headers).json()
        self.assertEqual(ss_list["quota"]["used"], 2)
        self.assertEqual(ss_list["quota"]["limit"], 2)

        ss3_blocked = self.client.post(
            "/api/songscriptions",
            data={"title": "Third Song"},
            headers=self.alice_headers,
        )
        self.assertEqual(ss3_blocked.status_code, 403)
        self.assertIn("tối đa 2", ss3_blocked.json()["detail"])

        # Upgrading to Pro unlocks unlimited shares & Songscriptions immediately!
        self._buy_sandbox("pro_monthly", self.alice_headers)
        res4_ok = self.client.post(f"/api/projects/{p.id}/takes/{tids[3]}/share", headers=self.alice_headers)
        self.assertEqual(res4_ok.status_code, 200)

        ss_list_pro = self.client.get("/api/songscriptions", headers=self.alice_headers).json()
        self.assertIsNone(ss_list_pro["quota"]["limit"])
        # Now passes the quota guard (hits 400 missing audio source instead of 403 quota)
        ss3_past_quota = self.client.post(
            "/api/songscriptions",
            data={"title": "Third Song"},
            headers=self.alice_headers,
        )
        self.assertEqual(ss3_past_quota.status_code, 400)

    def test_priority_queue_runs_academy_before_pro_before_free(self) -> None:
        gate_started = threading.Event()
        gate_release = threading.Event()
        all_done = threading.Event()
        order: list[str] = []

        def _handle(job: Job) -> None:
            order.append(job.id)
            if job.id == "gate":
                gate_started.set()
                gate_release.wait(timeout=5.0)
            if len(order) >= 5:
                all_done.set()

        runner = Runner(_handle, lambda _j: None)
        try:
            runner.submit("generate", "p0", job_id="gate", priority=0)
            self.assertTrue(gate_started.wait(timeout=3.0))
            # While gate holds the single worker, enqueue mixed priorities
            runner.submit("generate", "p1", job_id="free-1", priority=0)
            runner.submit("generate", "p2", job_id="pro-1", priority=1)
            runner.submit("generate", "p3", job_id="academy-1", priority=2)
            runner.submit("generate", "p4", job_id="free-2", priority=0)
            gate_release.set()
            self.assertTrue(all_done.wait(timeout=5.0))
            self.assertEqual(order, ["gate", "academy-1", "pro-1", "free-1", "free-2"])
        finally:
            runner.close()

    def test_billing_email_templates_render_rich_html_and_escape_html(self) -> None:
        plan_order = {
            "order_code": "HA261213PRO01",
            "title": "Gói Pro Studio (1 tháng)",
            "item_kind": "plan",
            "plan_grant": "pro",
            "credits_grant": 500,
            "amount_vnd": 149000,
            "provider": "payos",
            "provider_tx_id": "FT261213001",
            "paid_at": "2026-12-13T07:00:00+00:00",
        }
        plan_wallet = {
            "plan": "pro",
            "plan_expires_at": "2027-01-12T07:00:00+00:00",
            "credits_balance": 600,
        }
        subj, plain, html_doc = build_billing_email(
            "paid",
            to_email="alice@harmony.vn",
            order=plan_order,
            wallet=plan_wallet,
            app_base_url="https://harmonyauralis.vn",
            support_email="support@harmonyauralis.vn",
        )
        self.assertIn("Thanh toán thành công", subj)
        self.assertIn("HA261213PRO01", subj)
        self.assertIn("<!DOCTYPE html>", html_doc)
        self.assertIn("HARMONY AURALIS", html_doc)
        self.assertIn("149.000đ", html_doc)
        self.assertIn("+500 credit", html_doc)
        self.assertIn("Quyền lợi gói Pro Studio đã mở khóa", html_doc)
        self.assertIn("https://harmonyauralis.vn/profile?tab=billing", html_doc)
        self.assertIn("149.000đ", plain)

        # Credit pack email explains credits never expire & current plan stays unchanged
        pack_order = {**plan_order, "order_code": "HA261213PK01", "title": "Gói nạp 400 Credit", "item_kind": "pack", "plan_grant": None, "credits_grant": 400, "amount_vnd": 119000}
        _, _, pack_html = build_billing_email("paid", to_email="alice@harmony.vn", order=pack_order, wallet={"plan": "free", "credits_balance": 500})
        self.assertIn("không bao giờ hết hạn", pack_html)
        self.assertIn("Miễn phí", pack_html)

        # Failed email escapes untrusted HTML and displays shortfall
        fail_subj, _, fail_html = build_billing_email(
            "failed",
            to_email="alice@harmony.vn",
            order=plan_order,
            paid_amount_vnd=50000,
            reason="Lỗi <script>alert(1)</script> từ ngân hàng",
        )
        self.assertIn("chưa thành công", fail_subj)
        self.assertIn("50.000đ", fail_html)
        self.assertNotIn("<script>", fail_html)
        self.assertIn("&lt;script&gt;", fail_html)

        # Cancelled, expired, and plan_expired templates render cleanly
        _, _, cancel_html = build_billing_email("cancelled", to_email="alice@harmony.vn", order=plan_order)
        self.assertIn("Đơn hàng đã hủy", cancel_html)

        _, _, exp_html = build_billing_email("expired", to_email="alice@harmony.vn", order={**plan_order, "expires_at": "2026-12-13T07:30:00+00:00"})
        self.assertIn("Đơn hàng đã hết hạn", exp_html)

        _, _, pexp_html = build_billing_email("plan_expired", to_email="alice@harmony.vn", wallet={"plan": "free", "credits_balance": 750}, old_plan="pro")
        self.assertIn("750 credit", pexp_html)
        self.assertIn("100%", pexp_html)

    def test_billing_email_triggers_on_all_lifecycle_events_without_duplicates(self) -> None:
        sent: list[tuple[str, str | None, dict]] = []

        def _capture(event: str, *, to_email: str | None, **kwargs):
            sent.append((event, to_email, kwargs))
            return True

        with patch("cover_studio.usage_store.send_billing_notification", side_effect=_capture):
            # 1. Paid order -> sends exactly 1 'paid' email; replay sends 0 duplicates
            ord1 = self.client.post("/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers).json()
            code1 = ord1["order_code"]
            self.assertEqual(self.client.post(f"/api/billing/orders/{code1}/simulate-paid", headers=self.alice_headers).status_code, 200)
            self.assertEqual(self.client.post(f"/api/billing/orders/{code1}/simulate-paid", headers=self.alice_headers).status_code, 200)
            self.assertEqual([e[0] for e in sent], ["paid"])
            self.assertEqual(sent[0][1], "alice@harmony.vn")

            # 2. Underpayment -> sends 'failed' email before rejecting with 400
            sent.clear()
            ord2 = self.client.post("/api/billing/orders", json={"sku": "pack_standard"}, headers=self.alice_headers).json()
            with self.assertRaises(Exception):
                self.app.state.usage.confirm_payment_order(ord2["order_code"], amount_vnd=50000, provider="sepay")
            self.assertEqual([e[0] for e in sent], ["failed"])
            self.assertEqual(sent[0][2]["paid_amount_vnd"], 50000)

            # 3. Cancel pending order -> sends 1 'cancelled' email; cancelling again sends 0 duplicates
            sent.clear()
            self.assertEqual(self.client.post(f"/api/billing/orders/{ord2['order_code']}/cancel", headers=self.alice_headers).status_code, 200)
            self.assertEqual(self.client.post(f"/api/billing/orders/{ord2['order_code']}/cancel", headers=self.alice_headers).status_code, 200)
            self.assertEqual([e[0] for e in sent], ["cancelled"])

            # 4. Expired pending order -> transitions & sends 1 'expired' email on first read, 0 on second read
            sent.clear()
            ord3 = self.client.post("/api/billing/orders", json={"sku": "pack_starter"}, headers=self.bob_headers).json()
            conn = sqlite3.connect(self.app.state.usage.db_path)
            try:
                with conn:
                    conn.execute(
                        "UPDATE payment_orders SET expires_at = ? WHERE order_code = ?",
                        ("2020-01-01T00:00:00+00:00", ord3["order_code"]),
                    )
            finally:
                conn.close()
            get1 = self.client.get(f"/api/billing/orders/{ord3['order_code']}?sync=false", headers=self.bob_headers)
            self.assertEqual(get1.json()["status"], "expired")
            get2 = self.client.get(f"/api/billing/orders/{ord3['order_code']}?sync=false", headers=self.bob_headers)
            self.assertEqual(get2.json()["status"], "expired")
            self.assertEqual([e[0] for e in sent], ["expired"])
            self.assertEqual(sent[0][1], "bob@harmony.vn")

            # 5. PayOS webhook failure code -> sends 'failed' email to order owner
            sent.clear()
            checksum = "payos-fail-mail-checksum"
            with patch.dict(
                os.environ,
                {
                    "PAYOS_CLIENT_ID": "cid",
                    "PAYOS_API_KEY": "akey",
                    "PAYOS_CHECKSUM_KEY": checksum,
                },
                clear=False,
            ):
                def _fake_payos(_cfg, **kwargs):
                    return {
                        "bin": "970418",
                        "accountNumber": "V3CAS12345",
                        "accountName": "HARMONY",
                        "amount": kwargs["amount_vnd"],
                        "description": kwargs["description"],
                        "orderCode": kwargs["payos_order_code"],
                        "paymentLinkId": "plink_fail",
                        "checkoutUrl": "https://pay.payos.vn/web/plink_fail",
                        "qrCode": "000201...",
                        "status": "PENDING",
                    }

                with patch("cover_studio.usage_store.create_payos_payment_link", side_effect=_fake_payos):
                    ord4 = self.client.post("/api/billing/orders", json={"sku": "pack_starter"}, headers=self.bob_headers).json()
                fail_data = {
                    "orderCode": ord4["payos_order_code"],
                    "amount": 49000,
                    "description": ord4["transfer_content"],
                    "code": "09",
                    "desc": "Giao dịch bị ngân hàng từ chối",
                }
                fail_wh = {
                    "code": "09",
                    "desc": "failed",
                    "success": False,
                    "data": fail_data,
                    "signature": sign_payos_data(fail_data, checksum),
                }
                wh_res = self.client.post("/api/billing/webhooks/payos", json=fail_wh)
                self.assertEqual(wh_res.status_code, 200)
                self.assertEqual([e[0] for e in sent], ["failed"])
                self.assertEqual(sent[0][1], "bob@harmony.vn")
                self.assertIn("từ chối", sent[0][2]["reason"])

            # 6. Expired subscription plan -> sends 1 'plan_expired' email on auto-downgrade
            sent.clear()
            conn = sqlite3.connect(self.app.state.usage.db_path)
            try:
                with conn:
                    conn.execute(
                        "UPDATE user_wallets SET plan_expires_at = ? WHERE user_id = ?",
                        ("2020-01-01T00:00:00+00:00", 501),
                    )
            finally:
                conn.close()
            self.client.get("/api/usage/me", headers=self.alice_headers)
            self.client.get("/api/usage/me", headers=self.alice_headers)
            self.assertEqual([e[0] for e in sent], ["plan_expired"])
            self.assertEqual(sent[0][1], "alice@harmony.vn")
            self.assertEqual(sent[0][2]["old_plan"], "pro")

    def test_billing_email_smtp_multipart_delivery_and_resilience(self) -> None:
        with patch.dict(
            os.environ,
            {
                "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                "EMAIL_HOST": "smtp.example.com",
                "EMAIL_PORT": "587",
                "EMAIL_HOST_USER": "billing@harmonyauralis.vn",
                "EMAIL_HOST_PASSWORD": "test-app-password",
                "EMAIL_USE_TLS": "True",
                "DEFAULT_FROM_EMAIL": "billing@harmonyauralis.vn",
                "APP_BASE_URL": "https://harmonyauralis.vn",
            },
            clear=False,
        ):
            with patch("cover_studio.billing_mailer.smtplib.SMTP") as mock_smtp_cls:
                smtp_inst = mock_smtp_cls.return_value.__enter__.return_value
                ok = send_billing_notification(
                    "paid",
                    to_email="customer@example.com",
                    order={
                        "order_code": "HA261213SMTP1",
                        "title": "Gói Pro Studio (1 tháng)",
                        "item_kind": "plan",
                        "plan_grant": "pro",
                        "credits_grant": 500,
                        "amount_vnd": 149000,
                        "provider": "payos",
                    },
                    wallet={"plan": "pro", "credits_balance": 600},
                    async_send=False,
                )
                self.assertTrue(ok)
                mock_smtp_cls.assert_called_once_with("smtp.example.com", 587, timeout=15)
                smtp_inst.starttls.assert_called_once()
                smtp_inst.login.assert_called_once_with("billing@harmonyauralis.vn", "test-app-password")
                smtp_inst.send_message.assert_called_once()
                sent_msg = smtp_inst.send_message.call_args[0][0]
                self.assertEqual(sent_msg["To"], "customer@example.com")
                self.assertIn("Harmony Auralis", sent_msg["From"])
                self.assertTrue(sent_msg.is_multipart())
                content_types = [part.get_content_type() for part in sent_msg.walk()]
                self.assertIn("text/plain", content_types)
                self.assertIn("text/html", content_types)

            # Network failure during SMTP send is swallowed cleanly and never breaks billing
            with patch("cover_studio.billing_mailer.smtplib.SMTP", side_effect=OSError("SMTP unreachable")):
                ok2 = send_billing_notification(
                    "failed",
                    to_email="customer@example.com",
                    order={"order_code": "HA261213SMTP2", "title": "Test", "amount_vnd": 49000},
                    reason="Bank timeout",
                    async_send=False,
                )
                self.assertTrue(ok2)

    def test_refund_workflow_user_request_admin_approve_plan_rollback_and_emails(self) -> None:
        sent: list[tuple[str, str | None, dict]] = []

        def _capture(event: str, *, to_email: str | None, **kwargs):
            sent.append((event, to_email, kwargs))
            return True

        with patch("cover_studio.usage_store.send_billing_notification", side_effect=_capture):
            # Alice subscribes Pro Monthly (149,000đ, +500 cr -> 600 cr, plan=pro)
            settled = self._buy_sandbox("pro_monthly", self.alice_headers)
            code = settled["order"]["order_code"]
            sent.clear()

            # Bob cannot request refund for Alice's order (403)
            bob_try = self.client.post(
                f"/api/billing/orders/{code}/refund-request",
                json={
                    "reason": "Nhầm tài khoản",
                    "bank_name": "BIDV",
                    "bank_account_no": "12345678",
                    "bank_account_name": "BOB",
                },
                headers=self.bob_headers,
            )
            self.assertEqual(bob_try.status_code, 403)

            # Alice submits valid refund request -> 200 + sends 'refund_requested' email
            req_res = self.client.post(
                f"/api/billing/orders/{code}/refund-request",
                json={
                    "reason": "Nạp nhầm gói Pro thay vì nạp lẻ",
                    "bank_name": "BIDV",
                    "bank_account_no": "8869273812",
                    "bank_account_name": "NGUYEN THI ALICE",
                },
                headers=self.alice_headers,
            )
            self.assertEqual(req_res.status_code, 200, req_res.text)
            ref_id = req_res.json()["id"]
            self.assertEqual(req_res.json()["status"], "pending")
            self.assertTrue(req_res.json()["can_full_reclaim"])
            self.assertEqual([e[0] for e in sent], ["refund_requested"])
            self.assertEqual(sent[0][1], "alice@harmony.vn")

            # Duplicate pending refund request is blocked (409)
            dup_res = self.client.post(
                f"/api/billing/orders/{code}/refund-request",
                json={
                    "reason": "Gửi lại lần 2",
                    "bank_name": "BIDV",
                    "bank_account_no": "8869273812",
                    "bank_account_name": "NGUYEN THI ALICE",
                },
                headers=self.alice_headers,
            )
            self.assertEqual(dup_res.status_code, 409)

            # Regular user cannot access admin refund endpoints (403)
            self.assertEqual(self.client.get("/api/admin/refunds", headers=self.alice_headers).status_code, 403)
            self.assertEqual(
                self.client.post(f"/api/admin/refunds/{ref_id}/approve", json={}, headers=self.alice_headers).status_code,
                403,
            )

            # Admin reviews & approves refund -> order refunded, -200 cr, plan reverts to free, sends 'refund_approved' email
            sent.clear()
            app_res = self.client.post(
                f"/api/admin/refunds/{ref_id}/approve",
                json={"admin_note": "Đã chuyển hoàn qua BIDV", "refund_tx_ref": "FT261213REF01"},
                headers=self.admin_headers,
            )
            self.assertEqual(app_res.status_code, 200, app_res.text)
            body = app_res.json()
            self.assertEqual(body["order"]["status"], "refunded")
            self.assertEqual(body["wallet"]["credits_balance"], 10)
            self.assertEqual(body["wallet"]["plan"], "free")
            self.assertIsNone(body["wallet"]["plan_expires_at"])
            self.assertEqual(body["refund"]["status"], "approved")
            self.assertEqual(body["refund"]["credits_reclaimed"], 200)
            self.assertEqual(body["refund"]["plan_reverted_to"], "free")
            self.assertEqual(body["transaction"]["tx_type"], "order_refund")
            self.assertEqual(body["transaction"]["credits_delta"], -200)
            self.assertEqual([e[0] for e in sent], ["refund_approved"])
            self.assertEqual(sent[0][1], "alice@harmony.vn")

            # Revenue summary excludes refunded order and tracks refunded stats accurately
            admin_stats = self.client.get("/api/admin/usage", headers=self.admin_headers).json()
            rev = admin_stats["revenue_summary"]
            self.assertEqual(rev["paid_orders"], 0)
            self.assertEqual(rev["refunded_orders"], 1)
            self.assertEqual(rev["total_revenue_vnd"], 0)
            self.assertEqual(rev["total_refunded_vnd"], 149000)
            self.assertEqual(rev["pending_refunds"], 0)

            # Re-approving an already approved refund returns 409
            self.assertEqual(
                self.client.post(f"/api/admin/refunds/{ref_id}/approve", json={}, headers=self.admin_headers).status_code,
                409,
            )

    def test_refund_double_renewal_shortens_expiry_and_insufficient_credits_guard_reject(self) -> None:
        sent: list[tuple[str, str | None, dict]] = []

        def _capture(event: str, *, to_email: str | None, **kwargs):
            sent.append((event, to_email, kwargs))
            return True

        with patch("cover_studio.usage_store.send_billing_notification", side_effect=_capture):
            # 1. Alice opens two pending pro_monthly checkouts before paying (double-tab race) and settles both
            o1 = self.client.post("/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers).json()
            o2 = self.client.post("/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers).json()
            s1 = self.client.post(
                f"/api/billing/orders/{o1['order_code']}/simulate-paid", headers=self.alice_headers
            ).json()
            s2 = self.client.post(
                f"/api/billing/orders/{o2['order_code']}/simulate-paid", headers=self.alice_headers
            ).json()
            exp_before = datetime.fromisoformat(s2["wallet"]["plan_expires_at"])
            sent.clear()

            # Direct Admin refund on duplicate 2nd order shortens expiry by 30d while keeping Pro active!
            dir_res = self.client.post(
                f"/api/admin/orders/{s2['order']['order_code']}/refund",
                json={"admin_note": "Hoàn tiền đơn gia hạn trùng", "refund_tx_ref": "FT261213DUP02"},
                headers=self.admin_headers,
            )
            self.assertEqual(dir_res.status_code, 200, dir_res.text)
            w_after = dir_res.json()["wallet"]
            self.assertEqual(w_after["plan"], "pro")
            self.assertEqual(w_after["credits_balance"], 210)
            exp_after = datetime.fromisoformat(w_after["plan_expires_at"])
            self.assertAlmostEqual((exp_before - exp_after).total_seconds(), 30 * 86400, delta=60)
            self.assertEqual([e[0] for e in sent], ["refund_approved"])

            # 2. Bob buys pack_starter (+50 cr -> 60 cr), spends 40 cr (leaves 20 cr < 50 cr)
            bob_s = self._buy_sandbox("pack_starter", self.bob_headers)
            bob_code = bob_s["order"]["order_code"]
            self.app.state.usage.topup_wallet(502, add_credits=-40, email="bob@harmony.vn")
            sent.clear()

            req = self.client.post(
                f"/api/billing/orders/{bob_code}/refund-request",
                json={
                    "reason": "Đổi ý muốn hoàn lại tiền",
                    "bank_name": "MBBank",
                    "bank_account_no": "0999888777",
                    "bank_account_name": "TRAN VAN BOB",
                },
                headers=self.bob_headers,
            )
            self.assertEqual(req.status_code, 200)
            bob_ref_id = req.json()["id"]
            self.assertFalse(req.json()["can_full_reclaim"])
            self.assertEqual(req.json()["shortfall_credits"], 30)

            # Admin cannot accidentally approve without force flag (409)
            blocked = self.client.post(
                f"/api/admin/refunds/{bob_ref_id}/approve",
                json={"admin_note": "Test"},
                headers=self.admin_headers,
            )
            self.assertEqual(blocked.status_code, 409)

            # Admin rejects refund -> sends 'refund_rejected' email, wallet & order untouched
            sent.clear()
            rej = self.client.post(
                f"/api/admin/refunds/{bob_ref_id}/reject",
                json={"admin_note": "Bạn đã dùng quá số credit của đơn hàng"},
                headers=self.admin_headers,
            )
            self.assertEqual(rej.status_code, 200, rej.text)
            self.assertEqual(rej.json()["status"], "rejected")
            self.assertEqual([e[0] for e in sent], ["refund_rejected"])
            self.assertEqual(sent[0][1], "bob@harmony.vn")

            # Admin CAN force-refund directly if overriding -> reclaims remaining 20 cr down to 0
            sent.clear()
            forced = self.client.post(
                f"/api/admin/orders/{bob_code}/refund",
                json={"admin_note": "Hỗ trợ đặc biệt", "force_if_insufficient_credits": True},
                headers=self.admin_headers,
            )
            self.assertEqual(forced.status_code, 200, forced.text)
            self.assertEqual(forced.json()["refund"]["credits_reclaimed"], 20)
            self.assertEqual(forced.json()["wallet"]["credits_balance"], 0)
            self.assertEqual([e[0] for e in sent], ["refund_approved"])

            # Verify rich HTML rendering for all 3 refund email templates
            sample_ord = s1["order"]
            sample_ref = {
                "order_code": sample_ord["order_code"],
                "order_title": sample_ord["title"],
                "amount_vnd": 149000,
                "credits_grant": 500,
                "credits_reclaimed": 500,
                "reason": "Nạp nhầm <script>x</script>",
                "bank_name": "BIDV",
                "bank_account_no": "8869273812",
                "bank_account_name": "NGUYEN ALICE",
                "refund_tx_ref": "FT261213REF99",
                "admin_note": "Đã chuyển hoàn đầy đủ",
                "plan_reverted_to": "free",
            }
            _, _, h_req = build_billing_email("refund_requested", to_email="alice@harmony.vn", order=sample_ord, refund=sample_ref)
            self.assertIn("Đã tiếp nhận yêu cầu hoàn tiền", h_req)
            self.assertNotIn("<script>", h_req)
            self.assertIn("8869273812", h_req)

            _, _, h_app = build_billing_email("refund_approved", to_email="alice@harmony.vn", order=sample_ord, wallet={"credits_balance": 100}, refund=sample_ref)
            self.assertIn("Đã hoàn tiền thành công", h_app)
            self.assertIn("FT261213REF99", h_app)
            self.assertIn("149.000đ", h_app)

            _, _, h_rej = build_billing_email("refund_rejected", to_email="alice@harmony.vn", order=sample_ord, wallet={"credits_balance": 50}, refund=sample_ref)
            self.assertIn("Yêu cầu hoàn tiền chưa được duyệt", h_rej)


    def test_active_paid_plan_blocks_duplicate_or_downgrade_checkout(self) -> None:
        # Prepare a stale pending pro_monthly order while Alice is still free
        stale_pro = self.client.post(
            "/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers
        )
        self.assertEqual(stale_pro.status_code, 200)
        stale_pro_code = stale_pro.json()["order_code"]

        # 1. Alice subscribes to Pro Studio -> active 'pro'
        self._buy_sandbox("pro_monthly", self.alice_headers)

        # Duplicate Pro checkouts (monthly & yearly) are blocked with 409
        for sku in ("pro_monthly", "pro_yearly"):
            dup = self.client.post("/api/billing/orders", json={"sku": sku}, headers=self.alice_headers)
            self.assertEqual(dup.status_code, 409, f"Expected 409 for {sku}, got {dup.status_code}")
            self.assertIn("gói Pro Studio", dup.json()["detail"])

        # One-time credit top-up packs remain allowed while on Pro
        pack_ok = self.client.post("/api/billing/orders", json={"sku": "pack_starter"}, headers=self.alice_headers)
        self.assertEqual(pack_ok.status_code, 200)

        # Upgrading from Pro -> Academy is allowed
        self._buy_sandbox("academy_monthly", self.alice_headers)

        # 2. Active Academy user cannot re-subscribe Academy OR downgrade to Pro
        for sku in ("academy_monthly", "academy_yearly", "pro_monthly", "pro_yearly"):
            blocked = self.client.post("/api/billing/orders", json={"sku": sku}, headers=self.alice_headers)
            self.assertEqual(blocked.status_code, 409, f"Expected 409 for {sku}, got {blocked.status_code}")
            self.assertIn("gói Học viện", blocked.json()["detail"])

        # One-time credit packs still work on Academy
        pack_acad = self.client.post("/api/billing/orders", json={"sku": "pack_standard"}, headers=self.alice_headers)
        self.assertEqual(pack_acad.status_code, 200)

        # 3. If an old pending Pro order settles after upgrading to Academy, plan stays Academy (no downgrade)
        settled_stale = self.client.post(
            f"/api/billing/orders/{stale_pro_code}/simulate-paid", headers=self.alice_headers
        )
        self.assertEqual(settled_stale.status_code, 200)
        self.assertEqual(settled_stale.json()["wallet"]["plan"], "academy")
        self.assertEqual(settled_stale.json()["wallet"]["credits_balance"], 1610)  # 10 + 200 + 1200 + 200

        # 4. Once Academy expires, user automatically downgrades to free and can subscribe again
        conn = sqlite3.connect(self.app.state.usage.db_path)
        try:
            with conn:
                conn.execute(
                    "UPDATE user_wallets SET plan_expires_at = ? WHERE user_id = ?",
                    ("2020-01-01T00:00:00+00:00", 501),
                )
        finally:
            conn.close()
        resub_ok = self.client.post("/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers)
        self.assertEqual(resub_ok.status_code, 200)

    def test_payos_auto_reconcile_and_admin_sync_recovers_paid_even_after_local_expiry(self) -> None:
        with patch.dict(
            os.environ,
            {
                "PAYOS_CLIENT_ID": "cid-rec",
                "PAYOS_API_KEY": "akey-rec",
                "PAYOS_CHECKSUM_KEY": "checksum-rec-2026",
                "PAYMENT_SANDBOX_ENABLED": "false",
            },
            clear=False,
        ):
            def _fake_create(_cfg, **kwargs):
                return {
                    "bin": "970418",
                    "accountNumber": "8869273012",
                    "accountName": "HARMONY",
                    "amount": kwargs["amount_vnd"],
                    "description": f"CS {kwargs['description']}",
                    "orderCode": kwargs["payos_order_code"],
                    "paymentLinkId": f"plink_{kwargs['payos_order_code']}",
                    "checkoutUrl": f"https://pay.payos.vn/web/{kwargs['payos_order_code']}",
                    "qrCode": "000201...",
                    "status": "PENDING",
                }

            with patch("cover_studio.usage_store.create_payos_payment_link", side_effect=_fake_create):
                ord_alice = self.client.post(
                    "/api/billing/orders", json={"sku": "pro_monthly"}, headers=self.alice_headers
                ).json()
                ord_bob_paid = self.client.post(
                    "/api/billing/orders", json={"sku": "pack_starter"}, headers=self.bob_headers
                ).json()
                ord_bob_exp = self.client.post(
                    "/api/billing/orders", json={"sku": "pack_standard"}, headers=self.bob_headers
                ).json()

            # Simulate: Alice's pending order passed local expires_at (30m) BEFORE sync,
            # AND Bob's paid order was already mistakenly marked 'expired' locally!
            conn = sqlite3.connect(self.app.state.usage.db_path)
            try:
                with conn:
                    conn.execute(
                        "UPDATE payment_orders SET expires_at = ? WHERE order_code = ?",
                        ("2020-01-01T00:00:00+00:00", ord_alice["order_code"]),
                    )
                    conn.execute(
                        "UPDATE payment_orders SET status = 'expired' WHERE order_code = ?",
                        (ord_bob_paid["order_code"],),
                    )
            finally:
                conn.close()

            # Non-admin users are rejected with 403 on admin PayOS sync endpoints
            self.assertEqual(
                self.client.post("/api/admin/orders/sync-payos", headers=self.alice_headers).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    f"/api/admin/orders/{ord_alice['order_code']}/sync-payos", headers=self.alice_headers
                ).status_code,
                403,
            )

            payos_states = {
                int(ord_alice["payos_order_code"]): {
                    "id": "payos-tx-alice",
                    "status": "PAID",
                    "amountPaid": 149000,
                    "transactions": [{"reference": "REF-ALICE-001"}],
                },
                int(ord_bob_paid["payos_order_code"]): {
                    "id": "payos-tx-bob",
                    "status": "PAID",
                    "amountPaid": 49000,
                    "transactions": [{"reference": "REF-BOB-002"}],
                },
                int(ord_bob_exp["payos_order_code"]): {
                    "id": "payos-tx-bob-exp",
                    "status": "EXPIRED",
                    "amountPaid": 0,
                    "transactions": [],
                },
            }

            with patch(
                "cover_studio.usage_store.get_payos_payment_link",
                side_effect=lambda _cfg, code: payos_states.get(int(code)),
            ):
                # Admin sync-all reconciles pending AND recently expired PayOS orders in one shot
                res = self.client.post("/api/admin/orders/sync-payos", headers=self.admin_headers)
                self.assertEqual(res.status_code, 200, res.text)
                body = res.json()
                self.assertTrue(body["payos_configured"])
                self.assertEqual(body["checked"], 3)
                self.assertEqual(body["paid"], 2)
                self.assertEqual(body["expired"], 1)

            # Verify Alice received Pro Studio + 200 cr even though expires_at had passed locally!
            me_alice = self.client.get("/api/usage/me", headers=self.alice_headers).json()
            self.assertEqual(me_alice["wallet"]["plan"], "pro")
            self.assertEqual(me_alice["wallet"]["credits_balance"], 210)

            # Verify Bob's previously-expired order recovered cleanly (+50 cr -> 60 cr)
            me_bob = self.client.get("/api/usage/me", headers=self.bob_headers).json()
            self.assertEqual(me_bob["wallet"]["credits_balance"], 60)

            # Verify Bob's unpaid order became expired
            bob_exp_ord = self.client.get(
                f"/api/billing/orders/{ord_bob_exp['order_code']}?sync=false", headers=self.bob_headers
            ).json()
            self.assertEqual(bob_exp_ord["status"], "expired")


if __name__ == "__main__":
    unittest.main()


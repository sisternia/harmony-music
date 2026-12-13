"""Unit tests for P1-05 Beta telemetry & SUS/NPS/WTP exporter script."""

from __future__ import annotations

import csv
import importlib.util
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cover_studio.auth_guard import AuthUser
from cover_studio.usage_store import UsageStore


def _load_exporter_module():
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "export_beta_metrics.py"
    spec = importlib.util.spec_from_file_location("export_beta_metrics", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BetaMetricsExporterTests(unittest.TestCase):
    def test_sus_score_formula_and_grades(self) -> None:
        mod = _load_exporter_module()
        self.assertEqual(mod.compute_sus_score([5, 1, 5, 1, 5, 1, 5, 1, 5, 1]), 100.0)
        self.assertEqual(mod.compute_sus_score([1, 5, 1, 5, 1, 5, 1, 5, 1, 5]), 0.0)
        self.assertEqual(mod.compute_sus_score([3, 3, 3, 3, 3, 3, 3, 3, 3, 3]), 50.0)
        self.assertIn("Xuất sắc", mod.sus_grade(85.0))
        self.assertIn("Tốt", mod.sus_grade(72.5))

    def test_build_report_aggregates_real_schema_survey_and_anonymizes_emails(self) -> None:
        mod = _load_exporter_module()
        env_sandbox = {
            "PAYOS_CLIENT_ID": "",
            "PAYOS_API_KEY": "",
            "PAYOS_CHECKSUM_KEY": "",
            "VIETQR_BANK_ID": "",
            "VIETQR_ACCOUNT_NO": "",
            "PAYMENT_WEBHOOK_SECRET": "",
            "PAYMENT_SANDBOX_ENABLED": "true",
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict("os.environ", env_sandbox, clear=False),
            patch("cover_studio.usage_store.read_billing_env", side_effect=lambda k, d="": env_sandbox.get(k, d)),
            patch("cover_studio.usage_store.send_billing_notification"),
        ):
            root = Path(tmp)
            store = UsageStore(root)
            user = AuthUser(user_id=101, email="secret.tester@example.com", role="USER")

            # Record a paid order + completed GPU job + practice session + public share
            order = store.create_payment_order(user, "pro_monthly")
            store.confirm_payment_order(
                order["order_code"],
                amount_vnd=149_000,
                provider_tx_id="PAYOS_BETA_1",
                provider="sandbox",
            )

            store.reserve_credits(
                job_id="job-beta-1",
                user=user,
                job_kind="transcribe",
                project_id="proj-1",
                compute_backend="modal-l4",
                audio_duration_sec=210.0,
            )
            store.mark_finished(
                job_id="job-beta-1",
                status="done",
                duration_sec=40.0,
                compute_backend="modal-l4",
            )

            store.record_practice_session(
                user=user,
                project_id="proj-1",
                take_id="take-1",
                song_title="Canon in D",
                mode="wait",
                practice_hand="both",
                speed=1.0,
                score_total=88,
                pitch_accuracy=91.0,
                timing_accuracy=85.0,
                avg_timing_ms=34.0,
                hits=100,
                misses=8,
                extra_notes=2,
                max_streak=24,
                duration_sec=120.0,
            )
            share = store.create_or_get_share(
                project_id="proj-1",
                take_id="take-1",
                user=user,
                title="Canon in D",
                difficulty_level="beginner",
                hand_size="small",
            )
            store.get_share(share["token"], increment_views=True)

            # Real Django accounts sqlite schema (`account` + `verify_account`)
            acct_db = root / "accounts.sqlite3"
            conn = sqlite3.connect(str(acct_db))
            try:
                with conn:
                    conn.execute("CREATE TABLE account (user_id INTEGER PRIMARY KEY, email TEXT)")
                    conn.execute(
                        "CREATE TABLE verify_account (verify_id INTEGER PRIMARY KEY, user_id INTEGER, verify_status TEXT)"
                    )
                    conn.execute(
                        "INSERT INTO account VALUES (101, 'secret.tester@example.com'), (102, 'pending@example.com')"
                    )
                    conn.execute(
                        "INSERT INTO verify_account VALUES (1, 101, 'VERIFIED'), (2, 102, 'UNVERIFIED')"
                    )
            finally:
                conn.close()

            # Realistic 4-respondent Beta survey CSV
            survey_csv = root / "survey.csv"
            headers = [
                "segment",
                "tasks_completed",
                *(f"sus_{i}" for i in range(1, 11)),
                "nps",
                "wtp_choice",
                "wtp_max_vnd",
            ]
            with survey_csv.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(headers)
                writer.writerow(["Tự học Piano", 5, 5, 1, 5, 1, 5, 1, 5, 1, 5, 1, 10, "Gói Pro 149.000 đ/tháng", 150000])
                writer.writerow(["Tự học Piano", 5, 4, 2, 4, 2, 4, 2, 4, 2, 4, 2, 9, "Nạp lẻ 49.000 đ", 50000])
                writer.writerow(["Ca sĩ Cover", 4, 4, 2, 4, 2, 4, 2, 4, 2, 4, 2, 8, "Nạp lẻ 49.000 đ", 100000])
                writer.writerow(["Giảng viên", 5, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 6, "Chỉ dùng bản Miễn phí", 0])

            payload, markdown = mod.build_report(
                usage_db=store.db_path,
                accounts_db=acct_db,
                survey_csv=survey_csv,
            )

            self.assertEqual(payload["accounts"]["total_accounts"], 2)
            self.assertEqual(payload["accounts"]["verified_accounts"], 1)
            self.assertEqual(payload["usage"]["jobs"]["done"], 1)
            self.assertEqual(payload["usage"]["practice"]["total_sessions"], 1)
            self.assertEqual(payload["usage"]["practice"]["avg_score"], 88.0)
            self.assertEqual(payload["usage"]["shares"]["total_views"], 1)
            self.assertEqual(payload["usage"]["billing"]["net_revenue_vnd"], 149_000)
            self.assertGreater(payload["usage"]["billing"]["gross_margin_pct"], 95.0)

            # SUS: (100 + 75 + 75 + 50) / 4 = 75.0
            self.assertEqual(payload["survey"]["sus"]["avg"], 75.0)
            # NPS: 2 promoters (50%) - 1 detractor (25%) = 25.0
            self.assertEqual(payload["survey"]["nps"]["score"], 25.0)
            # WTP: 3 / 4 = 75.0%
            self.assertEqual(payload["survey"]["wtp"]["willing_to_pay_pct"], 75.0)

            # Strict privacy guarantee: no email leaks into report!
            self.assertNotIn("secret.tester@example.com", markdown)
            self.assertIn("75.0%", markdown)


if __name__ == "__main__":
    unittest.main()

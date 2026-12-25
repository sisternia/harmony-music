"""Tests for P2-03: Structured JSON logging, request tracing, GPU anomaly detection, alerts & Prometheus /metrics."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from cover_studio.app import create_app
from cover_studio.auth_guard import AuthUser, encode_hs256_jwt
from cover_studio.engine import Engine
from cover_studio.jobs import Job
from cover_studio.observability import (
    AlertWebhookDispatcher,
    ObservabilityMonitor,
    StructuredJsonFormatter,
    bind_trace_context,
    redact_sensitive,
)
from cover_studio.usage_store import UsageStore


def _dummy_engine() -> Engine:
    return Engine([], "cpu", None, None, None, [])


class ObservabilityAndMonitoringTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._env_backup = dict(os.environ)
        os.environ["ENVIRONMENT"] = "development"
        os.environ["SECRET_KEY"] = "test-observability-secret-key-2026-strong"
        os.environ["COVER_STUDIO_REQUIRE_AUTH"] = "True"
        os.environ["COVER_STUDIO_RATE_LIMIT_ENABLED"] = "False"
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("REDIS_URL", None)
        os.environ.pop("SENTRY_DSN", None)
        os.environ.pop("ALERT_WEBHOOK_URL", None)
        os.environ.pop("METRICS_TOKEN", None)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env_backup)
        self._tmp.cleanup()

    def _admin_headers(self) -> dict[str, str]:
        tok = encode_hs256_jwt(
            {
                "token_type": "access",
                "exp": int(time.time()) + 3600,
                "user_id": 1,
                "email": "admin@harmony-auralis.site",
                "role": "ADMIN",
            },
            secret=os.environ["SECRET_KEY"],
        )
        return {"Authorization": f"Bearer {tok}"}

    def _user_headers(self) -> dict[str, str]:
        tok = encode_hs256_jwt(
            {
                "token_type": "access",
                "exp": int(time.time()) + 3600,
                "user_id": 42,
                "email": "member@example.com",
                "role": "USER",
            },
            secret=os.environ["SECRET_KEY"],
        )
        return {"Authorization": f"Bearer {tok}"}

    def test_structured_json_formatter_enriches_trace_and_redacts_secrets(self) -> None:
        formatter = StructuredJsonFormatter(service="cover-studio", environment="production")
        logger = logging.getLogger("test.structured")

        with bind_trace_context(request_id="req-abc123", user_id=99, job_id="job-xyz", worker_id="w-1"):
            record = logger.makeRecord(
                logger.name,
                logging.INFO,
                __file__,
                10,
                "Processed request",
                (),
                None,
                extra={
                    "event": "http.request",
                    "authorization": "Bearer super-secret-jwt",
                    "payload": {
                        "api_key": "sk-live-secret",
                        "password": "MyPassword@1",
                        "safe_field": "piano-v2",
                    },
                },
            )
            raw = formatter.format(record)

        parsed = json.loads(raw)
        self.assertEqual(parsed["service"], "cover-studio")
        self.assertEqual(parsed["environment"], "production")
        self.assertEqual(parsed["request_id"], "req-abc123")
        self.assertEqual(parsed["user_id"], 99)
        self.assertEqual(parsed["job_id"], "job-xyz")
        self.assertEqual(parsed["worker_id"], "w-1")
        self.assertEqual(parsed["authorization"], "[REDACTED]")
        self.assertEqual(parsed["payload"]["api_key"], "[REDACTED]")
        self.assertEqual(parsed["payload"]["password"], "[REDACTED]")
        self.assertEqual(parsed["payload"]["safe_field"], "piano-v2")
        self.assertEqual(redact_sensitive({"checksum_key": "abc"})["checksum_key"], "[REDACTED]")

    def test_http_request_tracing_headers_and_unhandled_500_capture(self) -> None:
        app = create_app(self.root, _dummy_engine())

        with TestClient(app, raise_server_exceptions=False) as client:
            # 1. Valid client-supplied X-Request-ID is echoed cleanly
            res = client.get("/healthz", headers={"X-Request-ID": "trace-demo-001"})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers.get("X-Request-ID"), "trace-demo-001")
            self.assertIn("X-Response-Time-Ms", res.headers)
            body = res.json()
            self.assertIn("observability", body)
            self.assertIn("log_format", body["observability"])

            # 2. Unsafe X-Request-ID is replaced with a clean generated req-... ID
            bad = client.get("/healthz", headers={"X-Request-ID": "bad id\r\n<script>"})
            self.assertEqual(bad.status_code, 200)
            self.assertTrue((bad.headers.get("X-Request-ID") or "").startswith("req-"))

            # 3. Unhandled route exception returns safe JSON 500 + records critical alert in DB
            with mock.patch.object(
                app.state.usage,
                "get_server_status",
                side_effect=RuntimeError("Synthetic database timeout secret=do-not-leak"),
            ):
                boom = client.get("/api/system/status", headers={"X-Request-ID": "trace-boom-500"})
            self.assertEqual(boom.status_code, 500)
            self.assertEqual(boom.headers.get("X-Request-ID"), "trace-boom-500")
            boom_body = boom.json()
            self.assertEqual(boom_body["request_id"], "trace-boom-500")
            self.assertNotIn("do-not-leak", boom_body["detail"])

            mon = client.get("/api/admin/monitoring", headers=self._admin_headers())
            self.assertEqual(mon.status_code, 200)
            mon_data = mon.json()
            self.assertGreaterEqual(mon_data["http"]["status_5xx"], 1)
            self.assertTrue(
                any(a["category"] == "http_5xx" and a["request_id"] == "trace-boom-500" for a in mon_data["alerts"])
            )

    def test_gpu_slow_sla_adaptive_spike_error_spike_and_webhook_cooldown(self) -> None:
        store = UsageStore(self.root)
        user = AuthUser(user_id=7, email="pianist@example.com", role="USER")
        store.topup_wallet(user.user_id, add_credits=20, email=user.email)
        sent_webhooks: list[tuple[str, dict]] = []

        dispatcher = AlertWebhookDispatcher(
            webhook_url="https://discord.com/api/webhooks/123456/test-hook",
            cooldown_sec=300.0,
            sender=lambda url, payload: sent_webhooks.append((url, payload)),
        )
        monitor = ObservabilityMonitor(usage_store=store, webhook=dispatcher, service="cover-studio")

        # Seed 5 normal baseline "generate" runs (~10s each) in usage_store
        for idx in range(5):
            jid = f"base-{idx}"
            store.reserve_credits(
                job_id=jid,
                user=user,
                job_kind="generate",
                project_id="proj-1",
                compute_backend="modal-l4",
                count=1,
            )
            store.mark_finished(
                job_id=jid,
                status="done",
                duration_sec=10.0,
                compute_backend="modal-l4",
            )

        # 1. Adaptive anomaly: 35s is below static 150s SLA, but 3.5x (> 2.5x) the 10s rolling baseline!
        store.reserve_credits(
            job_id="spike-1",
            user=user,
            job_kind="generate",
            project_id="proj-1",
            compute_backend="modal-l4",
            count=1,
        )
        store.mark_finished(job_id="spike-1", status="done", duration_sec=35.0, compute_backend="modal-l4")
        alerts = monitor.record_job_result(
            job_id="spike-1",
            job_kind="generate",
            status="done",
            duration_sec=35.0,
            compute_backend="modal-l4",
            owner_id=user.user_id,
        )
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["category"], "gpu_slow")
        self.assertEqual(len(sent_webhooks), 1)
        self.assertIn("embeds", sent_webhooks[0][1])  # Discord embed format

        # 2. Second immediate slow anomaly on same kind/backend records alert in DB but respects webhook cooldown
        alerts_2 = monitor.record_job_result(
            job_id="spike-2",
            job_kind="generate",
            status="done",
            duration_sec=40.0,
            compute_backend="modal-l4",
            owner_id=user.user_id,
        )
        self.assertEqual(len(alerts_2), 1)
        self.assertEqual(len(sent_webhooks), 1)  # deduplicated by cooldown!

        # 3. Audio-scaled static SLA breach (transcribe of 60s track has SLA 180s; 220s breaches SLA)
        sla_alerts = monitor.record_job_result(
            job_id="slow-transcribe",
            job_kind="transcribe",
            status="done",
            duration_sec=220.0,
            compute_backend="modal-l4",
            audio_duration_sec=60.0,
        )
        self.assertEqual(len(sla_alerts), 1)
        self.assertEqual(sla_alerts[0]["category"], "gpu_slow")
        self.assertEqual(sla_alerts[0]["expected_max_sec"], 180.0)

        # 4. 3 consecutive job failures trigger critical gpu_error_spike
        spike_seen = False
        for i in range(3):
            err_alerts = monitor.record_job_result(
                job_id=f"fail-{i}",
                job_kind="transcribe",
                status="error",
                duration_sec=8.0,
                compute_backend="modal-l4",
                error="CUDA out of memory",
            )
            if any(a["category"] == "gpu_error_spike" and a["severity"] == "critical" for a in err_alerts):
                spike_seen = True
        self.assertTrue(spike_seen)

        # 5. Stalled active job detection
        stalled_job = Job("stall-01", "score", "proj-1", ["t1"], compute_backend="modal-l4")
        stalled_job.state = "running"
        stalled_job._started_mono = time.monotonic() - 200.0  # > 120s score SLA
        stalled = monitor.check_active_jobs_for_stalls([stalled_job])
        self.assertEqual(len(stalled), 1)
        self.assertEqual(stalled[0]["job_id"], "stall-01")
        store.close()

    def test_admin_monitoring_ack_test_alert_and_prometheus_metrics_auth(self) -> None:
        os.environ["METRICS_TOKEN"] = "prom-scrape-secret-999"
        app = create_app(self.root, _dummy_engine())

        with TestClient(app) as client:
            # Non-admin & unauthenticated cannot scrape /metrics or access /api/admin/monitoring
            self.assertEqual(client.get("/metrics").status_code, 401)
            self.assertEqual(client.get("/metrics", headers=self._user_headers()).status_code, 403)
            self.assertEqual(client.get("/api/admin/monitoring", headers=self._user_headers()).status_code, 403)

            # Prometheus scraper with METRICS_TOKEN succeeds
            prom = client.get("/metrics", headers={"Authorization": "Bearer prom-scrape-secret-999"})
            self.assertEqual(prom.status_code, 200)
            self.assertIn("harmony_uptime_seconds", prom.text)
            self.assertIn("harmony_http_requests_total", prom.text)
            self.assertIn("harmony_gpu_anomalies_total", prom.text)

            # Admin can also scrape /metrics directly
            prom_admin = client.get("/metrics", headers=self._admin_headers())
            self.assertEqual(prom_admin.status_code, 200)

            # Admin triggers synthetic test alert
            t1 = client.post("/api/admin/monitoring/test-alert", headers=self._admin_headers())
            self.assertEqual(t1.status_code, 200)
            alert_id = t1.json()["id"]
            self.assertEqual(t1.json()["category"], "test")
            self.assertFalse(t1.json()["acknowledged"])

            # Snapshot shows 1 unacknowledged alert
            snap1 = client.get("/api/admin/monitoring", headers=self._admin_headers()).json()
            self.assertEqual(snap1["alerts_summary"]["unacknowledged_total"], 1)

            # Acknowledge single alert
            ack1 = client.post(
                f"/api/admin/monitoring/alerts/{alert_id}/ack",
                headers=self._admin_headers(),
            )
            self.assertEqual(ack1.status_code, 200)
            self.assertTrue(ack1.json()["acknowledged"])
            self.assertEqual(ack1.json()["acknowledged_by"], "admin@harmony-auralis.site")

            # Create two more and acknowledge all at once
            client.post("/api/admin/monitoring/test-alert", headers=self._admin_headers())
            client.post("/api/admin/monitoring/test-alert", headers=self._admin_headers())
            ack_all = client.post("/api/admin/monitoring/alerts/ack-all", headers=self._admin_headers())
            self.assertEqual(ack_all.status_code, 200)
            self.assertEqual(ack_all.json()["acknowledged_count"], 2)

            snap2 = client.get("/api/admin/monitoring", headers=self._admin_headers()).json()
            self.assertEqual(snap2["alerts_summary"]["unacknowledged_total"], 0)


if __name__ == "__main__":
    unittest.main()


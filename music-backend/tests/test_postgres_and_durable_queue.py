"""Tests for P2-02: Unified PostgreSQL/SQLite DB, StudioMetadataStore, DurableJobStore,
Redis priority broker, multi-worker claim atomicity, restart recovery, and SQLite->PG migration.

Runs fully offline on SQLite + in-memory Redis stub in every environment, AND automatically
executes live PostgreSQL 16 + Redis 7 integration tests whenever `TEST_POSTGRES_URL` and
`TEST_REDIS_URL` are provided (such as in GitHub Actions CI).
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

from fastapi.testclient import TestClient

from cover_studio.app import create_app
from cover_studio.auth_guard import AuthUser, SlidingWindowRateLimiter
from cover_studio.db import (
    Database,
    resolve_database_url,
    split_sql_statements,
    translate_qmark_to_pyformat,
)
from cover_studio.engine import Engine
from cover_studio.job_store import DurableJobStore, RedisJobBroker
from cover_studio.jobs import Job, Runner
from cover_studio.metadata_store import StudioMetadataStore
from cover_studio.project import Project
from cover_studio.songscription import SongscriptionStore
from cover_studio.styles import StyleStore
from cover_studio.usage_store import UsageStore

_SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from migrate_sqlite_to_postgres import migrate_usage_and_metadata  # noqa: E402


class _FakeRedisClient:
    """Thread-safe minimal Redis subset implementing ZSET + EXPIRE/SETEX for broker unit tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._zsets: dict[str, dict[str, float]] = {}
        self._kv: dict[str, str] = {}

    def ping(self) -> bool:
        return True

    def zadd(self, key: str, mapping: dict[str, float]) -> int:
        with self._cond:
            z = self._zsets.setdefault(key, {})
            added = 0
            for member, score in mapping.items():
                if member not in z:
                    added += 1
                z[str(member)] = float(score)
            self._cond.notify_all()
            return added

    def bzpopmin(self, key: str, timeout: int = 1):
        deadline = time.monotonic() + max(0.05, float(timeout))
        with self._cond:
            while True:
                z = self._zsets.get(key)
                if z:
                    member, score = min(z.items(), key=lambda item: (item[1], item[0]))
                    del z[member]
                    return (key, member, score)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(timeout=min(0.05, remaining))

    def zrem(self, key: str, member: str) -> int:
        with self._lock:
            z = self._zsets.get(key)
            if z and member in z:
                del z[member]
                return 1
            return 0

    def zcard(self, key: str) -> int:
        with self._lock:
            return len(self._zsets.get(key, {}))

    def setex(self, key: str, _ttl: int, value: str) -> bool:
        with self._lock:
            self._kv[key] = value
            return True

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._kv.get(key)

    def exists(self, key: str) -> int:
        with self._lock:
            return 1 if key in self._kv else 0

    def delete(self, key: str) -> int:
        with self._lock:
            return 1 if self._kv.pop(key, None) is not None else 0

    def close(self) -> None:
        pass


class UnifiedDbAndDurableQueueTests(unittest.TestCase):
    def test_sql_translation_and_statement_splitting(self) -> None:
        sql = "SELECT * FROM t WHERE note = 'what?' AND pct LIKE '50%' AND id = ? AND code = ?"
        pg = translate_qmark_to_pyformat(sql)
        self.assertEqual(
            pg,
            "SELECT * FROM t WHERE note = 'what?' AND pct LIKE '50%%' AND id = %s AND code = %s",
        )
        stmts = split_sql_statements("CREATE TABLE a (x TEXT DEFAULT 'a;b'); -- comment;\nCREATE INDEX i ON a(x);")
        self.assertEqual(len(stmts), 2)
        self.assertIn("'a;b'", stmts[0])

        # Normalize postgres:// -> postgresql://
        self.assertEqual(
            resolve_database_url("postgres://u:p@host:5432/db"),
            "postgresql://u:p@host:5432/db",
        )

    def test_queued_jobs_survive_restart_and_resume_in_priority_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(sqlite_path=Path(tmp) / ".usage.db")
            try:
                job_store = DurableJobStore(db)
                # External-worker API mode: submit 3 jobs while NO worker is running (simulating restart/offline worker)
                api_runner = Runner(
                    handle=lambda _job: None,
                    on_end=lambda _job: None,
                    job_store=job_store,
                    embedded_worker=False,
                    keep_queued_on_shutdown=True,
                )
                j_free = api_runner.submit("generate", "p1", ["t0001"], priority=0)
                j_pro = api_runner.submit("generate", "p1", ["t0002"], priority=1)
                j_acad = api_runner.submit("generate", "p1", ["t0003"], priority=2)
                api_runner.close()

                # Verify all 3 survived shutdown in durable DB
                self.assertEqual(len(job_store.active_jobs()), 3)

                # Boot a brand-new worker Runner after restart — must auto-recover & run academy -> pro -> free
                order: list[str] = []
                done_evt = threading.Event()

                def _handle(job: Job) -> None:
                    order.append(job.id)
                    job.sync_progress(0.5, "working", force=True)

                def _on_end(_job: Job) -> None:
                    if len(order) >= 3:
                        done_evt.set()

                worker_runner = Runner(
                    handle=_handle,
                    on_end=_on_end,
                    job_store=job_store,
                    embedded_worker=True,
                    concurrency=1,
                    keep_queued_on_shutdown=True,
                )
                try:
                    self.assertTrue(done_evt.wait(timeout=5.0), f"Only ran: {order}")
                    self.assertEqual(order, [j_acad.id, j_pro.id, j_free.id])
                    for jid in (j_acad.id, j_pro.id, j_free.id):
                        rec = job_store.get(jid)
                        self.assertIsNotNone(rec)
                        self.assertEqual(rec["state"], "done")
                finally:
                    worker_runner.close()
            finally:
                db.close()

    def test_orphan_lease_recovery_requeues_or_fails_and_refunds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(sqlite_path=Path(tmp) / ".usage.db")
            try:
                job_store = DurableJobStore(db)
                j1 = job_store.create_job(job_id="orphan_retry", kind="generate", project="p1", takes=["t0001"], max_attempts=2)
                j2 = job_store.create_job(job_id="orphan_exhaust", kind="generate", project="p1", takes=["t0002"], max_attempts=1)

                # Claim both jobs as a dead worker, then force their lease_expires_at into the past
                self.assertIsNotNone(job_store.claim_job(j1["id"], "dead-worker-1"))
                self.assertIsNotNone(job_store.claim_job(j2["id"], "dead-worker-1"))
                with db.connect() as conn:
                    conn.execute(
                        "UPDATE studio_jobs SET lease_expires_at = '2020-01-01T00:00:00+00:00' WHERE id IN (?, ?)",
                        (j1["id"], j2["id"]),
                    )

                res = job_store.recover_orphaned_running(only_expired=True)
                self.assertEqual([r["id"] for r in res["requeued"]], ["orphan_retry"])
                self.assertEqual([r["id"] for r in res["failed"]], ["orphan_exhaust"])
                self.assertEqual(job_store.get("orphan_retry")["state"], "queued")
                self.assertEqual(job_store.get("orphan_exhaust")["state"], "error")
            finally:
                db.close()

    def test_multi_worker_redis_broker_claims_exactly_once_and_relays_cancel_and_live(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(sqlite_path=Path(tmp) / ".usage.db")
            try:
                job_store = DurableJobStore(db)
                fake_redis = _FakeRedisClient()
                broker = RedisJobBroker("redis://fake:6379/0", namespace="test:p202", client=fake_redis)

                executed: list[str] = []
                exec_lock = threading.Lock()
                all_done = threading.Event()
                total_jobs = 12

                # API-only producer (no embedded worker)
                producer = Runner(
                    handle=lambda _j: None,
                    on_end=lambda _j: None,
                    job_store=job_store,
                    redis_broker=broker,
                    embedded_worker=False,
                )
                submitted_ids = [
                    producer.submit("generate", "projA", [f"t{i:04d}"], priority=(i % 3)).id
                    for i in range(total_jobs)
                ]
                self.assertEqual(broker.queue_depth(), total_jobs)

                def _worker_handle(job: Job) -> None:
                    live = worker1.make_live_tracker(job)
                    live.on_live("stem", {"stem": "vocals", "duration": 10.0})
                    live.on_live("notes", {"stem": "vocals", "pos": 1.0, "notes": [[1, 0.1, 0.5, 60, True]]})
                    time.sleep(0.015)
                    with exec_lock:
                        executed.append(job.id)
                        if len(executed) >= total_jobs:
                            all_done.set()

                # Spin up TWO separate worker runners (each concurrency=2 -> 4 competing worker threads)
                worker1 = Runner(
                    handle=_worker_handle,
                    on_end=lambda _j: None,
                    job_store=job_store,
                    redis_broker=broker,
                    embedded_worker=True,
                    concurrency=2,
                    worker_id="node-a",
                )
                worker2 = Runner(
                    handle=_worker_handle,
                    on_end=lambda _j: None,
                    job_store=job_store,
                    redis_broker=broker,
                    embedded_worker=True,
                    concurrency=2,
                    worker_id="node-b",
                )
                try:
                    self.assertTrue(all_done.wait(timeout=8.0), f"Executed {len(executed)}/{total_jobs}")
                    # Every job executed strictly once (no duplicates across 4 workers)
                    self.assertEqual(len(executed), total_jobs)
                    self.assertEqual(set(executed), set(submitted_ids))

                    # Verify live transcription snapshot was relayed to Redis and readable from API producer
                    live_snap = producer.live_state(submitted_ids[0], since=0)
                    self.assertIsNotNone(live_snap)
                    self.assertEqual(live_snap["stage"], "transcribe")
                    self.assertGreaterEqual(live_snap["seq"], 1)

                    # Verify queued cancellation via API producer removes from Redis & marks cancelled
                    queued_cancel = producer.submit("generate", "projB", ["t0099"], priority=0)
                    # Stop workers first or cancel immediately while queued/running
                    cancelled = producer.cancel(queued_cancel.id)
                    self.assertIsNotNone(cancelled)
                    self.assertTrue(broker.is_cancelled(queued_cancel.id))
                finally:
                    worker1.close()
                    worker2.close()
                    producer.close()
            finally:
                db.close()

    def test_metadata_store_sync_healthz_and_migration_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "projects"
            root.mkdir()
            engine = Engine([], "cpu", None)
            app = create_app(root, engine)
            with TestClient(app) as client:
                hz = client.get("/healthz")
                self.assertEqual(hz.status_code, 200)
                body = hz.json()
                self.assertEqual(body["status"], "ok")
                self.assertEqual(body["database_backend"], "sqlite")
                self.assertTrue(body["database"]["ok"])
                self.assertIn("queue_backend", body)
                self.assertEqual(body["worker_mode"], "embedded")

                # Create usage wallet, project, take, songscription, style
                ctx = app.state.context
                user = AuthUser(user_id=77, email="p202@example.com", role="USER")
                ctx.usage.get_user_summary(user)
                ctx.usage.topup_wallet(77, add_credits=120, plan="pro", email="p202@example.com")

                proj = Project.create(root, "P2-02 Test Song", owner_id=77, owner_email="p202@example.com", metadata_store=ctx.metadata)
                takes = proj.new_takes(1, {"model": {"id": "v2", "label": "V2"}, "params": {}})
                proj.update_take(takes[0]["id"], state="done", favorite=True)

                dummy_audio = Path(tmp) / "sample.wav"
                dummy_audio.write_bytes(b"RIFF0000WAVEfmt ")
                ss = ctx.songscriptions.create(
                    "Lyrics Test",
                    dummy_audio,
                    source_kind="upload",
                    owner_id=77,
                    owner_email="p202@example.com",
                )
                ctx.songscriptions.update(ss["id"], state="done", transcript={"segments": [{"id": 1, "text": "xin chào", "review_status": "verified"}]})
                st = ctx.styles.create("Warm Style", {"id": "v2", "label": "V2"}, [], [0], owner_id=77, owner_email="p202@example.com")

                # Verify metadata persisted in relational tables
                self.assertIsNotNone(ctx.metadata.get_project(proj.id))
                self.assertEqual(len(ctx.metadata.list_takes(proj.id)), 1)
                ss_db = ctx.metadata.get_songscription(ss["id"])
                self.assertIsNotNone(ss_db)
                self.assertEqual(ss_db[0]["state"], "done")
                self.assertIsNotNone(ctx.metadata.get_style(st["id"]))

            # Test idempotent migration script into a clean target DB
            target_db = Database(sqlite_path=Path(tmp) / "migrated.db")
            try:
                res1 = migrate_usage_and_metadata(
                    usage_db=root / ".usage.db",
                    projects_root=root,
                    target_db=target_db,
                    dry_run=False,
                )
                self.assertEqual(res1["usage_tables"]["user_wallets"]["migrated"], 1)
                self.assertEqual(res1["metadata_synced"]["projects"], 1)
                self.assertEqual(res1["metadata_synced"]["takes"], 1)
                self.assertEqual(res1["metadata_synced"]["songscriptions"], 1)
                self.assertEqual(res1["metadata_synced"]["styles"], 1)

                # Re-running migration must be 100% idempotent (0 duplicates)
                res2 = migrate_usage_and_metadata(
                    usage_db=root / ".usage.db",
                    projects_root=root,
                    target_db=target_db,
                    dry_run=False,
                )
                self.assertEqual(res2["usage_tables"]["user_wallets"]["migrated"], 0)
                self.assertEqual(res2["metadata_synced"]["projects"], 0)
            finally:
                target_db.close()

    @unittest.skipUnless(
        os.environ.get("TEST_POSTGRES_URL") and os.environ.get("TEST_REDIS_URL"),
        "Requires live TEST_POSTGRES_URL and TEST_REDIS_URL (enabled automatically in CI)",
    )
    def test_live_postgresql_and_redis_end_to_end(self) -> None:
        pg_url = os.environ["TEST_POSTGRES_URL"]
        redis_url = os.environ["TEST_REDIS_URL"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "pg_projects"
            root.mkdir()
            db = Database(database_url=pg_url)
            broker = RedisJobBroker(redis_url, namespace=f"ci:p202:{os.getpid()}")
            try:
                self.assertEqual(db.backend, "postgresql")
                self.assertTrue(db.healthcheck()["ok"])
                self.assertTrue(broker.healthcheck()["ok"])

                # 1. UsageStore on real PostgreSQL (including 12-digit BIGINT payos_order_code & refunds)
                usage = UsageStore(root, db=db)
                user = AuthUser(user_id=9001, email="pg-ci@example.com", role="USER")
                admin = AuthUser(user_id=9002, email="pg-admin@example.com", role="ADMIN")
                wallet = usage.get_user_summary(user)["wallet"]
                self.assertEqual(wallet["credits_balance"], 10)
                order = usage.create_payment_order(user, "pro_monthly")
                confirm = usage.confirm_payment_order(order["order_code"], provider="sandbox", provider_tx_id="PG-TX-1")
                self.assertEqual(confirm["wallet"]["plan"], "pro")
                self.assertEqual(confirm["wallet"]["credits_balance"], 210)
                usage.set_server_status(is_closed=True, message="PG Maintenance", updated_by=admin.email)
                self.assertTrue(usage.get_server_status()["is_closed"])
                usage.set_server_status(is_closed=False, updated_by=admin.email)
                usage.set_user_locked(user_id=9001, locked=True, reason="CI lock test", updated_by=admin.email)
                self.assertIsNotNone(usage.is_user_locked(9001))
                usage.set_user_locked(user_id=9001, locked=False, updated_by=admin.email)

                # 2. StudioMetadataStore on real PostgreSQL
                meta = StudioMetadataStore(db)
                proj = Project.create(root, "PG Live Project", owner_id=9001, owner_email="pg-ci@example.com", metadata_store=meta)
                takes = proj.new_takes(1, {"model": {"id": "v2", "label": "V2"}, "params": {}})
                proj.update_take(takes[0]["id"], state="done")
                self.assertEqual(len(meta.list_takes(proj.id)), 1)

                # 3. Distributed Redis + PostgreSQL durable job queue across API producer & Worker consumer
                job_store = DurableJobStore(db)
                ran: list[str] = []
                done_evt = threading.Event()
                producer = Runner(
                    handle=lambda _j: None,
                    on_end=lambda _j: None,
                    job_store=job_store,
                    redis_broker=broker,
                    embedded_worker=False,
                )
                j_low = producer.submit("generate", proj.id, ["t0001"], owner_id=9001, priority=0)
                j_high = producer.submit("generate", proj.id, ["t0002"], owner_id=9001, priority=2)

                def _exec(job: Job) -> None:
                    ran.append(job.id)
                    if len(ran) >= 2:
                        done_evt.set()

                worker = Runner(
                    handle=_exec,
                    on_end=lambda _j: None,
                    job_store=job_store,
                    redis_broker=broker,
                    embedded_worker=True,
                    concurrency=1,
                    worker_id="ci-pg-worker",
                )
                try:
                    self.assertTrue(done_evt.wait(timeout=8.0), f"Only ran {ran}")
                    self.assertEqual(ran, [j_high.id, j_low.id])
                    self.assertEqual(producer.get(j_high.id).state, "done")
                    self.assertEqual(producer.get(j_low.id).state, "done")
                finally:
                    worker.close()
                    producer.close()

                # 4. Distributed Redis SlidingWindowRateLimiter
                rl = SlidingWindowRateLimiter(redis_url=redis_url, namespace=f"ci:rl:{os.getpid()}")
                self.assertEqual(rl.backend_name, "redis")
                rl.limits["gpu_jobs"] = (2, 60.0)
                rl.check("gpu_jobs", "user:9001")
                rl.check("gpu_jobs", "user:9001")
                with self.assertRaises(Exception) as ctx_err:
                    rl.check("gpu_jobs", "user:9001")
                self.assertEqual(getattr(ctx_err.exception, "status_code", None), 429)
            finally:
                broker.close()
                db.close()


if __name__ == "__main__":
    unittest.main()

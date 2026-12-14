"""Durable job persistence (PostgreSQL/SQLite) & Redis distributed priority broker.

Replaces process-local RAM job queues so queued and running jobs survive API/worker restarts,
support horizontal scaling across multiple workers, and honor subscription plan priorities
(`academy=2 > pro=1 > free=0`, FIFO within the same priority tier).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import os
import socket
import threading
import time
from typing import Any

from .db import Database

log = logging.getLogger(__name__)

MAX_PERSISTED_LOG_LINES = 300
DEFAULT_LEASE_SEC = 180
DEFAULT_MAX_ATTEMPTS = 2
PRIORITY_SCORE_STRIDE = 1_000_000_000_000


def _utc_now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now() -> str:
    return _utc_now_dt().isoformat(timespec="seconds")


def _utc_after_seconds(seconds: int) -> str:
    return (_utc_now_dt() + timedelta(seconds=max(5, int(seconds)))).isoformat(timespec="seconds")


def resolve_redis_url(explicit_url: str | None = None) -> str:
    """Resolve Redis URL from explicit arg or `COVER_STUDIO_REDIS_URL` / `REDIS_URL`."""
    return (
        (explicit_url or "").strip()
        or os.environ.get("COVER_STUDIO_REDIS_URL", "").strip()
        or os.environ.get("REDIS_URL", "").strip()
    )


def default_worker_id() -> str:
    host = socket.gethostname() or "node"
    return f"{host}:{os.getpid()}"


class DurableJobStore:
    """Persistent relational job ledger shared across API servers and background workers."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.RLock()
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self.db.connect() as conn:
            bigint = "BIGINT" if conn.is_postgres else "INTEGER"
            real = "DOUBLE PRECISION" if conn.is_postgres else "REAL"
            conn.executescript(
                f"""
                CREATE TABLE IF NOT EXISTS studio_jobs (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    project_id TEXT NOT NULL DEFAULT '',
                    takes_json TEXT NOT NULL DEFAULT '[]',
                    state TEXT NOT NULL DEFAULT 'queued',
                    progress {real},
                    message TEXT NOT NULL DEFAULT '',
                    error TEXT,
                    log_json TEXT NOT NULL DEFAULT '[]',
                    owner_id {bigint},
                    compute_backend TEXT,
                    priority INTEGER NOT NULL DEFAULT 0,
                    seq {bigint} NOT NULL DEFAULT 0,
                    duration_sec {real} NOT NULL DEFAULT 0.0,
                    worker_id TEXT,
                    modal_call_id TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT {DEFAULT_MAX_ATTEMPTS},
                    lease_expires_at TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_studio_jobs_state_prio ON studio_jobs(state, priority DESC, seq ASC);
                CREATE INDEX IF NOT EXISTS idx_studio_jobs_project ON studio_jobs(project_id, seq DESC);
                CREATE INDEX IF NOT EXISTS idx_studio_jobs_seq ON studio_jobs(seq DESC);
                """
            )

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        d = dict(row)
        try:
            takes = json.loads(d.pop("takes_json", "[]") or "[]")
            if not isinstance(takes, list):
                takes = []
        except Exception:
            takes = []
        try:
            logs = json.loads(d.pop("log_json", "[]") or "[]")
            if not isinstance(logs, list):
                logs = []
        except Exception:
            logs = []
        return {
            "id": str(d["id"]),
            "kind": str(d["kind"]),
            "project": str(d.get("project_id") or ""),
            "takes": [str(t) for t in takes],
            "state": str(d.get("state") or "queued"),
            "progress": float(d["progress"]) if d.get("progress") is not None else None,
            "message": str(d.get("message") or ""),
            "error": d.get("error"),
            "log": [str(line) for line in logs],
            "created": str(d.get("created_at") or ""),
            "started": d.get("started_at"),
            "finished": d.get("finished_at"),
            "owner_id": int(d["owner_id"]) if d.get("owner_id") is not None else None,
            "compute_backend": d.get("compute_backend"),
            "priority": int(d.get("priority") or 0),
            "seq": int(d.get("seq") or 0),
            "duration_sec": float(d.get("duration_sec") or 0.0),
            "worker_id": d.get("worker_id"),
            "modal_call_id": d.get("modal_call_id"),
            "cancel_requested": bool(d.get("cancel_requested")),
            "attempts": int(d.get("attempts") or 0),
            "max_attempts": int(d.get("max_attempts") or DEFAULT_MAX_ATTEMPTS),
            "lease_expires_at": d.get("lease_expires_at"),
        }

    def create_job(
        self,
        *,
        job_id: str,
        kind: str,
        project: str,
        takes: list[str],
        owner_id: int | None = None,
        compute_backend: str | None = None,
        priority: int = 0,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> dict[str, Any]:
        now = _utc_now()
        norm_prio = max(0, min(10, int(priority)))
        takes_json = json.dumps(list(takes), ensure_ascii=False)
        with self._lock, self.db.connect() as conn:
            seq_row = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM studio_jobs").fetchone()
            seq = int(seq_row[0]) if seq_row is not None else 1
            conn.execute(
                """
                INSERT INTO studio_jobs (
                    id, kind, project_id, takes_json, state, progress, message, error,
                    log_json, owner_id, compute_backend, priority, seq, duration_sec,
                    worker_id, modal_call_id, cancel_requested, attempts, max_attempts,
                    lease_expires_at, created_at, started_at, finished_at, updated_at
                ) VALUES (
                    ?, ?, ?, ?, 'queued', NULL, '', NULL,
                    '[]', ?, ?, ?, ?, 0.0,
                    NULL, NULL, 0, 0, ?,
                    NULL, ?, NULL, NULL, ?
                )
                """,
                (
                    job_id,
                    kind,
                    project,
                    takes_json,
                    int(owner_id) if owner_id is not None else None,
                    compute_backend,
                    norm_prio,
                    seq,
                    max(1, int(max_attempts)),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row)

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def list_jobs(self, project: str | None = None, *, limit: int = 250) -> list[dict[str, Any]]:
        lim = max(1, min(1000, int(limit)))
        with self.db.connect() as conn:
            if project is None:
                rows = conn.execute(
                    "SELECT * FROM studio_jobs ORDER BY seq DESC LIMIT ?",
                    (lim,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM studio_jobs WHERE project_id = ? ORDER BY seq DESC LIMIT ?",
                    (project, lim),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def active_jobs(self, project: str | None = None) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            if project is None:
                rows = conn.execute(
                    "SELECT * FROM studio_jobs WHERE state IN ('queued', 'running') ORDER BY seq DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM studio_jobs WHERE project_id = ? AND state IN ('queued', 'running') ORDER BY seq DESC",
                    (project,),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def list_queued_descriptors(self) -> list[tuple[int, int, str]]:
        """Return `(priority, seq, job_id)` for all queued jobs ordered by priority DESC, seq ASC."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT priority, seq, id
                FROM studio_jobs
                WHERE state = 'queued' AND cancel_requested = 0
                ORDER BY priority DESC, seq ASC
                """
            ).fetchall()
        return [(int(r["priority"] or 0), int(r["seq"] or 0), str(r["id"])) for r in rows]

    def claim_job(self, job_id: str, worker_id: str, *, lease_sec: int = DEFAULT_LEASE_SEC) -> dict[str, Any] | None:
        """Atomically transition a queued job to running; returns None if already claimed or cancelled."""
        now = _utc_now()
        lease_until = _utc_after_seconds(lease_sec)
        with self.db.connect() as conn:
            cur = conn.execute(
                """
                UPDATE studio_jobs
                SET state = 'running',
                    worker_id = ?,
                    started_at = COALESCE(started_at, ?),
                    lease_expires_at = ?,
                    attempts = attempts + 1,
                    updated_at = ?
                WHERE id = ? AND state = 'queued' AND cancel_requested = 0
                """,
                (worker_id, now, lease_until, now, job_id),
            )
            if cur.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def claim_next_queued(self, worker_id: str, *, lease_sec: int = DEFAULT_LEASE_SEC) -> dict[str, Any] | None:
        """Atomically claim the highest-priority queued job directly from the database."""
        with self.db.connect() as conn:
            candidates = conn.execute(
                """
                SELECT id FROM studio_jobs
                WHERE state = 'queued' AND cancel_requested = 0
                ORDER BY priority DESC, seq ASC
                LIMIT 8
                """
            ).fetchall()
        for row in candidates:
            claimed = self.claim_job(str(row["id"]), worker_id, lease_sec=lease_sec)
            if claimed is not None:
                return claimed
        return None

    def renew_lease(self, job_id: str, worker_id: str, *, lease_sec: int = DEFAULT_LEASE_SEC) -> None:
        now = _utc_now()
        lease_until = _utc_after_seconds(lease_sec)
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE studio_jobs
                SET lease_expires_at = ?, updated_at = ?
                WHERE id = ? AND state = 'running' AND worker_id = ?
                """,
                (lease_until, now, job_id, worker_id),
            )

    def update_progress(
        self,
        job_id: str,
        *,
        progress: float | None = None,
        message: str | None = None,
        log_lines: list[str] | None = None,
        modal_call_id: str | None = None,
    ) -> None:
        now = _utc_now()
        sets = ["updated_at = ?"]
        params: list[Any] = [now]
        if progress is not None:
            sets.append("progress = ?")
            params.append(float(progress))
        if message is not None:
            sets.append("message = ?")
            params.append(str(message))
        if log_lines is not None:
            sets.append("log_json = ?")
            params.append(json.dumps(list(log_lines[-MAX_PERSISTED_LOG_LINES:]), ensure_ascii=False))
        if modal_call_id is not None:
            sets.append("modal_call_id = ?")
            params.append(str(modal_call_id))
        params.append(job_id)
        with self.db.connect() as conn:
            conn.execute(
                f"UPDATE studio_jobs SET {', '.join(sets)} WHERE id = ? AND state IN ('queued', 'running')",
                tuple(params),
            )

    def request_cancel(self, job_id: str) -> tuple[dict[str, Any] | None, bool]:
        """Cancel queued job immediately or flag running job as stopping.

        Returns `(job_dict, became_cancelled_immediately)`.
        """
        now = _utc_now()
        with self.db.connect() as conn:
            cur_q = conn.execute(
                """
                UPDATE studio_jobs
                SET state = 'cancelled',
                    cancel_requested = 1,
                    finished_at = ?,
                    lease_expires_at = NULL,
                    updated_at = ?
                WHERE id = ? AND state = 'queued'
                """,
                (now, now, job_id),
            )
            if cur_q.rowcount == 1:
                row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()
                return (self._row_to_dict(row) if row is not None else None), True

            conn.execute(
                """
                UPDATE studio_jobs
                SET cancel_requested = 1,
                    message = 'stopping',
                    updated_at = ?
                WHERE id = ? AND state = 'running'
                """,
                (now, job_id),
            )
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()
            return (self._row_to_dict(row) if row is not None else None), False

    def is_cancel_requested(self, job_id: str) -> bool:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT cancel_requested, state FROM studio_jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
        if row is None:
            return False
        return bool(row["cancel_requested"]) or str(row["state"]) == "cancelled"

    def finish_job(
        self,
        job_id: str,
        state: str,
        *,
        progress: float | None = None,
        error: str | None = None,
        duration_sec: float = 0.0,
        log_lines: list[str] | None = None,
    ) -> dict[str, Any] | None:
        now = _utc_now()
        with self.db.connect() as conn:
            sets = [
                "state = ?",
                "error = ?",
                "duration_sec = ?",
                "finished_at = ?",
                "lease_expires_at = NULL",
                "updated_at = ?",
            ]
            params: list[Any] = [state, error, round(max(0.0, float(duration_sec)), 3), now, now]
            if progress is not None:
                sets.append("progress = ?")
                params.append(float(progress))
            if log_lines is not None:
                sets.append("log_json = ?")
                params.append(json.dumps(list(log_lines[-MAX_PERSISTED_LOG_LINES:]), ensure_ascii=False))
            params.append(job_id)
            conn.execute(f"UPDATE studio_jobs SET {', '.join(sets)} WHERE id = ?", tuple(params))
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def recover_orphaned_running(self, *, only_expired: bool = True) -> dict[str, list[dict[str, Any]]]:
        """Requeue or finalize running jobs left orphaned by a crashed worker/restart."""
        now = _utc_now()
        requeued: list[dict[str, Any]] = []
        failed: list[dict[str, Any]] = []
        cancelled: list[dict[str, Any]] = []

        with self.db.connect() as conn:
            if only_expired:
                rows = conn.execute(
                    """
                    SELECT * FROM studio_jobs
                    WHERE state = 'running' AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                    ORDER BY seq ASC
                    """,
                    (now,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM studio_jobs WHERE state = 'running' ORDER BY seq ASC"
                ).fetchall()

            for row in rows:
                jid = str(row["id"])
                attempts = int(row["attempts"] or 0)
                max_attempts = max(1, int(row["max_attempts"] or DEFAULT_MAX_ATTEMPTS))
                if bool(row["cancel_requested"]):
                    conn.execute(
                        """
                        UPDATE studio_jobs
                        SET state = 'cancelled', finished_at = ?, lease_expires_at = NULL, updated_at = ?
                        WHERE id = ? AND state = 'running'
                        """,
                        (now, now, jid),
                    )
                    after = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (jid,)).fetchone()
                    if after is not None:
                        cancelled.append(self._row_to_dict(after))
                elif attempts < max_attempts:
                    conn.execute(
                        """
                        UPDATE studio_jobs
                        SET state = 'queued',
                            worker_id = NULL,
                            lease_expires_at = NULL,
                            message = 'requeued_after_restart',
                            updated_at = ?
                        WHERE id = ? AND state = 'running'
                        """,
                        (now, jid),
                    )
                    after = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (jid,)).fetchone()
                    if after is not None:
                        requeued.append(self._row_to_dict(after))
                else:
                    err_msg = "Tác vụ bị gián đoạn quá số lần thử lại do worker khởi động lại."
                    conn.execute(
                        """
                        UPDATE studio_jobs
                        SET state = 'error',
                            error = ?,
                            finished_at = ?,
                            lease_expires_at = NULL,
                            updated_at = ?
                        WHERE id = ? AND state = 'running'
                        """,
                        (err_msg, now, now, jid),
                    )
                    after = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (jid,)).fetchone()
                    if after is not None:
                        failed.append(self._row_to_dict(after))

        return {"requeued": requeued, "failed": failed, "cancelled": cancelled}

    def forget_project(self, project_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM studio_jobs WHERE project_id = ? AND state NOT IN ('queued', 'running')",
                (project_id,),
            )

    def prune_finished(self, *, keep: int = 200) -> None:
        keep_n = max(20, int(keep))
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id FROM studio_jobs
                WHERE state NOT IN ('queued', 'running')
                ORDER BY seq DESC
                """
            ).fetchall()
            to_delete = [str(r["id"]) for r in rows[keep_n:]]
            for jid in to_delete:
                conn.execute("DELETE FROM studio_jobs WHERE id = ?", (jid,))


class RedisJobBroker:
    """Redis-backed priority queue, cross-process cancel signals, and live transcription relay."""

    def __init__(self, redis_url: str, *, namespace: str = "harmony:jobs", client: Any | None = None) -> None:
        self.redis_url = redis_url
        self.namespace = namespace.rstrip(":")
        self._queue_key = f"{self.namespace}:queue"
        self._client = client if client is not None else self._connect(redis_url)

    @staticmethod
    def _connect(redis_url: str) -> Any:
        try:
            import redis
        except ImportError as exc:
            raise RuntimeError(
                "REDIS_URL is configured, but the `redis` package is not installed. "
                "Install it with: pip install redis"
            ) from exc
        client = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
            retry_on_timeout=True,
        )
        client.ping()
        return client

    @staticmethod
    def priority_score(priority: int, seq: int) -> float:
        """Lower score pops first in ZSET BZPOPMIN: higher plan priority first, then FIFO seq."""
        return float((-int(priority) * PRIORITY_SCORE_STRIDE) + int(seq))

    def enqueue(self, job_id: str, *, priority: int = 0, seq: int = 0) -> None:
        score = self.priority_score(priority, seq)
        self._client.zadd(self._queue_key, {job_id: score})

    def pop_next(self, *, timeout_sec: float = 1.0) -> str | None:
        res = self._client.bzpopmin(self._queue_key, timeout=max(1, int(round(timeout_sec))))
        if not res:
            return None
        # redis-py returns (key, member, score)
        return str(res[1])

    def remove(self, job_id: str) -> None:
        self._client.zrem(self._queue_key, job_id)

    def queue_depth(self) -> int:
        return int(self._client.zcard(self._queue_key))

    def set_cancel(self, job_id: str, *, ttl_sec: int = 3600) -> None:
        self._client.setex(f"{self.namespace}:cancel:{job_id}", ttl_sec, "1")

    def is_cancelled(self, job_id: str) -> bool:
        return bool(self._client.exists(f"{self.namespace}:cancel:{job_id}"))

    def clear_cancel(self, job_id: str) -> None:
        self._client.delete(f"{self.namespace}:cancel:{job_id}")

    def publish_live(self, job_id: str, snapshot: dict[str, Any], *, ttl_sec: int = 1800) -> None:
        try:
            self._client.setex(
                f"{self.namespace}:live:{job_id}",
                ttl_sec,
                json.dumps(snapshot, ensure_ascii=False),
            )
        except Exception:
            pass

    def get_live(self, job_id: str) -> dict[str, Any] | None:
        try:
            raw = self._client.get(f"{self.namespace}:live:{job_id}")
            if not raw:
                return None
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    def healthcheck(self) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            pong = bool(self._client.ping())
            depth = self.queue_depth()
            return {
                "ok": pong,
                "backend": "redis",
                "queue_depth": depth,
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
            }
        except Exception as exc:
            return {
                "ok": False,
                "backend": "redis",
                "error": f"{type(exc).__name__}: {exc}",
            }

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass


def create_redis_broker_from_env(*, namespace: str = "harmony:jobs") -> RedisJobBroker | None:
    """Create a connected `RedisJobBroker` if `REDIS_URL` is configured, else return None."""
    url = resolve_redis_url()
    if not url:
        return None
    try:
        return RedisJobBroker(url, namespace=namespace)
    except Exception as exc:
        strict = os.environ.get("COVER_STUDIO_REQUIRE_REDIS", "").strip().lower() in {"1", "true", "yes", "on"}
        if strict:
            raise
        log.warning("Redis unavailable at %s (%s) — falling back to durable database queue.", url, exc)
        return None


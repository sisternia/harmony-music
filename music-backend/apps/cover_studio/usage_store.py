"""Persistent SQLite Credit Wallet & GPU Usage Metering for Harmony Auralis.

Tracks:
- Per-user subscription plan (`free` | `pro` | `academy`) and credit balances.
- Every AI/GPU job's runtime duration, compute backend (`modal-l4`, `local-cuda`, `local-cpu`),
  credits charged (with automatic refund on cancel/error), and estimated USD compute cost (COGS).
- Unit economics analytics for the Admin dashboard.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from .auth_guard import AuthUser

# Default starting credits for new accounts (enough for generous onboarding & thesis demo)
DEFAULT_INITIAL_CREDITS = 100

# Credit cost per AI job kind
JOB_CREDIT_COSTS: dict[str, int] = {
    "transcribe": 5,
    "generate": 3,
    "score": 2,
    "style": 5,
    "lyrics": 3,
    "songscription": 4,
    "retranscribe": 2,
}

# Estimated compute cost per second in USD (Modal NVIDIA L4 ~$0.80/hr = $0.000222/sec)
COMPUTE_RATE_USD_PER_SEC: dict[str, float] = {
    "modal-l4": 0.80 / 3600.0,
    "local-cuda": 0.14 / 3600.0,
    "local-cpu": 0.04 / 3600.0,
}

PLAN_MONTHLY_CREDITS: dict[str, int] = {
    "free": 100,
    "pro": 500,
    "academy": 3000,
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compute_job_credits(kind: str, count: int = 1) -> int:
    base = JOB_CREDIT_COSTS.get(kind, 1)
    if kind == "generate":
        return max(2, 2 * max(1, int(count)))
    return base


class UsageStore:
    """Thread-safe SQLite store for user credit wallets and GPU usage telemetry."""

    def __init__(self, root: str | Path) -> None:
        self.db_path = Path(root).resolve() / ".usage.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS user_wallets (
                    user_id INTEGER PRIMARY KEY,
                    email TEXT NOT NULL DEFAULT '',
                    plan TEXT NOT NULL DEFAULT 'free',
                    credits_balance INTEGER NOT NULL DEFAULT 100,
                    credits_used INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gpu_usage_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL UNIQUE,
                    user_id INTEGER,
                    user_email TEXT NOT NULL DEFAULT '',
                    job_kind TEXT NOT NULL,
                    project_id TEXT NOT NULL DEFAULT '',
                    compute_backend TEXT NOT NULL DEFAULT 'local-cpu',
                    status TEXT NOT NULL DEFAULT 'queued',
                    credits_charged INTEGER NOT NULL DEFAULT 0,
                    credits_refunded INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT,
                    finished_at TEXT,
                    duration_sec REAL NOT NULL DEFAULT 0.0,
                    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                    error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_gpu_logs_user ON gpu_usage_logs(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_gpu_logs_created ON gpu_usage_logs(created_at DESC);

                CREATE TABLE IF NOT EXISTS practice_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    user_email TEXT NOT NULL DEFAULT '',
                    project_id TEXT NOT NULL DEFAULT '',
                    take_id TEXT NOT NULL DEFAULT '',
                    song_title TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT 'wait',
                    practice_hand TEXT NOT NULL DEFAULT 'both',
                    speed REAL NOT NULL DEFAULT 1.0,
                    score_total INTEGER NOT NULL DEFAULT 0,
                    pitch_accuracy REAL NOT NULL DEFAULT 0.0,
                    timing_accuracy REAL NOT NULL DEFAULT 0.0,
                    avg_timing_ms REAL NOT NULL DEFAULT 0.0,
                    hits INTEGER NOT NULL DEFAULT 0,
                    misses INTEGER NOT NULL DEFAULT 0,
                    extra_notes INTEGER NOT NULL DEFAULT 0,
                    max_streak INTEGER NOT NULL DEFAULT 0,
                    duration_sec REAL NOT NULL DEFAULT 0.0,
                    weak_spots_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_practice_user ON practice_sessions(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_practice_proj ON practice_sessions(project_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS public_shares (
                    token TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    take_id TEXT NOT NULL,
                    owner_id INTEGER,
                    owner_email TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    subtitle TEXT NOT NULL DEFAULT '',
                    difficulty_level TEXT,
                    difficulty_score REAL,
                    ergonomic_score INTEGER,
                    hand_size TEXT NOT NULL DEFAULT 'medium',
                    views INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_shares_proj_take ON public_shares(project_id, take_id);
                """
            )

    def _ensure_wallet_conn(self, conn: sqlite3.Connection, user: AuthUser) -> dict[str, Any]:
        now = _utc_now()
        row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user.user_id,)).fetchone()
        if row is None:
            default_plan = "academy" if user.is_admin else "free"
            initial = PLAN_MONTHLY_CREDITS[default_plan]
            conn.execute(
                """
                INSERT INTO user_wallets (user_id, email, plan, credits_balance, credits_used, created_at, updated_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (user.user_id, user.email, default_plan, initial, now, now),
            )
            row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user.user_id,)).fetchone()
        elif user.email and row["email"] != user.email:
            conn.execute(
                "UPDATE user_wallets SET email = ?, updated_at = ? WHERE user_id = ?",
                (user.email, now, user.user_id),
            )
            row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user.user_id,)).fetchone()
        return dict(row)

    def reserve_credits(
        self,
        *,
        job_id: str,
        user: AuthUser | None,
        job_kind: str,
        project_id: str,
        compute_backend: str,
        count: int = 1,
    ) -> int:
        """Check wallet balance, deduct credits for authenticated users, and record queued job."""
        credits = compute_job_credits(job_kind, count=count)
        now = _utc_now()

        with self._lock, self._connect() as conn:
            charged = 0
            uid = user.user_id if user else None
            email = user.email if user else "guest"

            if user is not None:
                wallet = self._ensure_wallet_conn(conn, user)
                if not user.is_admin:
                    if int(wallet["credits_balance"]) < credits:
                        raise HTTPException(
                            402,
                            f"Không đủ credit AI (cần {credits} credit, hiện còn {wallet['credits_balance']}). "
                            "Vui lòng nâng cấp gói hoặc nạp thêm credit.",
                        )
                    conn.execute(
                        """
                        UPDATE user_wallets
                        SET credits_balance = credits_balance - ?,
                            credits_used = credits_used + ?,
                            updated_at = ?
                        WHERE user_id = ?
                        """,
                        (credits, credits, now, user.user_id),
                    )
                    charged = credits
                else:
                    # Admins still track usage without blocking demos
                    conn.execute(
                        """
                        UPDATE user_wallets
                        SET credits_used = credits_used + ?,
                            updated_at = ?
                        WHERE user_id = ?
                        """,
                        (credits, now, user.user_id),
                    )
                    charged = credits

            conn.execute(
                """
                INSERT OR REPLACE INTO gpu_usage_logs (
                    job_id, user_id, user_email, job_kind, project_id, compute_backend,
                    status, credits_charged, credits_refunded, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, 0, ?)
                """,
                (job_id, uid, email, job_kind, project_id, compute_backend, charged, now),
            )
            return charged

    def mark_started(self, job_id: str, compute_backend: str | None = None) -> None:
        now = _utc_now()
        with self._lock, self._connect() as conn:
            if compute_backend:
                conn.execute(
                    "UPDATE gpu_usage_logs SET status = 'running', started_at = ?, compute_backend = ? WHERE job_id = ?",
                    (now, compute_backend, job_id),
                )
            else:
                conn.execute(
                    "UPDATE gpu_usage_logs SET status = 'running', started_at = ? WHERE job_id = ?",
                    (now, job_id),
                )

    def mark_finished(
        self,
        *,
        job_id: str,
        status: str,
        duration_sec: float,
        compute_backend: str | None = None,
        error: str | None = None,
    ) -> None:
        now = _utc_now()
        duration = max(0.0, float(duration_sec))
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM gpu_usage_logs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                return
            backend = compute_backend or row["compute_backend"] or "local-cpu"
            rate = COMPUTE_RATE_USD_PER_SEC.get(backend, COMPUTE_RATE_USD_PER_SEC["local-cpu"])
            cost_usd = round(duration * rate, 6)

            refund = 0
            if status in ("error", "cancelled") and row["user_id"] is not None and int(row["credits_charged"]) > 0 and int(row["credits_refunded"]) == 0:
                refund = int(row["credits_charged"])
                conn.execute(
                    """
                    UPDATE user_wallets
                    SET credits_balance = credits_balance + ?,
                        credits_used = MAX(0, credits_used - ?),
                        updated_at = ?
                    WHERE user_id = ?
                    """,
                    (refund, refund, now, row["user_id"]),
                )

            conn.execute(
                """
                UPDATE gpu_usage_logs
                SET status = ?,
                    compute_backend = ?,
                    finished_at = ?,
                    duration_sec = ?,
                    estimated_cost_usd = ?,
                    credits_refunded = ?,
                    error = ?
                WHERE job_id = ?
                """,
                (status, backend, now, round(duration, 3), cost_usd, refund, error, job_id),
            )

    def topup_wallet(self, user_id: int, *, add_credits: int = 0, plan: str | None = None, email: str = "") -> dict[str, Any]:
        now = _utc_now()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user_id,)).fetchone()
            if row is None:
                chosen_plan = plan if plan in PLAN_MONTHLY_CREDITS else "free"
                balance = max(0, PLAN_MONTHLY_CREDITS[chosen_plan] + add_credits)
                conn.execute(
                    """
                    INSERT INTO user_wallets (user_id, email, plan, credits_balance, credits_used, created_at, updated_at)
                    VALUES (?, ?, ?, ?, 0, ?, ?)
                    """,
                    (user_id, email, chosen_plan, balance, now, now),
                )
            else:
                next_plan = plan if plan in PLAN_MONTHLY_CREDITS else row["plan"]
                next_balance = max(0, int(row["credits_balance"]) + int(add_credits))
                next_email = row["email"] or email
                conn.execute(
                    """
                    UPDATE user_wallets
                    SET email = ?, plan = ?, credits_balance = ?, updated_at = ?
                    WHERE user_id = ?
                    """,
                    (next_email, next_plan, next_balance, now, user_id),
                )
            updated = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user_id,)).fetchone()
            return dict(updated)

    def get_user_summary(self, user: AuthUser | None) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            if user is None:
                return {
                    "authenticated": False,
                    "user": None,
                    "wallet": {
                        "plan": "guest",
                        "credits_balance": DEFAULT_INITIAL_CREDITS,
                        "credits_used": 0,
                    },
                    "credit_costs": dict(JOB_CREDIT_COSTS),
                    "recent_jobs": [],
                }
            wallet = self._ensure_wallet_conn(conn, user)
            logs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT job_id, job_kind, project_id, compute_backend, status,
                           credits_charged, credits_refunded, duration_sec, estimated_cost_usd,
                           created_at, finished_at
                    FROM gpu_usage_logs
                    WHERE user_id = ?
                    ORDER BY created_at DESC
                    LIMIT 25
                    """,
                    (user.user_id,),
                ).fetchall()
            ]
            totals = conn.execute(
                """
                SELECT COUNT(*) AS total_jobs,
                       COALESCE(SUM(duration_sec), 0) AS total_gpu_sec,
                       COALESCE(SUM(estimated_cost_usd), 0) AS total_cost_usd
                FROM gpu_usage_logs
                WHERE user_id = ?
                """,
                (user.user_id,),
            ).fetchone()
            return {
                "authenticated": True,
                "user": {
                    "user_id": user.user_id,
                    "email": user.email,
                    "role": user.role,
                },
                "wallet": wallet,
                "stats": {
                    "total_jobs": int(totals["total_jobs"]),
                    "total_gpu_sec": round(float(totals["total_gpu_sec"]), 2),
                    "total_cost_usd": round(float(totals["total_cost_usd"]), 5),
                },
                "credit_costs": dict(JOB_CREDIT_COSTS),
                "recent_jobs": logs,
            }

    def get_admin_analytics(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            agg = conn.execute(
                """
                SELECT COUNT(*) AS total_jobs,
                       SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS completed_jobs,
                       SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS failed_jobs,
                       SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled_jobs,
                       COALESCE(SUM(duration_sec), 0) AS total_gpu_sec,
                       COALESCE(SUM(estimated_cost_usd), 0) AS total_cost_usd,
                       COALESCE(SUM(credits_charged - credits_refunded), 0) AS net_credits_consumed
                FROM gpu_usage_logs
                """
            ).fetchone()

            completed = int(agg["completed_jobs"] or 0)
            total_cost = float(agg["total_cost_usd"] or 0.0)
            avg_cost = round(total_cost / completed, 5) if completed > 0 else 0.0

            by_kind = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT job_kind,
                           COUNT(*) AS jobs,
                           SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS completed,
                           ROUND(COALESCE(SUM(duration_sec), 0), 2) AS total_sec,
                           ROUND(COALESCE(SUM(estimated_cost_usd), 0), 5) AS total_cost_usd
                    FROM gpu_usage_logs
                    GROUP BY job_kind
                    ORDER BY jobs DESC
                    """
                ).fetchall()
            ]
            by_backend = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT compute_backend,
                           COUNT(*) AS jobs,
                           ROUND(COALESCE(SUM(duration_sec), 0), 2) AS total_sec,
                           ROUND(COALESCE(SUM(estimated_cost_usd), 0), 5) AS total_cost_usd
                    FROM gpu_usage_logs
                    GROUP BY compute_backend
                    ORDER BY jobs DESC
                    """
                ).fetchall()
            ]
            wallets = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT user_id, email, plan, credits_balance, credits_used, updated_at
                    FROM user_wallets
                    ORDER BY credits_used DESC, updated_at DESC
                    LIMIT 200
                    """
                ).fetchall()
            ]
            recent = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT job_id, user_id, user_email, job_kind, project_id, compute_backend,
                           status, credits_charged, credits_refunded, duration_sec,
                           estimated_cost_usd, created_at, finished_at, error
                    FROM gpu_usage_logs
                    ORDER BY created_at DESC
                    LIMIT 100
                    """
                ).fetchall()
            ]
            practice_agg = conn.execute(
                """
                SELECT COUNT(*) AS total_sessions,
                       ROUND(COALESCE(AVG(score_total), 0), 1) AS avg_score,
                       ROUND(COALESCE(SUM(duration_sec), 0), 1) AS total_practice_sec,
                       COUNT(DISTINCT COALESCE(CAST(user_id AS TEXT), user_email)) AS unique_learners
                FROM practice_sessions
                """
            ).fetchone()
            recent_practice = [
                self._serialize_practice_row(dict(r))
                for r in conn.execute(
                    """
                    SELECT id, user_id, user_email, project_id, take_id, song_title, mode,
                           practice_hand, speed, score_total, pitch_accuracy, timing_accuracy,
                           hits, misses, max_streak, duration_sec, weak_spots_json, created_at
                    FROM practice_sessions
                    ORDER BY created_at DESC, id DESC
                    LIMIT 20
                    """
                ).fetchall()
            ]
            shares = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT token, project_id, take_id, owner_id, owner_email, title, subtitle,
                           difficulty_level, difficulty_score, ergonomic_score, hand_size,
                           views, created_at
                    FROM public_shares
                    ORDER BY created_at DESC
                    LIMIT 100
                    """
                ).fetchall()
            ]
            total_share_views = sum(int(s.get("views") or 0) for s in shares)
            return {
                "summary": {
                    "total_jobs": int(agg["total_jobs"] or 0),
                    "completed_jobs": completed,
                    "failed_jobs": int(agg["failed_jobs"] or 0),
                    "cancelled_jobs": int(agg["cancelled_jobs"] or 0),
                    "total_gpu_sec": round(float(agg["total_gpu_sec"] or 0.0), 2),
                    "total_estimated_cost_usd": round(total_cost, 5),
                    "avg_cost_per_completed_job_usd": avg_cost,
                    "net_credits_consumed": int(agg["net_credits_consumed"] or 0),
                    "active_wallets": len(wallets),
                },
                "rates_usd_per_hour": {k: round(v * 3600.0, 2) for k, v in COMPUTE_RATE_USD_PER_SEC.items()},
                "credit_costs": dict(JOB_CREDIT_COSTS),
                "breakdown_by_kind": by_kind,
                "breakdown_by_backend": by_backend,
                "wallets": wallets,
                "recent_logs": recent,
                "practice_summary": {
                    "total_sessions": int(practice_agg["total_sessions"] or 0),
                    "avg_score": float(practice_agg["avg_score"] or 0.0),
                    "total_practice_sec": float(practice_agg["total_practice_sec"] or 0.0),
                    "unique_learners": int(practice_agg["unique_learners"] or 0),
                    "recent_sessions": recent_practice,
                },
                "shares_summary": {
                    "total_shares": len(shares),
                    "total_views": total_share_views,
                },
                "public_shares": shares,
            }

    # ------------------------------------------------------------ AI Piano Coach Practice History
    def record_practice_session(
        self,
        *,
        user: AuthUser | None,
        project_id: str,
        take_id: str,
        song_title: str,
        mode: str,
        practice_hand: str,
        speed: float,
        score_total: int,
        pitch_accuracy: float,
        timing_accuracy: float,
        avg_timing_ms: float,
        hits: int,
        misses: int,
        extra_notes: int,
        max_streak: int,
        duration_sec: float,
        weak_spots: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        uid = user.user_id if user else None
        email = user.email if user else "guest"
        norm_mode = mode if mode in ("wait", "flow") else "wait"
        norm_hand = practice_hand if practice_hand in ("both", "R", "L") else "both"
        spots_json = json.dumps(list(weak_spots or [])[:5], ensure_ascii=False)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO practice_sessions (
                    user_id, user_email, project_id, take_id, song_title, mode, practice_hand,
                    speed, score_total, pitch_accuracy, timing_accuracy, avg_timing_ms,
                    hits, misses, extra_notes, max_streak, duration_sec, weak_spots_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uid,
                    email,
                    project_id[:120],
                    take_id[:80],
                    song_title[:200],
                    norm_mode,
                    norm_hand,
                    round(max(0.25, min(2.0, float(speed))), 2),
                    max(0, min(100, int(score_total))),
                    round(max(0.0, min(100.0, float(pitch_accuracy))), 1),
                    round(max(0.0, min(100.0, float(timing_accuracy))), 1),
                    round(max(0.0, float(avg_timing_ms)), 1),
                    max(0, int(hits)),
                    max(0, int(misses)),
                    max(0, int(extra_notes)),
                    max(0, int(max_streak)),
                    round(max(0.0, float(duration_sec)), 2),
                    spots_json,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM practice_sessions WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._serialize_practice_row(dict(row))

    @staticmethod
    def _serialize_practice_row(row: dict[str, Any]) -> dict[str, Any]:
        raw = row.pop("weak_spots_json", "[]")
        try:
            row["weak_spots"] = json.loads(raw) if isinstance(raw, str) else []
        except Exception:
            row["weak_spots"] = []
        return row

    def list_practice_sessions(
        self,
        *,
        user: AuthUser | None,
        project_id: str | None = None,
        limit: int = 15,
    ) -> dict[str, Any]:
        lim = max(1, min(50, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if user is not None:
            clauses.append("user_id = ?")
            params.append(user.user_id)
        else:
            clauses.append("user_id IS NULL")
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        where = "WHERE " + " AND ".join(clauses)
        with self._lock, self._connect() as conn:
            rows = [
                self._serialize_practice_row(dict(r))
                for r in conn.execute(
                    f"SELECT * FROM practice_sessions {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                    [*params, lim],
                ).fetchall()
            ]
            agg = conn.execute(
                f"""
                SELECT COUNT(*) AS total_sessions,
                       COALESCE(MAX(score_total), 0) AS best_score,
                       ROUND(COALESCE(AVG(score_total), 0), 1) AS avg_score,
                       ROUND(COALESCE(SUM(duration_sec), 0), 1) AS total_practice_sec
                FROM practice_sessions {where}
                """,
                params,
            ).fetchone()
            return {
                "summary": {
                    "total_sessions": int(agg["total_sessions"] or 0),
                    "best_score": int(agg["best_score"] or 0),
                    "avg_score": float(agg["avg_score"] or 0.0),
                    "total_practice_sec": float(agg["total_practice_sec"] or 0.0),
                },
                "sessions": rows,
            }

    # ------------------------------------------------------------ Public Share Links
    def create_or_get_share(
        self,
        *,
        project_id: str,
        take_id: str,
        user: AuthUser | None,
        title: str,
        subtitle: str = "",
        difficulty_level: str | None = None,
        difficulty_score: float | None = None,
        ergonomic_score: int | None = None,
        hand_size: str = "medium",
    ) -> dict[str, Any]:
        now = _utc_now()
        uid = user.user_id if user else None
        email = user.email if user else ""
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM public_shares WHERE project_id = ? AND take_id = ?",
                (project_id, take_id),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    """
                    UPDATE public_shares
                    SET title = ?, subtitle = ?, difficulty_level = ?, difficulty_score = ?,
                        ergonomic_score = ?, hand_size = ?
                    WHERE token = ?
                    """,
                    (title[:200], subtitle[:200], difficulty_level, difficulty_score, ergonomic_score, hand_size, existing["token"]),
                )
                row = conn.execute("SELECT * FROM public_shares WHERE token = ?", (existing["token"],)).fetchone()
                return dict(row)
            token = secrets.token_urlsafe(8).replace("-", "").replace("_", "")[:10]
            while conn.execute("SELECT 1 FROM public_shares WHERE token = ?", (token,)).fetchone() is not None:
                token = secrets.token_urlsafe(8).replace("-", "").replace("_", "")[:10]
            conn.execute(
                """
                INSERT INTO public_shares (
                    token, project_id, take_id, owner_id, owner_email, title, subtitle,
                    difficulty_level, difficulty_score, ergonomic_score, hand_size, views, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    token,
                    project_id,
                    take_id,
                    uid,
                    email,
                    title[:200],
                    subtitle[:200],
                    difficulty_level,
                    difficulty_score,
                    ergonomic_score,
                    hand_size,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM public_shares WHERE token = ?", (token,)).fetchone()
            return dict(row)

    def get_share(self, token: str, *, increment_views: bool = False) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM public_shares WHERE token = ?", (token,)).fetchone()
            if row is None:
                return None
            if increment_views:
                conn.execute("UPDATE public_shares SET views = views + 1 WHERE token = ?", (token,))
                row = conn.execute("SELECT * FROM public_shares WHERE token = ?", (token,)).fetchone()
            return dict(row)

    def delete_share(self, token: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM public_shares WHERE token = ?", (token,))
            return cur.rowcount > 0

    def list_user_shares(self, user: AuthUser | None) -> list[dict[str, Any]]:
        if user is None:
            return []
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT token, project_id, take_id, owner_id, owner_email, title, subtitle,
                       difficulty_level, difficulty_score, ergonomic_score, hand_size,
                       views, created_at
                FROM public_shares
                WHERE owner_id = ?
                ORDER BY created_at DESC
                LIMIT 100
                """,
                (user.user_id,),
            ).fetchall()
            return [dict(r) for r in rows]


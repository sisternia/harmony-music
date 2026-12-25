"""Persistent SQLite Credit Wallet & GPU Usage Metering for Harmony Auralis.

Tracks:
- Per-user subscription plan (`free` | `pro` | `academy`) and credit balances.
- Every AI/GPU job's runtime duration, compute backend (`modal-l4`, `local-cuda`, `local-cpu`),
  credits charged (with automatic refund on cancel/error), and estimated USD compute cost (COGS).
- Unit economics analytics for the Admin dashboard.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import HTTPException

from .auth_guard import AuthUser
from .billing_mailer import get_billing_mailer_status, send_billing_notification
from .db import DBConnection, Database
from .payos_client import (
    bin_to_bank_name,
    cancel_payos_payment_link,
    create_payos_payment_link,
    get_payos_config,
    get_payos_payment_link,
    read_billing_env,
)

log = logging.getLogger(__name__)

# Default starting credits for new accounts (controlled onboarding bonus)
DEFAULT_INITIAL_CREDITS = 10

# Credit cost per AI job kind (base cost for <= 4 minutes)
JOB_CREDIT_COSTS: dict[str, int] = {
    "transcribe": 5,
    "generate": 3,
    "score": 2,
    "style": 5,
    "lyrics": 3,
    "songscription": 4,
    "retranscribe": 2,
    "compose_lyrics": 1,
    "compose_song": 4,
}

# P1-02: Duration-based credit scaling (every 4 minutes = +1x tier)
CREDIT_DURATION_UNIT_SEC = 240.0
MAX_DURATION_TIER = 10
DURATION_SCALED_KINDS = frozenset({"transcribe", "generate", "score", "songscription", "compose_song"})
VND_PER_USD = 25_500.0

# Estimated compute cost per second in USD (Modal NVIDIA L4 ~$0.80/hr = $0.000222/sec)
COMPUTE_RATE_USD_PER_SEC: dict[str, float] = {
    "modal-l4": 0.80 / 3600.0,
    "local-cuda": 0.14 / 3600.0,
    "local-cpu": 0.04 / 3600.0,
}

PLAN_MONTHLY_CREDITS: dict[str, int] = {
    "free": 10,
    "pro": 200,
    "academy": 1200,
}

PLAN_RANK: dict[str, int] = {
    "free": 0,
    "pro": 1,
    "academy": 2,
}

# Single source of truth for subscription plan entitlements (strictly separate from one-time credit packs!)
PLAN_ENTITLEMENTS: dict[str, dict[str, Any]] = {
    "free": {
        "plan": "free",
        "label": "Miễn phí",
        "monthly_credits": 10,
        "queue_priority": 0,
        "queue_label": "Tiêu chuẩn",
        "priority_queue": False,
        "max_takes_per_batch": 2,
        "max_public_shares": 3,
        "max_songscriptions": 2,
        "storage_quota_mb": 500,
        "batch_four_levels": False,
        "commercial_license": False,
    },
    "pro": {
        "plan": "pro",
        "label": "Pro Studio",
        "monthly_credits": 200,
        "queue_priority": 1,
        "queue_label": "Ưu tiên cao",
        "priority_queue": True,
        "max_takes_per_batch": 3,
        "max_public_shares": None,
        "max_songscriptions": None,
        "storage_quota_mb": 2048,
        "batch_four_levels": False,
        "commercial_license": False,
    },
    "academy": {
        "plan": "academy",
        "label": "Học viện",
        "monthly_credits": 1200,
        "queue_priority": 2,
        "queue_label": "Ưu tiên cao nhất",
        "priority_queue": True,
        "max_takes_per_batch": 3,
        "max_public_shares": None,
        "max_songscriptions": None,
        "storage_quota_mb": 10240,
        "batch_four_levels": True,
        "commercial_license": True,
    },
}


def get_plan_entitlements(plan: str | None) -> dict[str, Any]:
    key = (plan or "free").strip().lower()
    return dict(PLAN_ENTITLEMENTS.get(key, PLAN_ENTITLEMENTS["free"]))


# P1-01: Single source of truth for subscription plans & credit top-up packs (VND)
BILLING_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "sku": "pro_monthly",
        "kind": "plan",
        "plan": "pro",
        "billing_cycle": "monthly",
        "duration_days": 30,
        "title": "Gói Pro Studio (1 tháng)",
        "subtitle": "Mở khóa đầy đủ quyền lợi Pro (30 ngày) + tặng 200 credit",
        "credits": 200,
        "amount_vnd": 149_000,
        "badge": None,
        "popular": True,
    },
    {
        "sku": "pro_yearly",
        "kind": "plan",
        "plan": "pro",
        "billing_cycle": "yearly",
        "duration_days": 365,
        "title": "Gói Pro Studio (1 năm)",
        "subtitle": "Mở khóa đầy đủ quyền lợi Pro (12 tháng) + tặng 2.400 credit · Tiết kiệm 20%",
        "credits": 2400,
        "amount_vnd": 1_428_000,
        "badge": "Tiết kiệm 20%",
        "popular": True,
    },
    {
        "sku": "academy_monthly",
        "kind": "plan",
        "plan": "academy",
        "billing_cycle": "monthly",
        "duration_days": 30,
        "title": "Gói Học viện (1 tháng)",
        "subtitle": "Mở khóa toàn bộ quyền lợi Học viện (30 ngày) + tặng 1.200 credit",
        "credits": 1200,
        "amount_vnd": 690_000,
        "badge": None,
        "popular": False,
    },
    {
        "sku": "academy_yearly",
        "kind": "plan",
        "plan": "academy",
        "billing_cycle": "yearly",
        "duration_days": 365,
        "title": "Gói Học viện (1 năm)",
        "subtitle": "Mở khóa toàn bộ quyền lợi Học viện (12 tháng) + tặng 14.400 credit · Tiết kiệm 20%",
        "credits": 14400,
        "amount_vnd": 6_600_000,
        "badge": "Tiết kiệm 20%",
        "popular": False,
    },
    {
        "sku": "pack_starter",
        "kind": "pack",
        "plan": None,
        "billing_cycle": "once",
        "duration_days": 0,
        "title": "Gói nạp 50 Credit",
        "subtitle": "Chỉ nạp thêm credit (không đổi gói hiện tại) · Không hết hạn",
        "credits": 50,
        "amount_vnd": 49_000,
        "badge": None,
        "popular": False,
    },
    {
        "sku": "pack_standard",
        "kind": "pack",
        "plan": None,
        "billing_cycle": "once",
        "duration_days": 0,
        "title": "Gói nạp 140 Credit",
        "subtitle": "Chỉ nạp thêm credit (tiết kiệm 13%) · Không đổi gói · Không hết hạn",
        "credits": 140,
        "amount_vnd": 119_000,
        "badge": "Phổ biến",
        "popular": True,
    },
    {
        "sku": "pack_studio",
        "kind": "pack",
        "plan": None,
        "billing_cycle": "once",
        "duration_days": 0,
        "title": "Gói nạp 400 Credit",
        "subtitle": "Chỉ nạp thêm credit (tiết kiệm 24%) · Không đổi gói · Không hết hạn",
        "credits": 400,
        "amount_vnd": 299_000,
        "badge": "Tiết kiệm 24%",
        "popular": False,
    },
)

BILLING_CATALOG_BY_SKU: dict[str, dict[str, Any]] = {item["sku"]: item for item in BILLING_CATALOG}
_ORDER_CODE_RE = re.compile(r"\b(HA[A-Z0-9]{10,16})\b", re.IGNORECASE)
_ORDER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _utc_after(minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def compute_duration_tier(duration_sec: float | None, kind: str = "") -> int:
    """Return duration multiplier tier (1x per 4-minute block) for duration-scaled AI jobs."""
    if kind and kind not in DURATION_SCALED_KINDS:
        return 1
    if duration_sec is None:
        return 1
    try:
        val = float(duration_sec)
    except (TypeError, ValueError):
        return 1
    if not math.isfinite(val) or val <= 0:
        return 1
    return min(MAX_DURATION_TIER, max(1, math.ceil(val / CREDIT_DURATION_UNIT_SEC)))


def compute_job_credits(kind: str, count: int = 1, duration_sec: float | None = None) -> int:
    """Calculate credit cost scaled by output count and audio/song duration tier (P1-02)."""
    base = JOB_CREDIT_COSTS.get(kind, 1)
    if kind == "generate":
        base = max(2, 2 * max(1, int(count)))
    tier = compute_duration_tier(duration_sec, kind=kind)
    return base * tier


def estimate_job_credits(kind: str, count: int = 1, duration_sec: float | None = None) -> dict[str, Any]:
    """Return structured pre-run credit estimation for UI previews and API responses."""
    norm_count = max(1, int(count))
    base = max(2, 2 * norm_count) if kind == "generate" else JOB_CREDIT_COSTS.get(kind, 1)
    tier = compute_duration_tier(duration_sec, kind=kind)
    total = base * tier
    scales = kind in DURATION_SCALED_KINDS
    unit_min = int(CREDIT_DURATION_UNIT_SEC // 60)
    if not scales:
        explanation = f"Cố định {total} credit mỗi lượt"
    elif duration_sec is None or duration_sec <= 0:
        explanation = f"{total} credit cho bài ≤ {unit_min} phút (bài dài hơn tính +{base} credit mỗi {unit_min} phút)"
    else:
        mins = int(duration_sec // 60)
        secs = int(round(duration_sec % 60))
        dur_label = f"{mins}:{secs:02d}"
        if tier == 1:
            explanation = f"Thời lượng {dur_label} (bậc 1x · ≤ {unit_min} phút)"
        else:
            explanation = f"Thời lượng {dur_label} (bậc {tier}x · mỗi {unit_min} phút)"
    return {
        "kind": kind,
        "count": norm_count,
        "base_credits": base,
        "duration_sec": round(float(duration_sec), 2) if duration_sec and duration_sec > 0 else None,
        "duration_tier": tier,
        "tier_unit_sec": int(CREDIT_DURATION_UNIT_SEC),
        "scales_with_duration": scales,
        "credits": total,
        "explanation": explanation,
    }


def probe_media_duration_sec(path: Path | None) -> float | None:
    """Fast, safe duration probe for MIDI and Audio files (never raises)."""
    if path is None:
        return None
    try:
        if not path.is_file():
            return None
        suffix = path.suffix.lower()
        if suffix in {".mid", ".midi"}:
            try:
                import symusic

                score = symusic.Score(str(path)).to("second")
                max_end = 0.0
                for tr in score.tracks:
                    if tr.notes:
                        end = float(max(n.end for n in tr.notes))
                        if end > max_end:
                            max_end = end
                if max_end > 0 and math.isfinite(max_end):
                    return round(max_end, 2)
            except Exception:
                return None
            return None

        if suffix in {".wav", ".flac", ".ogg"}:
            try:
                import soundfile as sf

                info = sf.info(str(path))
                if info.duration and math.isfinite(info.duration) and info.duration > 0:
                    return round(float(info.duration), 2)
            except Exception:
                pass

        # Fallback via ffprobe for MP3 / M4A / OPUS / AAC / video containers
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            val = float(proc.stdout.strip())
            if val > 0 and math.isfinite(val):
                return round(val, 2)
    except Exception:
        return None
    return None


def _env_bool(name: str, default: bool) -> bool:
    raw = read_billing_env(name)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def get_payment_gateway_config() -> dict[str, Any]:
    """Return safe public payment configuration (never exposes webhook/API secrets)."""
    payos_cfg = get_payos_config()
    payos_configured = payos_cfg.configured
    bank_id = read_billing_env("VIETQR_BANK_ID").upper()
    account_no = read_billing_env("VIETQR_ACCOUNT_NO")
    account_name = read_billing_env("VIETQR_ACCOUNT_NAME")
    template = read_billing_env("VIETQR_TEMPLATE", "compact2") or "compact2"
    webhook_secret = read_billing_env("PAYMENT_WEBHOOK_SECRET")
    vietqr_configured = bool(bank_id and account_no)
    webhook_configured = bool(webhook_secret or payos_configured)
    # Sandbox stays enabled by default ONLY when no real gateway (PayOS or VietQR+webhook) is configured
    default_sandbox = not (payos_configured or (vietqr_configured and bool(webhook_secret)))
    sandbox_enabled = _env_bool("PAYMENT_SANDBOX_ENABLED", default_sandbox)
    active_provider = "payos" if payos_configured else ("vietqr" if vietqr_configured else "sandbox")
    return {
        "active_provider": active_provider,
        "payos_configured": payos_configured,
        "vietqr_configured": vietqr_configured,
        "webhook_configured": webhook_configured,
        "sandbox_enabled": sandbox_enabled,
        "bank_id": bank_id or ("PayOS" if payos_configured else "MB"),
        "account_no": account_no or ("" if payos_configured else "0900123456789"),
        "account_name": account_name or "HARMONY AURALIS STUDIO",
        "template": template,
        "currency": "VND",
        "email_notifications": get_billing_mailer_status()["configured"],
    }


def build_vietqr_url(
    amount_vnd: int,
    transfer_content: str,
    cfg: dict[str, Any],
    *,
    bank_code: str | None = None,
    account_no: str | None = None,
    account_name: str | None = None,
) -> str:
    resolved_bank = (bank_code or cfg.get("bank_id") or "").strip()
    resolved_acct = (account_no or cfg.get("account_no") or "").strip()
    if not resolved_bank or not resolved_acct:
        return ""
    if not bank_code and not cfg.get("vietqr_configured"):
        return ""
    bank_id = quote(resolved_bank, safe="")
    acct = quote(resolved_acct, safe="")
    template = quote(str(cfg.get("template") or "compact2"), safe="")
    add_info = quote(transfer_content, safe="")
    acct_name = quote(str(account_name or cfg.get("account_name") or ""), safe="")
    return (
        f"https://img.vietqr.io/image/{bank_id}-{acct}-{template}.png"
        f"?amount={int(amount_vnd)}&addInfo={add_info}&accountName={acct_name}"
    )


def verify_payment_webhook_signature(headers: Mapping[str, str], raw_body: bytes) -> bool:
    """Validate SePay Apikey, shared X-Webhook-Secret, or generic HMAC-SHA256 signature."""
    secret = read_billing_env("PAYMENT_WEBHOOK_SECRET")
    if not secret:
        return False
    lower = {k.lower(): v.strip() for k, v in headers.items()}

    auth_hdr = lower.get("authorization", "")
    for prefix in ("apikey ", "bearer "):
        if auth_hdr.lower().startswith(prefix):
            token = auth_hdr[len(prefix) :].strip()
            if hmac.compare_digest(token, secret):
                return True

    direct_secret = lower.get("x-webhook-secret", "")
    if direct_secret and hmac.compare_digest(direct_secret, secret):
        return True

    sig_hdr = lower.get("x-webhook-signature", "")
    if sig_hdr:
        sig_clean = sig_hdr.split("=", 1)[-1].strip().lower() if "=" in sig_hdr else sig_hdr.lower()
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest().lower()
        if hmac.compare_digest(sig_clean, expected):
            return True

    return False


def extract_order_code_from_text(text: str | None) -> str | None:
    if not text:
        return None
    m = _ORDER_CODE_RE.search(str(text).upper())
    return m.group(1).upper() if m else None


def get_credit_pricing_meta() -> dict[str, Any]:
    return {
        "tier_unit_sec": int(CREDIT_DURATION_UNIT_SEC),
        "tier_unit_min": int(CREDIT_DURATION_UNIT_SEC // 60),
        "max_tier": MAX_DURATION_TIER,
        "duration_scaled_kinds": sorted(DURATION_SCALED_KINDS),
        "costs": dict(JOB_CREDIT_COSTS),
        "generate_per_take": 2,
    }


DEFAULT_MAINTENANCE_MESSAGE = (
    "Hệ thống Harmony Auralis đang tạm đóng để bảo trì và nâng cấp. Vui lòng quay lại sau!"
)


class UsageStore:
    """Thread-safe PostgreSQL / SQLite store for user credit wallets and GPU usage telemetry."""

    def __init__(
        self,
        root: str | Path,
        *,
        db: Database | None = None,
        database_url: str | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.db_path = self.root / ".usage.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = db if db is not None else Database(sqlite_path=self.db_path, database_url=database_url)
        self._owns_db = db is None
        self._lock = threading.RLock()
        self._pending_notices: list[dict[str, Any]] = []
        self._server_status_cache: dict[str, Any] | None = None
        self._server_status_cache_ts: float = 0.0
        self._locked_users_cache: dict[int, dict[str, Any]] | None = None
        self._locked_users_cache_ts: float = 0.0
        self._cache_ttl_sec: float = 2.0 if self.db.is_postgres else 60.0
        self._init_schema()

    def close(self) -> None:
        if self._owns_db:
            self.db.close()

    def _flush_notices(self) -> None:
        with self._lock:
            if not self._pending_notices:
                return
            batch = list(self._pending_notices)
            self._pending_notices.clear()
        for item in batch:
            send_billing_notification(
                str(item["event"]),
                to_email=item.get("to_email"),
                order=item.get("order"),
                wallet=item.get("wallet"),
                reason=str(item.get("reason") or ""),
                paid_amount_vnd=item.get("paid_amount_vnd"),
                old_plan=item.get("old_plan"),
            )

    @contextmanager
    def _connect(self) -> Iterator[DBConnection]:
        with self.db.connect() as conn:
            yield conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            pk_id = "BIGSERIAL PRIMARY KEY" if conn.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
            bigint = "BIGINT" if conn.is_postgres else "INTEGER"
            real = "DOUBLE PRECISION" if conn.is_postgres else "REAL"
            conn.executescript(
                f"""
                CREATE TABLE IF NOT EXISTS user_wallets (
                    user_id {bigint} PRIMARY KEY,
                    email TEXT NOT NULL DEFAULT '',
                    plan TEXT NOT NULL DEFAULT 'free',
                    plan_expires_at TEXT,
                    credits_balance {bigint} NOT NULL DEFAULT 10,
                    credits_used {bigint} NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gpu_usage_logs (
                    id {pk_id},
                    job_id TEXT NOT NULL UNIQUE,
                    user_id {bigint},
                    user_email TEXT NOT NULL DEFAULT '',
                    job_kind TEXT NOT NULL,
                    project_id TEXT NOT NULL DEFAULT '',
                    compute_backend TEXT NOT NULL DEFAULT 'local-cpu',
                    status TEXT NOT NULL DEFAULT 'queued',
                    credits_charged {bigint} NOT NULL DEFAULT 0,
                    credits_refunded {bigint} NOT NULL DEFAULT 0,
                    started_at TEXT,
                    finished_at TEXT,
                    duration_sec {real} NOT NULL DEFAULT 0.0,
                    audio_duration_sec {real} NOT NULL DEFAULT 0.0,
                    duration_tier INTEGER NOT NULL DEFAULT 1,
                    estimated_cost_usd {real} NOT NULL DEFAULT 0.0,
                    error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_gpu_logs_user ON gpu_usage_logs(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_gpu_logs_created ON gpu_usage_logs(created_at DESC);

                CREATE TABLE IF NOT EXISTS payment_orders (
                    order_code TEXT PRIMARY KEY,
                    user_id {bigint} NOT NULL,
                    user_email TEXT NOT NULL DEFAULT '',
                    sku TEXT NOT NULL,
                    item_kind TEXT NOT NULL DEFAULT 'pack',
                    title TEXT NOT NULL,
                    plan_grant TEXT,
                    credits_grant {bigint} NOT NULL,
                    amount_vnd {bigint} NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'vietqr',
                    status TEXT NOT NULL DEFAULT 'pending',
                    transfer_content TEXT NOT NULL,
                    qr_url TEXT NOT NULL DEFAULT '',
                    payos_order_code {bigint},
                    payment_link_id TEXT NOT NULL DEFAULT '',
                    checkout_url TEXT NOT NULL DEFAULT '',
                    qr_code TEXT NOT NULL DEFAULT '',
                    bank_id TEXT NOT NULL DEFAULT '',
                    account_no TEXT NOT NULL DEFAULT '',
                    account_name TEXT NOT NULL DEFAULT '',
                    provider_tx_id TEXT,
                    created_at TEXT NOT NULL,
                    paid_at TEXT,
                    expires_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_orders_user ON payment_orders(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_orders_status ON payment_orders(status, created_at DESC);

                CREATE TABLE IF NOT EXISTS wallet_transactions (
                    id {pk_id},
                    user_id {bigint} NOT NULL,
                    user_email TEXT NOT NULL DEFAULT '',
                    tx_type TEXT NOT NULL,
                    credits_delta {bigint} NOT NULL,
                    balance_after {bigint} NOT NULL,
                    amount_vnd {bigint} NOT NULL DEFAULT 0,
                    reference_id TEXT NOT NULL DEFAULT '',
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_wallet_tx_user ON wallet_transactions(user_id, created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_wallet_tx_created ON wallet_transactions(created_at DESC, id DESC);

                CREATE TABLE IF NOT EXISTS refund_requests (
                    id {pk_id},
                    order_code TEXT NOT NULL,
                    user_id {bigint} NOT NULL,
                    user_email TEXT NOT NULL DEFAULT '',
                    order_title TEXT NOT NULL DEFAULT '',
                    item_kind TEXT NOT NULL DEFAULT 'pack',
                    plan_grant TEXT,
                    amount_vnd {bigint} NOT NULL,
                    credits_grant {bigint} NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    bank_name TEXT NOT NULL DEFAULT '',
                    bank_account_no TEXT NOT NULL DEFAULT '',
                    bank_account_name TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    admin_id {bigint},
                    admin_email TEXT NOT NULL DEFAULT '',
                    admin_note TEXT NOT NULL DEFAULT '',
                    refund_tx_ref TEXT NOT NULL DEFAULT '',
                    credits_reclaimed {bigint} NOT NULL DEFAULT 0,
                    plan_reverted_to TEXT,
                    created_at TEXT NOT NULL,
                    reviewed_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_refunds_order ON refund_requests(order_code, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_refunds_user ON refund_requests(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_refunds_status ON refund_requests(status, created_at DESC);

                CREATE TABLE IF NOT EXISTS practice_sessions (
                    id {pk_id},
                    user_id {bigint},
                    user_email TEXT NOT NULL DEFAULT '',
                    project_id TEXT NOT NULL DEFAULT '',
                    take_id TEXT NOT NULL DEFAULT '',
                    song_title TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT 'wait',
                    practice_hand TEXT NOT NULL DEFAULT 'both',
                    speed {real} NOT NULL DEFAULT 1.0,
                    score_total INTEGER NOT NULL DEFAULT 0,
                    pitch_accuracy {real} NOT NULL DEFAULT 0.0,
                    timing_accuracy {real} NOT NULL DEFAULT 0.0,
                    avg_timing_ms {real} NOT NULL DEFAULT 0.0,
                    hits INTEGER NOT NULL DEFAULT 0,
                    misses INTEGER NOT NULL DEFAULT 0,
                    extra_notes INTEGER NOT NULL DEFAULT 0,
                    max_streak INTEGER NOT NULL DEFAULT 0,
                    duration_sec {real} NOT NULL DEFAULT 0.0,
                    weak_spots_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_practice_user ON practice_sessions(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_practice_proj ON practice_sessions(project_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS public_shares (
                    token TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    take_id TEXT NOT NULL,
                    owner_id {bigint},
                    owner_email TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    subtitle TEXT NOT NULL DEFAULT '',
                    difficulty_level TEXT,
                    difficulty_score {real},
                    ergonomic_score INTEGER,
                    hand_size TEXT NOT NULL DEFAULT 'medium',
                    views {bigint} NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS idx_shares_proj_take ON public_shares(project_id, take_id);

                CREATE TABLE IF NOT EXISTS system_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    is_closed INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    estimated_reopen TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    updated_by TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS locked_users (
                    user_id {bigint} PRIMARY KEY,
                    reason TEXT NOT NULL DEFAULT '',
                    locked_at TEXT NOT NULL,
                    locked_by TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS system_alerts (
                    id {pk_id},
                    severity TEXT NOT NULL DEFAULT 'warning',
                    category TEXT NOT NULL DEFAULT 'runtime',
                    title TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    service TEXT NOT NULL DEFAULT 'cover-studio',
                    job_id TEXT,
                    job_kind TEXT,
                    compute_backend TEXT,
                    request_id TEXT,
                    duration_sec {real},
                    expected_max_sec {real},
                    metadata_json TEXT NOT NULL DEFAULT '{{}}',
                    acknowledged INTEGER NOT NULL DEFAULT 0,
                    acknowledged_by TEXT,
                    acknowledged_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_alerts_created ON system_alerts(created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_alerts_ack ON system_alerts(acknowledged, severity, created_at DESC);
                """
            )
            # Safe schema upgrade for existing databases created before P1-02 / PayOS v2 / Plan Expiry
            w_cols = conn.table_columns("user_wallets")
            if "plan_expires_at" not in w_cols:
                conn.execute("ALTER TABLE user_wallets ADD COLUMN plan_expires_at TEXT")
            cols = conn.table_columns("gpu_usage_logs")
            if "audio_duration_sec" not in cols:
                conn.execute(f"ALTER TABLE gpu_usage_logs ADD COLUMN audio_duration_sec {real} NOT NULL DEFAULT 0.0")
            if "duration_tier" not in cols:
                conn.execute("ALTER TABLE gpu_usage_logs ADD COLUMN duration_tier INTEGER NOT NULL DEFAULT 1")
            ord_cols = conn.table_columns("payment_orders")
            for col_name, col_ddl in (
                ("payos_order_code", bigint),
                ("payment_link_id", "TEXT NOT NULL DEFAULT ''"),
                ("checkout_url", "TEXT NOT NULL DEFAULT ''"),
                ("qr_code", "TEXT NOT NULL DEFAULT ''"),
                ("bank_id", "TEXT NOT NULL DEFAULT ''"),
                ("account_no", "TEXT NOT NULL DEFAULT ''"),
                ("account_name", "TEXT NOT NULL DEFAULT ''"),
            ):
                if col_name not in ord_cols:
                    conn.execute(f"ALTER TABLE payment_orders ADD COLUMN {col_name} {col_ddl}")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_payos_code ON payment_orders(payos_order_code) WHERE payos_order_code IS NOT NULL"
            )

    def _append_tx_conn(
        self,
        conn: DBConnection,
        *,
        user_id: int,
        email: str,
        tx_type: str,
        credits_delta: int,
        balance_after: int,
        amount_vnd: int = 0,
        reference_id: str = "",
        note: str = "",
        created_at: str | None = None,
    ) -> dict[str, Any]:
        ts = created_at or _utc_now()
        tx_id = conn.insert_returning_id(
            """
            INSERT INTO wallet_transactions (
                user_id, user_email, tx_type, credits_delta, balance_after,
                amount_vnd, reference_id, note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(user_id),
                email or "",
                tx_type,
                int(credits_delta),
                int(balance_after),
                int(amount_vnd),
                reference_id[:80],
                note[:240],
                ts,
            ),
        )
        row = conn.execute("SELECT * FROM wallet_transactions WHERE id = ?", (tx_id,)).fetchone()
        return dict(row)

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
            self._append_tx_conn(
                conn,
                user_id=user.user_id,
                email=user.email,
                tx_type="signup_bonus",
                credits_delta=initial,
                balance_after=initial,
                reference_id=f"welcome-{user.user_id}",
                note="Tặng credit khởi đầu khi tạo tài khoản",
                created_at=now,
            )
            row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user.user_id,)).fetchone()
        elif user.email and row["email"] != user.email:
            conn.execute(
                "UPDATE user_wallets SET email = ?, updated_at = ? WHERE user_id = ?",
                (user.email, now, user.user_id),
            )
            row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user.user_id,)).fetchone()
        # Automatically downgrade expired paid subscriptions to free while preserving 100% of credits_balance
        wallet = dict(row)
        exp_raw = wallet.get("plan_expires_at")
        if not user.is_admin and wallet.get("plan") in ("pro", "academy") and exp_raw:
            try:
                exp_dt = datetime.fromisoformat(str(exp_raw))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > exp_dt:
                    old_plan = wallet["plan"]
                    conn.execute(
                        "UPDATE user_wallets SET plan = 'free', plan_expires_at = NULL, updated_at = ? WHERE user_id = ?",
                        (now, user.user_id),
                    )
                    self._append_tx_conn(
                        conn,
                        user_id=user.user_id,
                        email=wallet.get("email") or user.email,
                        tx_type="plan_expired",
                        credits_delta=0,
                        balance_after=int(wallet["credits_balance"]),
                        reference_id=f"exp-{user.user_id}",
                        note=f"Gói {get_plan_entitlements(old_plan)['label']} đã hết hạn (giữ nguyên toàn bộ số dư credit)",
                        created_at=now,
                    )
                    row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user.user_id,)).fetchone()
                    wallet = dict(row)
                    self._pending_notices.append(
                        {
                            "event": "plan_expired",
                            "to_email": wallet.get("email") or user.email,
                            "wallet": dict(wallet),
                            "old_plan": old_plan,
                        }
                    )
            except ValueError:
                pass
        return wallet

    def get_user_entitlements(self, user: AuthUser | None) -> dict[str, Any]:
        """Return effective enforced entitlements for the user's active subscription plan."""
        if user is None:
            return {**get_plan_entitlements("free"), "plan_expires_at": None, "is_admin": False}
        if user.is_admin:
            with self._lock, self._connect() as conn:
                w = self._ensure_wallet_conn(conn, user)
            self._flush_notices()
            return {**get_plan_entitlements("academy"), "plan_expires_at": w.get("plan_expires_at"), "is_admin": True}
        with self._lock, self._connect() as conn:
            w = self._ensure_wallet_conn(conn, user)
        self._flush_notices()
        return {
            **get_plan_entitlements(w.get("plan")),
            "plan_expires_at": w.get("plan_expires_at"),
            "is_admin": False,
        }

    def count_user_shares(self, user: AuthUser) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM public_shares WHERE owner_id = ?",
                (user.user_id,),
            ).fetchone()
            return int(row["cnt"] or 0) if row is not None else 0

    def reserve_credits(
        self,
        *,
        job_id: str,
        user: AuthUser | None,
        job_kind: str,
        project_id: str,
        compute_backend: str,
        count: int = 1,
        audio_duration_sec: float | None = None,
    ) -> int:
        """Check wallet balance, deduct duration-scaled credits for authenticated users, and record queued job."""
        tier = compute_duration_tier(audio_duration_sec, kind=job_kind)
        credits = compute_job_credits(job_kind, count=count, duration_sec=audio_duration_sec)
        dur_val = round(float(audio_duration_sec), 2) if audio_duration_sec and audio_duration_sec > 0 else 0.0
        now = _utc_now()

        with self._lock, self._connect() as conn:
            charged = 0
            uid = user.user_id if user else None
            email = user.email if user else "guest"

            if user is not None:
                wallet = self._ensure_wallet_conn(conn, user)
                if not user.is_admin:
                    if int(wallet["credits_balance"]) < credits:
                        tier_hint = f" (bậc {tier}x theo thời lượng)" if tier > 1 else ""
                        raise HTTPException(
                            402,
                            f"Không đủ credit (cần {credits} credit{tier_hint}, hiện còn {wallet['credits_balance']}). "
                            "Vui lòng nâng cấp gói hoặc nạp thêm credit tại Hồ sơ.",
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
                    next_balance = int(wallet["credits_balance"]) - credits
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
                    next_balance = int(wallet["credits_balance"])
                    charged = credits

                tier_note = f" (bậc {tier}x)" if tier > 1 else ""
                count_note = f" × {count} bản" if job_kind == "generate" and count > 1 else ""
                self._append_tx_conn(
                    conn,
                    user_id=user.user_id,
                    email=user.email,
                    tx_type="job_charge",
                    credits_delta=-charged,
                    balance_after=next_balance,
                    reference_id=job_id,
                    note=f"Tác vụ {job_kind}{count_note}{tier_note}",
                    created_at=now,
                )

            conn.execute(
                """
                INSERT INTO gpu_usage_logs (
                    job_id, user_id, user_email, job_kind, project_id, compute_backend,
                    status, credits_charged, credits_refunded, audio_duration_sec, duration_tier, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, 0, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    user_email = excluded.user_email,
                    job_kind = excluded.job_kind,
                    project_id = excluded.project_id,
                    compute_backend = excluded.compute_backend,
                    status = excluded.status,
                    credits_charged = excluded.credits_charged,
                    credits_refunded = excluded.credits_refunded,
                    audio_duration_sec = excluded.audio_duration_sec,
                    duration_tier = excluded.duration_tier,
                    created_at = excluded.created_at
                """,
                (job_id, uid, email, job_kind, project_id, compute_backend, charged, dur_val, tier, now),
            )
        self._flush_notices()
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
                w_after = conn.execute("SELECT credits_balance, email FROM user_wallets WHERE user_id = ?", (row["user_id"],)).fetchone()
                if w_after is not None:
                    reason = "Tự động hoàn credit do hủy tác vụ" if status == "cancelled" else "Tự động hoàn credit do lỗi xử lý"
                    self._append_tx_conn(
                        conn,
                        user_id=int(row["user_id"]),
                        email=w_after["email"] or row["user_email"] or "",
                        tx_type="job_refund",
                        credits_delta=refund,
                        balance_after=int(w_after["credits_balance"]),
                        reference_id=job_id,
                        note=reason,
                        created_at=now,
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
                self._append_tx_conn(
                    conn,
                    user_id=user_id,
                    email=email,
                    tx_type="admin_adjust",
                    credits_delta=balance,
                    balance_after=balance,
                    reference_id=f"admin-{user_id}",
                    note=f"Quản trị viên khởi tạo ví ({chosen_plan})",
                    created_at=now,
                )
            else:
                next_plan = plan if plan in PLAN_MONTHLY_CREDITS else row["plan"]
                next_balance = max(0, int(row["credits_balance"]) + int(add_credits))
                actual_delta = next_balance - int(row["credits_balance"])
                next_email = row["email"] or email
                next_expires = None if next_plan == "free" else row["plan_expires_at"]
                conn.execute(
                    """
                    UPDATE user_wallets
                    SET email = ?, plan = ?, plan_expires_at = ?, credits_balance = ?, updated_at = ?
                    WHERE user_id = ?
                    """,
                    (next_email, next_plan, next_expires, next_balance, now, user_id),
                )
                if actual_delta != 0 or next_plan != row["plan"]:
                    note = f"Quản trị viên điều chỉnh ví (gói {next_plan})"
                    self._append_tx_conn(
                        conn,
                        user_id=user_id,
                        email=next_email,
                        tx_type="admin_adjust",
                        credits_delta=actual_delta,
                        balance_after=next_balance,
                        reference_id=f"admin-{user_id}",
                        note=note,
                        created_at=now,
                    )
            updated = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user_id,)).fetchone()
            return dict(updated)

    # ------------------------------------------------------------ P1-01: Self-Serve Billing Orders & Ledger
    def _generate_order_code(self, conn: sqlite3.Connection) -> str:
        date_tag = datetime.now(timezone.utc).strftime("%y%m%d")
        for _ in range(16):
            suffix = "".join(secrets.choice(_ORDER_ALPHABET) for _ in range(6))
            code = f"HA{date_tag}{suffix}"
            if conn.execute("SELECT 1 FROM payment_orders WHERE order_code = ?", (code,)).fetchone() is None:
                return code
        return f"HA{date_tag}{secrets.token_hex(3).upper()}"

    def _generate_payos_order_code(self, conn: sqlite3.Connection) -> int:
        # PayOS requires a unique positive integer <= 9007199254740991
        for _ in range(16):
            base = int(datetime.now(timezone.utc).timestamp() * 1000) % 10_000_000_000
            candidate = base * 100 + secrets.randbelow(90) + 10
            if (
                conn.execute("SELECT 1 FROM payment_orders WHERE payos_order_code = ?", (candidate,)).fetchone()
                is None
            ):
                return candidate
        return int(datetime.now(timezone.utc).timestamp() * 1000)

    def create_payment_order(self, user: AuthUser, sku: str) -> dict[str, Any]:
        item = BILLING_CATALOG_BY_SKU.get(sku.strip())
        if item is None:
            raise HTTPException(400, f"Gói dịch vụ hoặc gói nạp không hợp lệ: {sku}")
        gw = get_payment_gateway_config()
        payos_cfg = get_payos_config()
        now = _utc_now()
        expires_at = _utc_after(30)

        with self._lock, self._connect() as conn:
            wallet = self._ensure_wallet_conn(conn, user)
            if item["kind"] == "plan":
                target_plan = str(item.get("plan") or "").strip().lower()
                cur_plan = "academy" if user.is_admin else str(wallet.get("plan") or "free").strip().lower()
                cur_rank = PLAN_RANK.get(cur_plan, 0)
                target_rank = PLAN_RANK.get(target_plan, 0)
                if target_plan in PLAN_RANK and cur_plan in ("pro", "academy") and target_rank <= cur_rank:
                    cur_label = get_plan_entitlements(cur_plan)["label"]
                    target_label = get_plan_entitlements(target_plan)["label"]
                    if target_plan == cur_plan:
                        raise HTTPException(
                            409,
                            f"Bạn đang sử dụng gói {cur_label}, không thể đăng ký lại gói hiện tại. "
                            "Nếu cần thêm lượt xử lý, hãy chọn Nạp lẻ Credit.",
                        )
                    raise HTTPException(
                        409,
                        f"Bạn đang sử dụng gói {cur_label} cao hơn gói {target_label}, không thể đăng ký xuống gói thấp hơn.",
                    )
            order_code = self._generate_order_code(conn)
            payos_order_code = self._generate_payos_order_code(conn) if payos_cfg.configured else None
        self._flush_notices()

        provider = "payos" if payos_cfg.configured else ("vietqr" if gw["vietqr_configured"] else "sandbox")
        transfer_content = order_code
        qr_url = ""
        payment_link_id = ""
        checkout_url = ""
        qr_code = ""
        bank_id = gw["bank_id"]
        account_no = gw["account_no"]
        account_name = gw["account_name"]

        if payos_cfg.configured and payos_order_code is not None:
            # Call PayOS API outside the SQLite lock so network I/O never blocks other requests
            payos_data = create_payos_payment_link(
                payos_cfg,
                payos_order_code=payos_order_code,
                amount_vnd=int(item["amount_vnd"]),
                description=order_code,
                item_title=item["title"],
                buyer_email=user.email,
                expires_in_minutes=30,
            )
            bin_code = str(payos_data.get("bin") or "").strip()
            bank_id = bin_to_bank_name(bin_code)
            account_no = str(payos_data.get("accountNumber") or "").strip()
            account_name = str(payos_data.get("accountName") or gw["account_name"]).strip()
            transfer_content = str(payos_data.get("description") or order_code).strip()
            payment_link_id = str(payos_data.get("paymentLinkId") or "").strip()
            checkout_url = str(payos_data.get("checkoutUrl") or "").strip()
            qr_code = str(payos_data.get("qrCode") or "").strip()
            if bin_code and account_no:
                qr_url = build_vietqr_url(
                    int(item["amount_vnd"]),
                    transfer_content,
                    gw,
                    bank_code=bin_code,
                    account_no=account_no,
                    account_name=account_name,
                )
        else:
            qr_url = build_vietqr_url(int(item["amount_vnd"]), transfer_content, gw)

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO payment_orders (
                    order_code, user_id, user_email, sku, item_kind, title,
                    plan_grant, credits_grant, amount_vnd, provider, status,
                    transfer_content, qr_url, payos_order_code, payment_link_id,
                    checkout_url, qr_code, bank_id, account_no, account_name,
                    provider_tx_id, created_at, paid_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, ?)
                """,
                (
                    order_code,
                    user.user_id,
                    user.email,
                    item["sku"],
                    item["kind"],
                    item["title"],
                    item["plan"],
                    int(item["credits"]),
                    int(item["amount_vnd"]),
                    provider,
                    transfer_content,
                    qr_url,
                    payos_order_code,
                    payment_link_id,
                    checkout_url,
                    qr_code,
                    bank_id,
                    account_no,
                    account_name,
                    now,
                    expires_at,
                ),
            )
            row = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (order_code,)).fetchone()
            return self._serialize_order(dict(row), gw)

    @staticmethod
    def _serialize_order(row: dict[str, Any], gw: dict[str, Any] | None = None) -> dict[str, Any]:
        cfg = gw or get_payment_gateway_config()
        return {
            **row,
            "bank_id": row.get("bank_id") or cfg["bank_id"],
            "account_no": row.get("account_no") or cfg["account_no"],
            "account_name": row.get("account_name") or cfg["account_name"],
            "sandbox_enabled": cfg["sandbox_enabled"],
            "vietqr_configured": cfg["vietqr_configured"],
            "payos_configured": cfg["payos_configured"],
        }

    def find_order_code_by_payos_code(self, payos_order_code: int) -> str | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT order_code FROM payment_orders WHERE payos_order_code = ?",
                (int(payos_order_code),),
            ).fetchone()
            return str(row["order_code"]) if row is not None else None

    def sync_payment_order_with_gateway(
        self,
        order_code: str,
        user: AuthUser | None = None,
        *,
        check_expired: bool = False,
    ) -> dict[str, Any]:
        """For pending (and optionally expired) PayOS orders, query PayOS API v2 directly BEFORE local expiry
        so delayed/missing webhooks or closed browser tabs never leave a paid order stuck or wrongly expired.
        """
        current = self.get_payment_order(order_code, user=user, expire_if_overdue=False)
        status = str(current.get("status") or "")
        eligible_statuses = ("pending", "expired") if check_expired else ("pending",)
        if status not in eligible_statuses:
            return current
        if current.get("provider") != "payos" or not current.get("payos_order_code"):
            return self.get_payment_order(order_code, user=user, expire_if_overdue=True) if status == "pending" else current
        payos_cfg = get_payos_config()
        if not payos_cfg.configured:
            return self.get_payment_order(order_code, user=user, expire_if_overdue=True) if status == "pending" else current

        remote = get_payos_payment_link(payos_cfg, int(current["payos_order_code"]))
        if not isinstance(remote, dict):
            return self.get_payment_order(order_code, user=user, expire_if_overdue=True) if status == "pending" else current

        remote_status = str(remote.get("status") or "").upper()
        amount_paid = int(remote.get("amountPaid") or 0)
        required_amount = int(current["amount_vnd"])
        if remote_status == "PAID" and amount_paid >= required_amount:
            txs = remote.get("transactions")
            tx_ref = ""
            if isinstance(txs, list) and txs:
                first_tx = txs[0] if isinstance(txs[0], dict) else {}
                tx_ref = str(first_tx.get("reference") or "").strip()
            if not tx_ref:
                tx_ref = str(remote.get("id") or f"PAYOS-{current['payos_order_code']}")
            settled = self.confirm_payment_order(
                current["order_code"],
                amount_vnd=amount_paid,
                provider_tx_id=tx_ref,
                provider="payos",
                allow_expired=True,
            )
            return settled["order"]

        if status == "pending" and remote_status in ("CANCELLED", "EXPIRED"):
            next_status = "cancelled" if remote_status == "CANCELLED" else "expired"
            changed = False
            with self._lock, self._connect() as conn:
                cur = conn.execute(
                    "UPDATE payment_orders SET status = ? WHERE order_code = ? AND status = 'pending'",
                    (next_status, current["order_code"]),
                )
                changed = cur.rowcount > 0
                row = conn.execute(
                    "SELECT * FROM payment_orders WHERE order_code = ?", (current["order_code"],)
                ).fetchone()
                updated = self._attach_refund_meta_conn(conn, self._serialize_order(dict(row)))
            if changed:
                send_billing_notification(
                    next_status,
                    to_email=updated.get("user_email"),
                    order=updated,
                )
            return updated

        if status == "pending":
            return self.get_payment_order(order_code, user=user, expire_if_overdue=True)
        return current

    def reconcile_pending_payos_orders(
        self,
        *,
        max_orders: int = 15,
        include_recent_expired: bool = False,
        recent_expired_hours: int = 24,
    ) -> dict[str, Any]:
        """Reconcile pending (and optionally recently expired) PayOS orders against PayOS API v2."""
        payos_cfg = get_payos_config()
        if not payos_cfg.configured:
            return {
                "payos_configured": False,
                "checked": 0,
                "paid": 0,
                "expired": 0,
                "cancelled": 0,
                "unchanged": 0,
                "orders": [],
            }
        lim = max(1, min(50, int(max_orders)))
        candidates: list[tuple[str, str]] = []
        with self._lock, self._connect() as conn:
            pending_rows = conn.execute(
                """
                SELECT order_code, status FROM payment_orders
                WHERE provider = 'payos' AND payos_order_code IS NOT NULL AND status = 'pending'
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
            candidates.extend((str(r["order_code"]), str(r["status"])) for r in pending_rows)
            if include_recent_expired and len(candidates) < lim:
                cutoff = (datetime.now(timezone.utc) - timedelta(hours=max(1, int(recent_expired_hours)))).isoformat(
                    timespec="seconds"
                )
                rem = lim - len(candidates)
                exp_rows = conn.execute(
                    """
                    SELECT order_code, status FROM payment_orders
                    WHERE provider = 'payos' AND payos_order_code IS NOT NULL
                      AND status = 'expired' AND created_at >= ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (cutoff, rem),
                ).fetchall()
                candidates.extend((str(r["order_code"]), str(r["status"])) for r in exp_rows)

        paid = 0
        expired = 0
        cancelled = 0
        unchanged = 0
        updated_orders: list[dict[str, Any]] = []
        for code, prev_status in candidates:
            try:
                res = self.sync_payment_order_with_gateway(
                    code,
                    check_expired=(prev_status == "expired"),
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("PayOS reconcile failed for order=%s: %s", code, exc)
                continue
            new_status = str(res.get("status") or prev_status)
            if new_status != prev_status:
                if new_status == "paid":
                    paid += 1
                elif new_status == "expired":
                    expired += 1
                elif new_status == "cancelled":
                    cancelled += 1
                updated_orders.append(res)
            else:
                unchanged += 1

        return {
            "payos_configured": True,
            "checked": len(candidates),
            "paid": paid,
            "expired": expired,
            "cancelled": cancelled,
            "unchanged": unchanged,
            "orders": updated_orders,
        }

    def _expire_pending_order_conn(
        self, conn: sqlite3.Connection, row_dict: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        if row_dict.get("status") != "pending":
            return row_dict, False
        exp_raw = row_dict.get("expires_at")
        if not exp_raw:
            return row_dict, False
        try:
            exp_dt = datetime.fromisoformat(str(exp_raw).replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return row_dict, False
        if datetime.now(timezone.utc) <= exp_dt:
            return row_dict, False
        cur = conn.execute(
            "UPDATE payment_orders SET status = 'expired' WHERE order_code = ? AND status = 'pending'",
            (row_dict["order_code"],),
        )
        if cur.rowcount > 0:
            refreshed = conn.execute(
                "SELECT * FROM payment_orders WHERE order_code = ?", (row_dict["order_code"],)
            ).fetchone()
            if refreshed is not None:
                return dict(refreshed), True
        return row_dict, False

    def notify_payment_failed(
        self,
        order_code: str,
        *,
        reason: str = "",
        paid_amount_vnd: int | None = None,
    ) -> bool:
        """Send a branded failure notification email for an existing payment order."""
        code = order_code.strip().upper()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
            if row is None:
                return False
            order_dict = self._serialize_order(dict(row))
            w_row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (row["user_id"],)).fetchone()
            wallet_dict = dict(w_row) if w_row is not None else None
        return send_billing_notification(
            "failed",
            to_email=order_dict.get("user_email"),
            order=order_dict,
            wallet=wallet_dict,
            reason=reason,
            paid_amount_vnd=paid_amount_vnd,
        )

    def _attach_refund_meta_conn(self, conn: sqlite3.Connection, order_dict: dict[str, Any]) -> dict[str, Any]:
        ref = conn.execute(
            """
            SELECT id, status, reason, admin_note, refund_tx_ref, created_at, reviewed_at
            FROM refund_requests
            WHERE order_code = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (order_dict["order_code"],),
        ).fetchone()
        if ref is None:
            return {
                **order_dict,
                "refund_status": None,
                "refund_request_id": None,
                "refund_reason": None,
                "refund_admin_note": None,
                "refund_tx_ref": None,
            }
        return {
            **order_dict,
            "refund_status": ref["status"],
            "refund_request_id": int(ref["id"]),
            "refund_reason": ref["reason"],
            "refund_admin_note": ref["admin_note"],
            "refund_tx_ref": ref["refund_tx_ref"],
        }

    def get_payment_order(
        self,
        order_code: str,
        user: AuthUser | None = None,
        *,
        expire_if_overdue: bool = True,
    ) -> dict[str, Any]:
        code = order_code.strip().upper()
        newly_expired: dict[str, Any] | None = None
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
            if row is None:
                raise HTTPException(404, f"Không tìm thấy đơn hàng: {code}")
            if user is not None and not user.is_admin and int(row["user_id"]) != user.user_id:
                raise HTTPException(403, "Bạn không có quyền xem đơn hàng này.")
            if expire_if_overdue:
                row_dict, did_expire = self._expire_pending_order_conn(conn, dict(row))
            else:
                row_dict, did_expire = dict(row), False
            serialized = self._attach_refund_meta_conn(conn, self._serialize_order(row_dict))
            if did_expire:
                newly_expired = serialized
        if newly_expired is not None:
            send_billing_notification(
                "expired",
                to_email=newly_expired.get("user_email"),
                order=newly_expired,
            )
        return serialized

    def list_payment_orders(self, user: AuthUser, limit: int = 20) -> list[dict[str, Any]]:
        lim = max(1, min(100, int(limit)))
        gw = get_payment_gateway_config()
        newly_expired_list: list[dict[str, Any]] = []
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM payment_orders
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (user.user_id, lim),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                row_dict, did_expire = self._expire_pending_order_conn(conn, dict(r))
                ser = self._attach_refund_meta_conn(conn, self._serialize_order(row_dict, gw))
                out.append(ser)
                if did_expire:
                    newly_expired_list.append(ser)
        for expired_ord in newly_expired_list:
            send_billing_notification(
                "expired",
                to_email=expired_ord.get("user_email"),
                order=expired_ord,
            )
        return out

    def cancel_payment_order(self, order_code: str, user: AuthUser) -> dict[str, Any]:
        code = order_code.strip().upper()
        payos_code_to_cancel: int | None = None
        did_cancel = False
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
            if row is None:
                raise HTTPException(404, f"Không tìm thấy đơn hàng: {code}")
            if not user.is_admin and int(row["user_id"]) != user.user_id:
                raise HTTPException(403, "Bạn không có quyền hủy đơn hàng này.")
            if row["status"] == "paid":
                raise HTTPException(409, "Đơn hàng đã thanh toán thành công, không thể hủy.")
            if row["status"] == "pending":
                if row["provider"] == "payos" and row["payos_order_code"]:
                    payos_code_to_cancel = int(row["payos_order_code"])
                cur = conn.execute(
                    "UPDATE payment_orders SET status = 'cancelled' WHERE order_code = ? AND status = 'pending'",
                    (code,),
                )
                did_cancel = cur.rowcount > 0
            updated = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
            serialized = self._serialize_order(dict(updated))

        if payos_code_to_cancel is not None:
            payos_cfg = get_payos_config()
            if payos_cfg.configured:
                cancel_payos_payment_link(payos_cfg, payos_code_to_cancel)
        if did_cancel:
            send_billing_notification(
                "cancelled",
                to_email=serialized.get("user_email"),
                order=serialized,
            )
        return serialized

    def confirm_payment_order(
        self,
        order_code: str,
        *,
        amount_vnd: int | None = None,
        provider_tx_id: str = "",
        provider: str = "webhook",
        expected_user_id: int | None = None,
        allow_expired: bool = False,
    ) -> dict[str, Any]:
        """Atomically and idempotently settle a payment order, grant credits/plan, and append wallet ledger."""
        code = order_code.strip().upper()
        tx_ref = provider_tx_id.strip()[:120] if provider_tx_id else ""
        now = _utc_now()
        underpaid_notice: tuple[dict[str, Any], int, str] | None = None
        settled_payload: dict[str, Any] | None = None
        can_recover_expired = bool(allow_expired or provider in ("payos", "sepay"))
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
            if row is None:
                raise HTTPException(404, f"Không tìm thấy đơn hàng: {code}")
            if expected_user_id is not None and int(row["user_id"]) != int(expected_user_id):
                raise HTTPException(403, "Bạn không có quyền xác nhận đơn hàng này.")

            # Idempotency: if already settled, return current state cleanly without double-crediting
            if row["status"] == "paid":
                wallet = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (row["user_id"],)).fetchone()
                return {
                    "order": self._serialize_order(dict(row)),
                    "wallet": dict(wallet) if wallet is not None else None,
                    "already_paid": True,
                }

            allowed_statuses = ("pending", "expired") if can_recover_expired else ("pending",)
            if row["status"] not in allowed_statuses:
                raise HTTPException(409, f"Đơn hàng đang ở trạng thái '{row['status']}', không thể xác nhận thanh toán.")

            if tx_ref:
                dup = conn.execute(
                    "SELECT order_code FROM payment_orders WHERE provider_tx_id = ? AND status = 'paid'",
                    (tx_ref,),
                ).fetchone()
                if dup is not None:
                    raise HTTPException(409, f"Mã giao dịch ngân hàng {tx_ref} đã được xử lý trước đó.")

            required_amount = int(row["amount_vnd"])
            if amount_vnd is not None and int(amount_vnd) < required_amount:
                shortfall_msg = f"Số tiền chuyển khoản chưa đủ ({int(amount_vnd):,}đ < {required_amount:,}đ)."
                underpaid_notice = (self._serialize_order(dict(row)), int(amount_vnd), shortfall_msg)
            else:
                if can_recover_expired:
                    cur = conn.execute(
                        """
                        UPDATE payment_orders
                        SET status = 'paid',
                            paid_at = ?,
                            provider = ?,
                            provider_tx_id = COALESCE(NULLIF(?, ''), provider_tx_id)
                        WHERE order_code = ? AND status IN ('pending', 'expired')
                        """,
                        (now, provider[:40], tx_ref, code),
                    )
                else:
                    cur = conn.execute(
                        """
                        UPDATE payment_orders
                        SET status = 'paid',
                            paid_at = ?,
                            provider = ?,
                            provider_tx_id = COALESCE(NULLIF(?, ''), provider_tx_id)
                        WHERE order_code = ? AND status = 'pending'
                        """,
                        (now, provider[:40], tx_ref, code),
                    )
                if cur.rowcount == 0:
                    refreshed = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
                    wallet = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (row["user_id"],)).fetchone()
                    return {
                        "order": self._serialize_order(dict(refreshed)),
                        "wallet": dict(wallet) if wallet is not None else None,
                        "already_paid": True,
                    }

                uid = int(row["user_id"])
                email = row["user_email"] or ""
                credits_grant = int(row["credits_grant"])
                item_kind = str(row["item_kind"] or "pack")
                plan_grant = row["plan_grant"] if item_kind == "plan" else None
                catalog_item = BILLING_CATALOG_BY_SKU.get(str(row["sku"])) or {}
                duration_days = int(catalog_item.get("duration_days") or 0) if item_kind == "plan" else 0
                now_dt = datetime.now(timezone.utc)

                w_row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (uid,)).fetchone()
                if w_row is None:
                    chosen_plan = plan_grant if plan_grant in PLAN_MONTHLY_CREDITS else "free"
                    next_expires = (
                        (now_dt + timedelta(days=duration_days)).isoformat(timespec="seconds")
                        if chosen_plan in ("pro", "academy") and duration_days > 0
                        else None
                    )
                    next_balance = credits_grant
                    conn.execute(
                        """
                        INSERT INTO user_wallets (
                            user_id, email, plan, plan_expires_at, credits_balance, credits_used, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                        """,
                        (uid, email, chosen_plan, next_expires, next_balance, now, now),
                    )
                else:
                    cur_plan = str(w_row["plan"] or "free")
                    cur_exp_raw = w_row["plan_expires_at"]
                    next_plan = cur_plan
                    next_expires = cur_exp_raw

                    if item_kind == "plan" and plan_grant in PLAN_MONTHLY_CREDITS:
                        if PLAN_RANK.get(cur_plan, 0) > PLAN_RANK.get(str(plan_grant), 0):
                            # Preserve active higher-tier plan if an older lower-tier pending order settles
                            next_plan = cur_plan
                            next_expires = cur_exp_raw
                        else:
                            next_plan = str(plan_grant)
                            base_dt = now_dt
                            if cur_plan == next_plan and cur_exp_raw:
                                try:
                                    parsed_exp = datetime.fromisoformat(str(cur_exp_raw))
                                    if parsed_exp.tzinfo is None:
                                        parsed_exp = parsed_exp.replace(tzinfo=timezone.utc)
                                    if parsed_exp > now_dt:
                                        base_dt = parsed_exp
                                except ValueError:
                                    base_dt = now_dt
                            next_expires = (
                                (base_dt + timedelta(days=duration_days)).isoformat(timespec="seconds")
                                if duration_days > 0
                                else None
                            )
                    # Note: when item_kind == "pack" (one-time credit top-up), plan and plan_expires_at are NEVER changed!

                    next_balance = int(w_row["credits_balance"]) + credits_grant
                    conn.execute(
                        """
                        UPDATE user_wallets
                        SET email = ?, plan = ?, plan_expires_at = ?, credits_balance = ?, updated_at = ?
                        WHERE user_id = ?
                        """,
                        (w_row["email"] or email, next_plan, next_expires, next_balance, now, uid),
                    )

                tx_note = (
                    f"{row['title']} · Kích hoạt quyền lợi gói"
                    if item_kind == "plan"
                    else f"{row['title']} · Nạp lẻ credit (giữ nguyên gói)"
                )
                tx_row = self._append_tx_conn(
                    conn,
                    user_id=uid,
                    email=email,
                    tx_type="purchase",
                    credits_delta=credits_grant,
                    balance_after=next_balance,
                    amount_vnd=required_amount,
                    reference_id=code,
                    note=tx_note,
                    created_at=now,
                )
                order_after = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
                wallet_after = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (uid,)).fetchone()
                settled_payload = {
                    "order": self._serialize_order(dict(order_after)),
                    "wallet": dict(wallet_after),
                    "transaction": tx_row,
                    "already_paid": False,
                }

        if underpaid_notice is not None:
            ord_snap, paid_amt, shortfall_msg = underpaid_notice
            send_billing_notification(
                "failed",
                to_email=ord_snap.get("user_email"),
                order=ord_snap,
                reason=shortfall_msg,
                paid_amount_vnd=paid_amt,
            )
            raise HTTPException(400, shortfall_msg)

        assert settled_payload is not None
        send_billing_notification(
            "paid",
            to_email=settled_payload["order"].get("user_email") or settled_payload["wallet"].get("email"),
            order=settled_payload["order"],
            wallet=settled_payload["wallet"],
        )
        return settled_payload

    def list_wallet_transactions(self, user: AuthUser, limit: int = 40) -> list[dict[str, Any]]:
        lim = max(1, min(200, int(limit)))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM wallet_transactions
                WHERE user_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (user.user_id, lim),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------ Refund Requests & Admin Refund Processing
    @staticmethod
    def _enrich_refund_row(row_dict: dict[str, Any], wallet_row: sqlite3.Row | None) -> dict[str, Any]:
        cur_bal = int(wallet_row["credits_balance"]) if wallet_row is not None else 0
        cur_plan = str(wallet_row["plan"]) if wallet_row is not None else "free"
        needed = int(row_dict.get("credits_grant") or 0)
        shortfall = max(0, needed - cur_bal)
        return {
            **row_dict,
            "current_credits_balance": cur_bal,
            "current_plan": cur_plan,
            "can_full_reclaim": cur_bal >= needed,
            "shortfall_credits": shortfall,
        }

    def create_refund_request(
        self,
        user: AuthUser,
        order_code: str,
        *,
        reason: str,
        bank_name: str,
        bank_account_no: str,
        bank_account_name: str,
    ) -> dict[str, Any]:
        """Allow a user to request a refund for a mistaken paid order, notifying them via HTML email."""
        code = order_code.strip().upper()
        clean_reason = reason.strip()[:500]
        clean_bank = bank_name.strip()[:80]
        clean_acct_no = bank_account_no.strip()[:40]
        clean_acct_name = bank_account_name.strip()[:120]

        if len(clean_reason) < 5:
            raise HTTPException(400, "Vui lòng nhập lý do hoàn tiền rõ ràng (tối thiểu 5 ký tự).")
        if not clean_bank or not clean_acct_no or not clean_acct_name:
            raise HTTPException(400, "Vui lòng nhập đầy đủ Ngân hàng, Số tài khoản và Tên chủ tài khoản nhận tiền hoàn.")

        now = _utc_now()
        with self._lock, self._connect() as conn:
            ord_row = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
            if ord_row is None:
                raise HTTPException(404, f"Không tìm thấy đơn hàng: {code}")
            if not user.is_admin and int(ord_row["user_id"]) != user.user_id:
                raise HTTPException(403, "Bạn không có quyền gửi yêu cầu hoàn tiền cho đơn hàng này.")
            if ord_row["status"] == "refunded":
                raise HTTPException(409, "Đơn hàng này đã được hoàn tiền trước đó.")
            if ord_row["status"] != "paid":
                raise HTTPException(400, "Chỉ có thể yêu cầu hoàn tiền cho đơn hàng đã thanh toán thành công.")

            dup = conn.execute(
                "SELECT id FROM refund_requests WHERE order_code = ? AND status = 'pending'",
                (code,),
            ).fetchone()
            if dup is not None:
                raise HTTPException(409, "Đơn hàng này đang có yêu cầu hoàn tiền chờ Quản trị viên xử lý.")

            ref_id = conn.insert_returning_id(
                """
                INSERT INTO refund_requests (
                    order_code, user_id, user_email, order_title, item_kind, plan_grant,
                    amount_vnd, credits_grant, reason, bank_name, bank_account_no, bank_account_name,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    code,
                    int(ord_row["user_id"]),
                    ord_row["user_email"] or user.email,
                    ord_row["title"],
                    ord_row["item_kind"],
                    ord_row["plan_grant"],
                    int(ord_row["amount_vnd"]),
                    int(ord_row["credits_grant"]),
                    clean_reason,
                    clean_bank,
                    clean_acct_no,
                    clean_acct_name,
                    now,
                ),
            )
            ref_row = conn.execute("SELECT * FROM refund_requests WHERE id = ?", (ref_id,)).fetchone()
            w_row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (int(ord_row["user_id"]),)).fetchone()
            ord_dict = self._serialize_order(dict(ord_row))
            ref_dict = self._enrich_refund_row(dict(ref_row), w_row)
            wallet_dict = dict(w_row) if w_row is not None else None

        send_billing_notification(
            "refund_requested",
            to_email=ref_dict.get("user_email"),
            order=ord_dict,
            wallet=wallet_dict,
            refund=ref_dict,
        )
        return ref_dict

    def list_user_refund_requests(self, user: AuthUser, limit: int = 30) -> list[dict[str, Any]]:
        lim = max(1, min(100, int(limit)))
        with self._lock, self._connect() as conn:
            w_row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (user.user_id,)).fetchone()
            rows = conn.execute(
                "SELECT * FROM refund_requests WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                (user.user_id, lim),
            ).fetchall()
            return [self._enrich_refund_row(dict(r), w_row) for r in rows]

    def _list_refunds_conn(
        self, conn: sqlite3.Connection, *, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        lim = max(1, min(200, int(limit)))
        if status and status in ("pending", "approved", "rejected"):
            rows = conn.execute(
                """
                SELECT r.*, w.credits_balance AS _w_bal, w.plan AS _w_plan
                FROM refund_requests r
                LEFT JOIN user_wallets w ON w.user_id = r.user_id
                WHERE r.status = ?
                ORDER BY CASE WHEN r.status = 'pending' THEN 0 ELSE 1 END, r.created_at DESC, r.id DESC
                LIMIT ?
                """,
                (status, lim),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT r.*, w.credits_balance AS _w_bal, w.plan AS _w_plan
                FROM refund_requests r
                LEFT JOIN user_wallets w ON w.user_id = r.user_id
                ORDER BY CASE WHEN r.status = 'pending' THEN 0 ELSE 1 END, r.created_at DESC, r.id DESC
                LIMIT ?
                """,
                (lim,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            cur_bal = int(d.pop("_w_bal") or 0)
            cur_plan = str(d.pop("_w_plan") or "free")
            needed = int(d.get("credits_grant") or 0)
            out.append(
                {
                    **d,
                    "current_credits_balance": cur_bal,
                    "current_plan": cur_plan,
                    "can_full_reclaim": cur_bal >= needed,
                    "shortfall_credits": max(0, needed - cur_bal),
                }
            )
        return out

    def list_all_refund_requests(self, *, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            return self._list_refunds_conn(conn, status=status, limit=limit)

    def _execute_order_refund_conn(
        self,
        conn: sqlite3.Connection,
        *,
        order_row: sqlite3.Row,
        admin: AuthUser,
        refund_row: sqlite3.Row | None,
        admin_note: str,
        refund_tx_ref: str,
        force_if_insufficient_credits: bool,
    ) -> dict[str, Any]:
        code = str(order_row["order_code"])
        if order_row["status"] == "refunded":
            raise HTTPException(409, f"Đơn hàng {code} đã được hoàn tiền trước đó.")
        if order_row["status"] != "paid":
            raise HTTPException(409, f"Đơn hàng {code} đang ở trạng thái '{order_row['status']}', không thể hoàn tiền.")

        uid = int(order_row["user_id"])
        email = str(order_row["user_email"] or "")
        credits_grant = int(order_row["credits_grant"])
        amount_vnd = int(order_row["amount_vnd"])
        item_kind = str(order_row["item_kind"] or "pack")
        plan_grant = order_row["plan_grant"]
        now = _utc_now()
        now_dt = datetime.now(timezone.utc)

        w_row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (uid,)).fetchone()
        cur_bal = int(w_row["credits_balance"]) if w_row is not None else 0
        cur_plan = str(w_row["plan"] or "free") if w_row is not None else "free"
        cur_exp_raw = w_row["plan_expires_at"] if w_row is not None else None

        if cur_bal < credits_grant and not force_if_insufficient_credits:
            raise HTTPException(
                409,
                f"Người dùng chỉ còn {cur_bal} credit (thấp hơn {credits_grant} credit của đơn {code}). "
                "Hãy kiểm tra lại hoặc bật xác nhận vẫn hoàn tiền (sẽ trừ số dư về 0).",
            )

        cur = conn.execute(
            "UPDATE payment_orders SET status = 'refunded' WHERE order_code = ? AND status = 'paid'",
            (code,),
        )
        if cur.rowcount == 0:
            raise HTTPException(409, f"Đơn hàng {code} đã thay đổi trạng thái, không thể hoàn tiền.")

        credits_reclaimed = min(cur_bal, credits_grant)
        next_balance = max(0, cur_bal - credits_reclaimed)
        next_plan = cur_plan
        next_expires = cur_exp_raw
        plan_reverted_to: str | None = None

        if item_kind == "plan" and plan_grant in PLAN_MONTHLY_CREDITS and cur_plan == plan_grant:
            catalog_item = BILLING_CATALOG_BY_SKU.get(str(order_row["sku"])) or {}
            duration_days = int(catalog_item.get("duration_days") or 0)
            shortened_ok = False
            if cur_exp_raw and duration_days > 0:
                try:
                    parsed_exp = datetime.fromisoformat(str(cur_exp_raw))
                    if parsed_exp.tzinfo is None:
                        parsed_exp = parsed_exp.replace(tzinfo=timezone.utc)
                    candidate_exp = parsed_exp - timedelta(days=duration_days)
                    if candidate_exp > now_dt:
                        # User still has valid remaining days from an earlier non-refunded renewal!
                        next_expires = candidate_exp.isoformat(timespec="seconds")
                        shortened_ok = True
                except ValueError:
                    pass
            if not shortened_ok:
                # Check if user has another non-refunded paid plan order still active; otherwise revert to free
                other_plan_order = conn.execute(
                    """
                    SELECT plan_grant, sku, paid_at FROM payment_orders
                    WHERE user_id = ? AND status = 'paid' AND item_kind = 'plan' AND order_code != ?
                    ORDER BY paid_at DESC
                    LIMIT 1
                    """,
                    (uid, code),
                ).fetchone()
                restored = False
                if other_plan_order is not None and other_plan_order["paid_at"]:
                    o_cat = BILLING_CATALOG_BY_SKU.get(str(other_plan_order["sku"])) or {}
                    o_days = int(o_cat.get("duration_days") or 0)
                    try:
                        o_paid = datetime.fromisoformat(str(other_plan_order["paid_at"]).replace("Z", "+00:00"))
                        if o_paid.tzinfo is None:
                            o_paid = o_paid.replace(tzinfo=timezone.utc)
                        o_exp = o_paid + timedelta(days=o_days)
                        if o_exp > now_dt and other_plan_order["plan_grant"] in PLAN_MONTHLY_CREDITS:
                            next_plan = str(other_plan_order["plan_grant"])
                            next_expires = o_exp.isoformat(timespec="seconds")
                            plan_reverted_to = next_plan
                            restored = True
                    except ValueError:
                        pass
                if not restored:
                    next_plan = "free"
                    next_expires = None
                    plan_reverted_to = "free"

        if w_row is not None:
            conn.execute(
                """
                UPDATE user_wallets
                SET plan = ?, plan_expires_at = ?, credits_balance = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (next_plan, next_expires, next_balance, now, uid),
            )

        clean_note = admin_note.strip()[:300]
        clean_ref = refund_tx_ref.strip()[:120]
        tx_note = f"Hoàn tiền đơn {code}" + (f" · {clean_note}" if clean_note else "")
        tx_row = self._append_tx_conn(
            conn,
            user_id=uid,
            email=email,
            tx_type="order_refund",
            credits_delta=-credits_reclaimed,
            balance_after=next_balance,
            amount_vnd=-amount_vnd,
            reference_id=code,
            note=tx_note,
            created_at=now,
        )

        if refund_row is not None:
            conn.execute(
                """
                UPDATE refund_requests
                SET status = 'approved',
                    admin_id = ?,
                    admin_email = ?,
                    admin_note = ?,
                    refund_tx_ref = ?,
                    credits_reclaimed = ?,
                    plan_reverted_to = ?,
                    reviewed_at = ?
                WHERE id = ?
                """,
                (admin.user_id, admin.email, clean_note, clean_ref, credits_reclaimed, plan_reverted_to, now, int(refund_row["id"])),
            )
            ref_id = int(refund_row["id"])
        else:
            ref_id = conn.insert_returning_id(
                """
                INSERT INTO refund_requests (
                    order_code, user_id, user_email, order_title, item_kind, plan_grant,
                    amount_vnd, credits_grant, reason, status, admin_id, admin_email,
                    admin_note, refund_tx_ref, credits_reclaimed, plan_reverted_to,
                    created_at, reviewed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    code,
                    uid,
                    email,
                    order_row["title"],
                    item_kind,
                    plan_grant,
                    amount_vnd,
                    credits_grant,
                    clean_note or "Hoàn tiền trực tiếp bởi Quản trị viên",
                    admin.user_id,
                    admin.email,
                    clean_note,
                    clean_ref,
                    credits_reclaimed,
                    plan_reverted_to,
                    now,
                    now,
                ),
            )

        ord_after = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
        w_after = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (uid,)).fetchone()
        ref_after = conn.execute("SELECT * FROM refund_requests WHERE id = ?", (ref_id,)).fetchone()
        return {
            "order": self._attach_refund_meta_conn(conn, self._serialize_order(dict(ord_after))),
            "wallet": dict(w_after) if w_after is not None else None,
            "refund": self._enrich_refund_row(dict(ref_after), w_after),
            "transaction": tx_row,
        }

    def approve_refund_request(
        self,
        refund_id: int,
        admin: AuthUser,
        *,
        admin_note: str = "",
        refund_tx_ref: str = "",
        force_if_insufficient_credits: bool = False,
    ) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            ref_row = conn.execute("SELECT * FROM refund_requests WHERE id = ?", (int(refund_id),)).fetchone()
            if ref_row is None:
                raise HTTPException(404, f"Không tìm thấy yêu cầu hoàn tiền #{refund_id}")
            if ref_row["status"] != "pending":
                raise HTTPException(409, f"Yêu cầu hoàn tiền #{refund_id} đã ở trạng thái '{ref_row['status']}'.")
            ord_row = conn.execute(
                "SELECT * FROM payment_orders WHERE order_code = ?", (ref_row["order_code"],)
            ).fetchone()
            if ord_row is None:
                raise HTTPException(404, f"Không tìm thấy đơn hàng {ref_row['order_code']}.")
            result = self._execute_order_refund_conn(
                conn,
                order_row=ord_row,
                admin=admin,
                refund_row=ref_row,
                admin_note=admin_note,
                refund_tx_ref=refund_tx_ref,
                force_if_insufficient_credits=force_if_insufficient_credits,
            )

        send_billing_notification(
            "refund_approved",
            to_email=result["refund"].get("user_email") or result["order"].get("user_email"),
            order=result["order"],
            wallet=result["wallet"],
            refund=result["refund"],
        )
        return result

    def direct_admin_refund_order(
        self,
        order_code: str,
        admin: AuthUser,
        *,
        admin_note: str = "",
        refund_tx_ref: str = "",
        force_if_insufficient_credits: bool = False,
    ) -> dict[str, Any]:
        """Allow Admin to directly refund any paid order (attaching any pending refund request if present)."""
        code = order_code.strip().upper()
        with self._lock, self._connect() as conn:
            ord_row = conn.execute("SELECT * FROM payment_orders WHERE order_code = ?", (code,)).fetchone()
            if ord_row is None:
                raise HTTPException(404, f"Không tìm thấy đơn hàng: {code}")
            pending_ref = conn.execute(
                "SELECT * FROM refund_requests WHERE order_code = ? AND status = 'pending' ORDER BY id DESC LIMIT 1",
                (code,),
            ).fetchone()
            result = self._execute_order_refund_conn(
                conn,
                order_row=ord_row,
                admin=admin,
                refund_row=pending_ref,
                admin_note=admin_note,
                refund_tx_ref=refund_tx_ref,
                force_if_insufficient_credits=force_if_insufficient_credits,
            )

        send_billing_notification(
            "refund_approved",
            to_email=result["refund"].get("user_email") or result["order"].get("user_email"),
            order=result["order"],
            wallet=result["wallet"],
            refund=result["refund"],
        )
        return result

    def reject_refund_request(
        self,
        refund_id: int,
        admin: AuthUser,
        *,
        admin_note: str,
    ) -> dict[str, Any]:
        clean_note = admin_note.strip()[:300]
        if len(clean_note) < 3:
            raise HTTPException(400, "Vui lòng nhập lý do từ chối rõ ràng để gửi thông báo cho người dùng.")
        now = _utc_now()
        with self._lock, self._connect() as conn:
            ref_row = conn.execute("SELECT * FROM refund_requests WHERE id = ?", (int(refund_id),)).fetchone()
            if ref_row is None:
                raise HTTPException(404, f"Không tìm thấy yêu cầu hoàn tiền #{refund_id}")
            if ref_row["status"] != "pending":
                raise HTTPException(409, f"Yêu cầu hoàn tiền #{refund_id} đã ở trạng thái '{ref_row['status']}'.")
            cur = conn.execute(
                """
                UPDATE refund_requests
                SET status = 'rejected',
                    admin_id = ?,
                    admin_email = ?,
                    admin_note = ?,
                    reviewed_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (admin.user_id, admin.email, clean_note, now, int(refund_id)),
            )
            if cur.rowcount == 0:
                raise HTTPException(409, f"Yêu cầu hoàn tiền #{refund_id} đã được xử lý trước đó.")
            updated_ref = conn.execute("SELECT * FROM refund_requests WHERE id = ?", (int(refund_id),)).fetchone()
            ord_row = conn.execute(
                "SELECT * FROM payment_orders WHERE order_code = ?", (ref_row["order_code"],)
            ).fetchone()
            w_row = conn.execute("SELECT * FROM user_wallets WHERE user_id = ?", (int(ref_row["user_id"]),)).fetchone()
            ref_dict = self._enrich_refund_row(dict(updated_ref), w_row)
            ord_dict = self._serialize_order(dict(ord_row)) if ord_row is not None else None
            wallet_dict = dict(w_row) if w_row is not None else None

        send_billing_notification(
            "refund_rejected",
            to_email=ref_dict.get("user_email"),
            order=ord_dict,
            wallet=wallet_dict,
            refund=ref_dict,
            reason=clean_note,
        )
        return ref_dict

    def get_user_summary(self, user: AuthUser | None) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            if user is None:
                return {
                    "authenticated": False,
                    "user": None,
                    "wallet": {
                        "plan": "guest",
                        "plan_expires_at": None,
                        "credits_balance": DEFAULT_INITIAL_CREDITS,
                        "credits_used": 0,
                    },
                    "entitlements": {**get_plan_entitlements("free"), "plan_expires_at": None, "is_admin": False},
                    "credit_costs": dict(JOB_CREDIT_COSTS),
                    "credit_pricing": get_credit_pricing_meta(),
                    "recent_jobs": [],
                    "recent_transactions": [],
                }
            wallet = self._ensure_wallet_conn(conn, user)
            effective_plan = "academy" if user.is_admin else wallet.get("plan", "free")
            entitlements = {
                **get_plan_entitlements(effective_plan),
                "plan_expires_at": wallet.get("plan_expires_at"),
                "is_admin": user.is_admin,
            }
            logs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT job_id, job_kind, project_id, compute_backend, status,
                           credits_charged, credits_refunded, duration_sec,
                           audio_duration_sec, duration_tier, estimated_cost_usd,
                           created_at, finished_at
                    FROM gpu_usage_logs
                    WHERE user_id = ?
                    ORDER BY created_at DESC
                    LIMIT 25
                    """,
                    (user.user_id,),
                ).fetchall()
            ]
            txs = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, tx_type, credits_delta, balance_after, amount_vnd, reference_id, note, created_at
                    FROM wallet_transactions
                    WHERE user_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT 30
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
            summary = {
                "authenticated": True,
                "user": {
                    "user_id": user.user_id,
                    "email": user.email,
                    "role": user.role,
                },
                "wallet": wallet,
                "entitlements": entitlements,
                "stats": {
                    "total_jobs": int(totals["total_jobs"]),
                    "total_gpu_sec": round(float(totals["total_gpu_sec"]), 2),
                    "total_cost_usd": round(float(totals["total_cost_usd"]), 5),
                },
                "credit_costs": dict(JOB_CREDIT_COSTS),
                "credit_pricing": get_credit_pricing_meta(),
                "recent_jobs": logs,
                "recent_transactions": txs,
            }
        self._flush_notices()
        return summary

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
                           audio_duration_sec, duration_tier,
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
            order_agg = conn.execute(
                """
                SELECT COUNT(*) AS total_orders,
                       SUM(CASE WHEN status = 'paid' THEN 1 ELSE 0 END) AS paid_orders,
                       SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_orders,
                       SUM(CASE WHEN status = 'refunded' THEN 1 ELSE 0 END) AS refunded_orders,
                       COALESCE(SUM(CASE WHEN status = 'paid' THEN amount_vnd ELSE 0 END), 0) AS total_revenue_vnd,
                       COALESCE(SUM(CASE WHEN status = 'refunded' THEN amount_vnd ELSE 0 END), 0) AS total_refunded_vnd,
                       COALESCE(SUM(CASE WHEN status = 'paid' THEN credits_grant ELSE 0 END), 0) AS total_credits_sold
                FROM payment_orders
                """
            ).fetchone()
            refund_pending_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM refund_requests WHERE status = 'pending'"
            ).fetchone()
            refund_requests = self._list_refunds_conn(conn, limit=50)
            recent_orders = [
                self._attach_refund_meta_conn(conn, dict(r))
                for r in conn.execute(
                    """
                    SELECT order_code, user_id, user_email, sku, item_kind, title, plan_grant,
                           credits_grant, amount_vnd, provider, status, provider_tx_id, created_at, paid_at
                    FROM payment_orders
                    ORDER BY created_at DESC
                    LIMIT 50
                    """
                ).fetchall()
            ]
            recent_transactions = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, user_id, user_email, tx_type, credits_delta, balance_after,
                           amount_vnd, reference_id, note, created_at
                    FROM wallet_transactions
                    ORDER BY created_at DESC, id DESC
                    LIMIT 60
                    """
                ).fetchall()
            ]
            total_rev_vnd = int(order_agg["total_revenue_vnd"] or 0)
            cogs_vnd = round(total_cost * VND_PER_USD)
            gross_margin_vnd = total_rev_vnd - cogs_vnd
            gross_margin_pct = round((gross_margin_vnd / total_rev_vnd) * 100.0, 1) if total_rev_vnd > 0 else None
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
                "revenue_summary": {
                    "total_orders": int(order_agg["total_orders"] or 0),
                    "paid_orders": int(order_agg["paid_orders"] or 0),
                    "pending_orders": int(order_agg["pending_orders"] or 0),
                    "refunded_orders": int(order_agg["refunded_orders"] or 0),
                    "pending_refunds": int(refund_pending_row["cnt"] or 0) if refund_pending_row is not None else 0,
                    "total_revenue_vnd": total_rev_vnd,
                    "total_refunded_vnd": int(order_agg["total_refunded_vnd"] or 0),
                    "total_revenue_usd": round(total_rev_vnd / VND_PER_USD, 2),
                    "total_credits_sold": int(order_agg["total_credits_sold"] or 0),
                    "estimated_cogs_vnd": cogs_vnd,
                    "gross_margin_vnd": gross_margin_vnd,
                    "gross_margin_pct": gross_margin_pct,
                },
                "rates_usd_per_hour": {k: round(v * 3600.0, 2) for k, v in COMPUTE_RATE_USD_PER_SEC.items()},
                "credit_costs": dict(JOB_CREDIT_COSTS),
                "credit_pricing": get_credit_pricing_meta(),
                "breakdown_by_kind": by_kind,
                "breakdown_by_backend": by_backend,
                "wallets": wallets,
                "recent_logs": recent,
                "recent_orders": recent_orders,
                "refund_requests": refund_requests,
                "recent_transactions": recent_transactions,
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
            session_id = conn.insert_returning_id(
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
            row = conn.execute("SELECT * FROM practice_sessions WHERE id = ?", (session_id,)).fetchone()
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
            if user is not None and not user.is_admin:
                wallet = self._ensure_wallet_conn(conn, user)
                ent = get_plan_entitlements(wallet.get("plan"))
                max_shares = ent.get("max_public_shares")
                if max_shares is not None:
                    cnt_row = conn.execute(
                        "SELECT COUNT(*) AS cnt FROM public_shares WHERE owner_id = ?",
                        (user.user_id,),
                    ).fetchone()
                    if int(cnt_row["cnt"] or 0) >= int(max_shares):
                        raise HTTPException(
                            403,
                            f"Gói {ent['label']} cho phép tối đa {max_shares} liên kết chia sẻ công khai. "
                            "Hãy thu hồi liên kết cũ hoặc nâng cấp gói Pro Studio để chia sẻ không giới hạn "
                            "(nạp lẻ credit không mở giới hạn gói).",
                        )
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
            result_share = dict(row)
        self._flush_notices()
        return result_share

    def get_share(self, token: str, *, increment_views: bool = False) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM public_shares WHERE token = ?", (token,)).fetchone()
            if row is None:
                return None
            if increment_views:
                conn.execute("UPDATE public_shares SET views = views + 1 WHERE token = ?", (token,))
                row = conn.execute("SELECT * FROM public_shares WHERE token = ?", (token,)).fetchone()
            result_share = dict(row)
        self._flush_notices()
        return result_share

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

    # ------------------------------------------------------------ Server Open/Close (Maintenance Gate)
    def get_server_status(self) -> dict[str, Any]:
        """Return persistent server open/close (maintenance mode) status."""
        with self._lock:
            now_mono = time.monotonic()
            if (
                self._server_status_cache is not None
                and (now_mono - self._server_status_cache_ts) < self._cache_ttl_sec
            ):
                return dict(self._server_status_cache)
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT is_closed, message, estimated_reopen, updated_at, updated_by FROM system_state WHERE id = 1"
                ).fetchone()
            if row is None:
                status = {
                    "is_closed": False,
                    "status": "open",
                    "message": DEFAULT_MAINTENANCE_MESSAGE,
                    "estimated_reopen": "",
                    "updated_at": None,
                    "updated_by": "",
                }
            else:
                closed = bool(row["is_closed"])
                msg = str(row["message"] or "").strip() or DEFAULT_MAINTENANCE_MESSAGE
                status = {
                    "is_closed": closed,
                    "status": "closed" if closed else "open",
                    "message": msg,
                    "estimated_reopen": str(row["estimated_reopen"] or "").strip(),
                    "updated_at": row["updated_at"],
                    "updated_by": str(row["updated_by"] or "").strip(),
                }
            self._server_status_cache = status
            self._server_status_cache_ts = now_mono
            return dict(status)

    def set_server_status(
        self,
        *,
        is_closed: bool,
        message: str | None = None,
        estimated_reopen: str | None = None,
        updated_by: str | None = None,
    ) -> dict[str, Any]:
        """Persistently toggle server maintenance state (open/closed) for non-admin users."""
        now = _utc_now()
        with self._lock:
            current = self.get_server_status()
            clean_msg = (
                str(message).strip()[:500]
                if message is not None
                else str(current.get("message") or DEFAULT_MAINTENANCE_MESSAGE)
            )
            if not clean_msg:
                clean_msg = DEFAULT_MAINTENANCE_MESSAGE
            clean_reopen = (
                str(estimated_reopen).strip()[:120]
                if estimated_reopen is not None
                else str(current.get("estimated_reopen") or "")
            )
            actor = str(updated_by or "").strip()[:160]
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO system_state (id, is_closed, message, estimated_reopen, updated_at, updated_by)
                    VALUES (1, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        is_closed = excluded.is_closed,
                        message = excluded.message,
                        estimated_reopen = excluded.estimated_reopen,
                        updated_at = excluded.updated_at,
                        updated_by = excluded.updated_by
                    """,
                    (1 if is_closed else 0, clean_msg, clean_reopen, now, actor),
                )
            status = {
                "is_closed": bool(is_closed),
                "status": "closed" if is_closed else "open",
                "message": clean_msg,
                "estimated_reopen": clean_reopen,
                "updated_at": now,
                "updated_by": actor,
            }
            self._server_status_cache = status
            self._server_status_cache_ts = time.monotonic()
            return dict(status)

    def _load_locked_users_locked(self) -> dict[int, dict[str, Any]]:
        now_mono = time.monotonic()
        if (
            self._locked_users_cache is not None
            and (now_mono - self._locked_users_cache_ts) < self._cache_ttl_sec
        ):
            return self._locked_users_cache
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id, reason, locked_at, locked_by FROM locked_users"
            ).fetchall()
        cache_map: dict[int, dict[str, Any]] = {}
        for r in rows:
            cache_map[int(r["user_id"])] = {
                "user_id": int(r["user_id"]),
                "locked": True,
                "reason": str(r["reason"] or "").strip(),
                "locked_at": r["locked_at"],
                "locked_by": str(r["locked_by"] or "").strip(),
            }
        self._locked_users_cache = cache_map
        self._locked_users_cache_ts = now_mono
        return cache_map

    def is_user_locked(self, user_id: int) -> dict[str, Any] | None:
        with self._lock:
            entry = self._load_locked_users_locked().get(int(user_id))
            return dict(entry) if entry is not None else None

    def set_user_locked(
        self,
        *,
        user_id: int,
        locked: bool,
        reason: str = "",
        updated_by: str = "",
    ) -> dict[str, Any]:
        uid = int(user_id)
        now = _utc_now()
        clean_reason = str(reason or "").strip()[:240]
        actor = str(updated_by or "").strip()[:160]
        with self._lock:
            cache_map = self._load_locked_users_locked()
            with self._connect() as conn:
                if locked:
                    conn.execute(
                        """
                        INSERT INTO locked_users (user_id, reason, locked_at, locked_by)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(user_id) DO UPDATE SET
                            reason = excluded.reason,
                            locked_at = excluded.locked_at,
                            locked_by = excluded.locked_by
                        """,
                        (uid, clean_reason, now, actor),
                    )
                    entry = {
                        "user_id": uid,
                        "locked": True,
                        "reason": clean_reason,
                        "locked_at": now,
                        "locked_by": actor,
                    }
                    cache_map[uid] = entry
                    self._locked_users_cache_ts = time.monotonic()
                    return dict(entry)
                conn.execute("DELETE FROM locked_users WHERE user_id = ?", (uid,))
                cache_map.pop(uid, None)
                self._locked_users_cache_ts = time.monotonic()
                return {
                    "user_id": uid,
                    "locked": False,
                    "reason": "",
                    "locked_at": None,
                    "locked_by": actor,
                }

    # ------------------------------------------------------------ System Alerts & GPU Baselines (P2-03)

    @staticmethod
    def _serialize_alert_row(row: dict[str, Any]) -> dict[str, Any]:
        meta: dict[str, Any] = {}
        raw_meta = row.get("metadata_json")
        if raw_meta:
            try:
                parsed = json.loads(str(raw_meta))
                if isinstance(parsed, dict):
                    meta = parsed
            except Exception:
                meta = {}
        return {
            "id": int(row["id"]),
            "severity": str(row.get("severity") or "warning"),
            "category": str(row.get("category") or "runtime"),
            "title": str(row.get("title") or ""),
            "message": str(row.get("message") or ""),
            "service": str(row.get("service") or "cover-studio"),
            "job_id": row.get("job_id"),
            "job_kind": row.get("job_kind"),
            "compute_backend": row.get("compute_backend"),
            "request_id": row.get("request_id"),
            "duration_sec": float(row["duration_sec"]) if row.get("duration_sec") is not None else None,
            "expected_max_sec": (
                float(row["expected_max_sec"]) if row.get("expected_max_sec") is not None else None
            ),
            "metadata": meta,
            "acknowledged": bool(row.get("acknowledged")),
            "acknowledged_by": row.get("acknowledged_by"),
            "acknowledged_at": row.get("acknowledged_at"),
            "created_at": row.get("created_at"),
        }

    def get_job_audio_duration(self, job_id: str) -> float | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT audio_duration_sec FROM gpu_usage_logs WHERE job_id = ?",
                (str(job_id),),
            ).fetchone()
            if row is None or row["audio_duration_sec"] is None:
                return None
            val = float(row["audio_duration_sec"])
            return val if val > 0 else None

    def get_job_duration_baseline(
        self,
        job_kind: str,
        compute_backend: str | None = None,
        *,
        window: int = 30,
        exclude_job_id: str | None = None,
    ) -> dict[str, Any]:
        lim = max(5, min(200, int(window)))
        clauses = ["job_kind = ?", "status = 'done'", "duration_sec > 0"]
        params: list[Any] = [str(job_kind)]
        if compute_backend:
            clauses.append("compute_backend = ?")
            params.append(str(compute_backend))
        if exclude_job_id:
            clauses.append("job_id != ?")
            params.append(str(exclude_job_id))
        params.append(lim)
        sql = (
            "SELECT duration_sec FROM gpu_usage_logs WHERE "
            + " AND ".join(clauses)
            + " ORDER BY created_at DESC, id DESC LIMIT ?"
        )
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        vals = [float(r["duration_sec"]) for r in rows if r["duration_sec"] is not None]
        if not vals:
            return {"samples": 0, "avg_sec": None, "max_sec": None}
        return {
            "samples": len(vals),
            "avg_sec": round(sum(vals) / len(vals), 3),
            "max_sec": round(max(vals), 3),
        }

    def record_system_alert(
        self,
        *,
        severity: str,
        category: str,
        title: str,
        message: str,
        service: str = "cover-studio",
        job_id: str | None = None,
        job_kind: str | None = None,
        compute_backend: str | None = None,
        request_id: str | None = None,
        duration_sec: float | None = None,
        expected_max_sec: float | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        sev = severity if severity in ("info", "warning", "critical") else "warning"
        now = _utc_now()
        meta_str = json.dumps(metadata or {}, ensure_ascii=False)[:4000]
        with self._lock, self._connect() as conn:
            alert_id = conn.insert_returning_id(
                """
                INSERT INTO system_alerts (
                    severity, category, title, message, service,
                    job_id, job_kind, compute_backend, request_id,
                    duration_sec, expected_max_sec, metadata_json,
                    acknowledged, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    sev,
                    str(category or "runtime")[:64],
                    str(title or "")[:240],
                    str(message or "")[:1500],
                    str(service or "cover-studio")[:64],
                    str(job_id)[:64] if job_id else None,
                    str(job_kind)[:64] if job_kind else None,
                    str(compute_backend)[:64] if compute_backend else None,
                    str(request_id)[:64] if request_id else None,
                    float(duration_sec) if duration_sec is not None else None,
                    float(expected_max_sec) if expected_max_sec is not None else None,
                    meta_str,
                    now,
                ),
            )
            # Keep alert history bounded by pruning old acknowledged rows beyond 500
            conn.execute(
                """
                DELETE FROM system_alerts
                WHERE acknowledged = 1
                  AND id NOT IN (SELECT id FROM system_alerts ORDER BY id DESC LIMIT 500)
                """
            )
            row = conn.execute("SELECT * FROM system_alerts WHERE id = ?", (alert_id,)).fetchone()
            return self._serialize_alert_row(dict(row))

    def list_system_alerts(
        self,
        *,
        limit: int = 50,
        unacknowledged_only: bool = False,
        category: str | None = None,
    ) -> dict[str, Any]:
        lim = max(1, min(200, int(limit)))
        clauses: list[str] = []
        params: list[Any] = []
        if unacknowledged_only:
            clauses.append("acknowledged = 0")
        if category:
            clauses.append("category = ?")
            params.append(str(category))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM system_alerts {where} ORDER BY acknowledged ASC, created_at DESC, id DESC LIMIT ?",
                (*params, lim),
            ).fetchall()
            counts = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN severity = 'critical' THEN 1 ELSE 0 END) AS crit,
                    SUM(CASE WHEN severity = 'warning' THEN 1 ELSE 0 END) AS warn
                FROM system_alerts
                WHERE acknowledged = 0
                """
            ).fetchone()
        return {
            "alerts": [self._serialize_alert_row(dict(r)) for r in rows],
            "unacknowledged_total": int((counts["total"] if counts else 0) or 0),
            "unacknowledged_critical": int((counts["crit"] if counts else 0) or 0),
            "unacknowledged_warning": int((counts["warn"] if counts else 0) or 0),
        }

    def acknowledge_system_alert(self, alert_id: int, *, by_email: str) -> dict[str, Any]:
        now = _utc_now()
        actor = str(by_email or "").strip()[:160]
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM system_alerts WHERE id = ?", (int(alert_id),)).fetchone()
            if row is None:
                raise HTTPException(404, f"Không tìm thấy cảnh báo #{alert_id}.")
            conn.execute(
                "UPDATE system_alerts SET acknowledged = 1, acknowledged_by = ?, acknowledged_at = ? WHERE id = ?",
                (actor, now, int(alert_id)),
            )
            updated = conn.execute("SELECT * FROM system_alerts WHERE id = ?", (int(alert_id),)).fetchone()
            return self._serialize_alert_row(dict(updated))

    def acknowledge_all_alerts(self, *, by_email: str) -> dict[str, Any]:
        now = _utc_now()
        actor = str(by_email or "").strip()[:160]
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE system_alerts SET acknowledged = 1, acknowledged_by = ?, acknowledged_at = ? WHERE acknowledged = 0",
                (actor, now),
            )
            return {"acknowledged_count": int(cur.rowcount or 0), "acknowledged_by": actor, "acknowledged_at": now}




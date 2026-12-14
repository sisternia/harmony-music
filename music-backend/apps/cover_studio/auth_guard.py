"""Unified JWT authentication & multi-tenant ownership guard for Harmony Auralis Cover Studio.

Verifies HS256 JWT access tokens issued by the Django Accounts service (`:8000`)
using the shared `SECRET_KEY` (loaded from `music-backend/.env` or environment)
without requiring extra third-party crypto packages.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request

DEFAULT_DEV_SECRET_KEY = "local-development-only-change-me"
MIN_PROD_SECRET_LEN = 24
_DEFAULT_DEV_CORS_ORIGINS = [
    "http://localhost:8081",
    "http://127.0.0.1:8081",
]
_DEV_LAN_ORIGIN_REGEX = (
    r"^https?://(?:localhost|127\.0\.0\.1|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}):\d+$"
)


@dataclass(frozen=True)
class AuthUser:
    user_id: int
    email: str = ""
    role: str = "USER"

    @property
    def is_admin(self) -> bool:
        return self.role.upper() == "ADMIN"


def _load_backend_dotenv_value(key: str) -> str | None:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.is_file():
        return None
    try:
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key:
                return v.strip().strip('"').strip("'")
    except OSError:
        return None
    return None


def _get_setting(key: str, default: str = "") -> str:
    env_val = os.environ.get(key)
    if env_val is not None and env_val.strip() != "":
        return env_val.strip()
    dotenv_val = _load_backend_dotenv_value(key)
    if dotenv_val is not None and dotenv_val.strip() != "":
        return dotenv_val.strip()
    return default


def is_production_env() -> bool:
    env_name = _get_setting("ENVIRONMENT", _get_setting("APP_ENV", "")).lower()
    if env_name in ("prod", "production", "staging"):
        return True
    if env_name in ("dev", "development", "local", "test"):
        return False
    debug_raw = _get_setting("DEBUG", "").lower()
    return debug_raw in ("0", "false", "no", "off", "release", "prod", "production")


def get_jwt_secret() -> str:
    val = _get_setting("SECRET_KEY", "")
    if val:
        return val
    return DEFAULT_DEV_SECRET_KEY


def validate_security_config() -> None:
    """Fail fast on insecure defaults when running in production/staging."""
    if not is_production_env():
        return
    secret = get_jwt_secret()
    if not secret or secret == DEFAULT_DEV_SECRET_KEY or len(secret) < MIN_PROD_SECRET_LEN:
        raise RuntimeError(
            "Refusing to start Cover Studio in production with a default or weak SECRET_KEY. "
            f"Configure a strong random SECRET_KEY (>= {MIN_PROD_SECRET_LEN} chars) in environment or music-backend/.env."
        )


def is_auth_required() -> bool:
    raw = _get_setting("COVER_STUDIO_REQUIRE_AUTH", "").lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return is_production_env()


def is_guest_gpu_allowed() -> bool:
    raw = _get_setting("COVER_STUDIO_ALLOW_GUEST_GPU", "").lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return False


_NON_COMMERCIAL_MODEL_MARKERS = (
    "tsumugi-piano-cover",
    "anime-song/",
    "sheetsage",
)


def is_commercial_safe_mode() -> bool:
    """When True, block all CC BY-NC research weights and YouTube yt-dlp downloads."""
    raw = _get_setting("COMMERCIAL_SAFE_MODE", "").lower()
    return raw in ("1", "true", "yes", "on")


def is_youtube_import_allowed() -> bool:
    """YouTube downloading is always disabled in Commercial-Safe mode to avoid ToS/DMCA risk."""
    if is_commercial_safe_mode():
        return False
    raw = _get_setting("ALLOW_YOUTUBE_IMPORT", "true").lower()
    return raw not in ("0", "false", "no", "off")


def is_non_commercial_model(
    model_id: str | None = None,
    spec: str | None = None,
    kind: str | None = None,
) -> bool:
    """Return True if a cover/score checkpoint belongs to CC BY-NC research weights."""
    approved_raw = _get_setting("COMMERCIAL_APPROVED_MODELS", "")
    approved = {item.strip() for item in approved_raw.split(",") if item.strip()}
    if model_id and model_id in approved:
        return False
    haystack = f"{model_id or ''} {spec or ''}".lower()
    if any(marker in haystack for marker in _NON_COMMERCIAL_MODEL_MARKERS):
        return True
    if (kind or "").lower() == "hub":
        return True
    return False


def get_compliance_profile() -> dict:
    """Structured IP / licensing capability profile exposed via GET /api/config."""
    commercial_safe = is_commercial_safe_mode()
    youtube_allowed = is_youtube_import_allowed()
    return {
        "commercial_safe_mode": commercial_safe,
        "mode": "commercial_safe" if commercial_safe else "research_prototype",
        "mode_label": (
            "Commercial-Safe (Thương mại hợp pháp)"
            if commercial_safe
            else "Research Prototype (Học thuật · CC BY-NC)"
        ),
        "youtube_import_allowed": youtube_allowed,
        "nc_weights_allowed": not commercial_safe,
        "features": {
            "byo_midi_projects": True,
            "byo_audio_songscription": True,
            "inline_midi_editor": True,
            "adaptive_difficulty_fingering": True,
            "instant_sheet_music": True,
            "piano_coach_and_share": True,
            "audio_to_piano_nc": not commercial_safe,
            "ai_cover_generation_nc": not commercial_safe,
            "ai_gpu_score_nc": not commercial_safe,
            "youtube_import": youtube_allowed,
        },
        "licenses": {
            "platform_code": "MIT",
            "songscription_asr": "Apache-2.0 (Qwen3-ASR) / MIT (Whisper)",
            "vocal_separation": "MIT (Demucs)",
            "research_piano_weights": "CC BY-NC 4.0 (disabled in commercial-safe mode)",
        },
    }


def get_cors_config() -> tuple[list[str], str | None]:
    """Return (allow_origins, allow_origin_regex) configured from env/dotenv."""
    prod = is_production_env()
    raw = _get_setting("CORS_ALLOWED_ORIGINS", "")
    if raw:
        origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    else:
        origins = [] if prod else list(_DEFAULT_DEV_CORS_ORIGINS)

    if prod:
        origins = [o for o in origins if o.lower() != "null" and o != "*"]
        return origins, None

    allow_null_raw = _get_setting("COVER_STUDIO_ALLOW_NULL_ORIGIN", "true").lower()
    if allow_null_raw in ("1", "true", "yes", "on") and "null" not in origins:
        origins = ["null", *origins]
    return origins, _DEV_LAN_ORIGIN_REGEX


def client_identity(request: Request | None, user: AuthUser | None) -> str:
    if user is not None:
        return f"user:{user.user_id}"
    if request is not None:
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if forwarded:
            return f"ip:{forwarded}"
        if request.client and request.client.host:
            return f"ip:{request.client.host}"
    return "guest"


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter with optional Redis multi-worker sharing."""

    def __init__(self, *, redis_url: str | None = None, namespace: str = "harmony:ratelimit") -> None:
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str], deque[float]] = {}
        self._namespace = namespace.rstrip(":")
        self._redis_client: object | None = None
        url = (redis_url or "").strip()
        if url:
            try:
                import redis

                client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=3, socket_timeout=3)
                client.ping()
                self._redis_client = client
            except Exception:
                self._redis_client = None
        self.limits: dict[str, tuple[int, float]] = {
            "gpu_jobs": (self._read_limit("RATE_LIMIT_GPU_PER_MIN", 20), 60.0),
            "uploads": (self._read_limit("RATE_LIMIT_UPLOAD_PER_MIN", 30), 60.0),
            "public_share": (self._read_limit("RATE_LIMIT_PUBLIC_PER_MIN", 60), 60.0),
        }

    @property
    def backend_name(self) -> str:
        return "redis" if self._redis_client is not None else "memory"

    @staticmethod
    def _read_limit(key: str, default: int) -> int:
        raw = _get_setting(key, "")
        try:
            return max(1, int(raw)) if raw else default
        except ValueError:
            return default

    @staticmethod
    def is_enabled() -> bool:
        raw = _get_setting("COVER_STUDIO_RATE_LIMIT_ENABLED", "true").lower()
        return raw not in ("0", "false", "no", "off")

    def reset(self) -> None:
        with self._lock:
            self._events.clear()

    def _check_redis(self, bucket: str, identity: str, max_calls: int, window_sec: float) -> bool:
        client = self._redis_client
        if client is None:
            return False
        now_sec = time.time()
        cutoff = now_sec - window_sec
        rkey = f"{self._namespace}:{bucket}:{identity}"
        member = f"{now_sec:.6f}:{os.urandom(4).hex()}"
        try:
            pipe = client.pipeline()  # type: ignore[attr-defined]
            pipe.zremrangebyscore(rkey, "-inf", cutoff)
            pipe.zcard(rkey)
            pipe.zrange(rkey, 0, 0, withscores=True)
            _, count, oldest = pipe.execute()
            if int(count) >= max_calls:
                oldest_ts = float(oldest[0][1]) if oldest else now_sec
                retry_after = max(1, int(window_sec - (now_sec - oldest_ts)) + 1)
                raise HTTPException(
                    status_code=429,
                    detail=f"Bạn thao tác quá nhanh. Vui lòng thử lại sau {retry_after} giây.",
                    headers={"Retry-After": str(retry_after)},
                )
            pipe2 = client.pipeline()  # type: ignore[attr-defined]
            pipe2.zadd(rkey, {member: now_sec})
            pipe2.expire(rkey, max(5, int(window_sec) + 5))
            pipe2.execute()
            return True
        except HTTPException:
            raise
        except Exception:
            return False

    def check(self, bucket: str, identity: str, *, now_ts: float | None = None) -> None:
        if not self.is_enabled():
            return
        max_calls, window_sec = self.limits.get(bucket, (60, 60.0))
        if now_ts is None and self._redis_client is not None:
            if self._check_redis(bucket, identity, max_calls, window_sec):
                return
        ts = time.monotonic() if now_ts is None else now_ts
        cutoff = ts - window_sec
        key = (bucket, identity)
        with self._lock:
            q = self._events.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_calls:
                retry_after = max(1, int(window_sec - (ts - q[0])) + 1)
                raise HTTPException(
                    status_code=429,
                    detail=f"Bạn thao tác quá nhanh. Vui lòng thử lại sau {retry_after} giây.",
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(ts)


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def encode_hs256_jwt(payload: dict, secret: str | None = None) -> str:
    """Create an HS256 JWT (primarily used by tests and internal helpers)."""
    key = (secret if secret is not None else get_jwt_secret()).encode("utf-8")
    header_b64 = _b64url_encode(json.dumps({"typ": "JWT", "alg": "HS256"}, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(key, signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str, secret: str | None = None) -> AuthUser:
    """Decode & validate a SimpleJWT-compatible HS256 access token."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise HTTPException(401, "Token xác thực không hợp lệ.")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise HTTPException(401, "Token xác thực bị lỗi định dạng.") from exc

    if header.get("alg") != "HS256":
        raise HTTPException(401, "Thuật toán chữ ký token không được hỗ trợ.")

    key = (secret if secret is not None else get_jwt_secret()).encode("utf-8")
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(key, signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise HTTPException(401, "Chữ ký token không hợp lệ.")

    token_type = str(payload.get("token_type", "access")).lower()
    if token_type != "access":
        raise HTTPException(401, "Chỉ chấp nhận Access Token để gọi API.")

    exp = payload.get("exp")
    if exp is not None:
        try:
            if float(exp) < time.time():
                raise HTTPException(401, "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.")
        except (TypeError, ValueError) as exc:
            raise HTTPException(401, "Thời hạn token không hợp lệ.") from exc

    raw_uid = payload.get("user_id")
    if raw_uid is None:
        raise HTTPException(401, "Token không chứa mã định danh người dùng.")
    try:
        user_id = int(raw_uid)
    except (TypeError, ValueError) as exc:
        raise HTTPException(401, "Mã người dùng trong token không hợp lệ.") from exc

    email = str(payload.get("email") or "").strip()
    role = str(payload.get("role") or "USER").strip().upper()
    return AuthUser(user_id=user_id, email=email, role=role)


def extract_bearer_token(request: Request, *, allow_query_token: bool = False) -> str | None:
    auth_header = request.headers.get("authorization") or request.headers.get("Authorization") or ""
    if auth_header:
        parts = auth_header.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
            return parts[1].strip()
        raise HTTPException(401, "Header Authorization phải có dạng 'Bearer <token>'.")
    if allow_query_token:
        q_token = (request.query_params.get("token") or "").strip()
        if q_token:
            return q_token
    return None


def resolve_request_user(request: Request, *, allow_query_token: bool = False, required: bool | None = None) -> AuthUser | None:
    """Resolve authenticated user from request headers (or optional query token for media streams)."""
    must_auth = is_auth_required() if required is None else required
    token = extract_bearer_token(request, allow_query_token=allow_query_token)
    if not token:
        if must_auth:
            raise HTTPException(401, "Vui lòng đăng nhập để sử dụng tính năng này.")
        return None
    return decode_access_token(token)


def require_admin_user(request: Request) -> AuthUser:
    user = resolve_request_user(request, required=True)
    assert user is not None
    if not user.is_admin:
        raise HTTPException(403, "Chỉ tài khoản Quản trị viên (Admin) mới được phép truy cập.")
    return user


def can_view_owned_item(owner_id: int | None, user: AuthUser | None) -> bool:
    """Return True if `user` can view a resource owned by `owner_id`.

    Legacy/unowned resources (`owner_id is None`) remain visible in shared workspace mode.
    Owned resources are strictly isolated to their owner and Admins.
    """
    if owner_id is None:
        return True
    if user is None:
        return False
    return user.is_admin or user.user_id == int(owner_id)


def assert_resource_access(owner_id: int | None, user: AuthUser | None, resource_label: str = "tài nguyên") -> None:
    """Raise 401/403 if the caller is not allowed to access an owned resource."""
    if owner_id is None:
        return
    if user is None:
        raise HTTPException(401, f"Vui lòng đăng nhập để truy cập {resource_label} này.")
    if user.is_admin or user.user_id == int(owner_id):
        return
    raise HTTPException(403, f"Bạn không có quyền truy cập {resource_label} của tài khoản khác.")


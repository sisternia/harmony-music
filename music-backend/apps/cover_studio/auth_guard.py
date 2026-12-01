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
import time
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request

DEFAULT_DEV_SECRET_KEY = "local-development-only-change-me"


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


def get_jwt_secret() -> str:
    env_val = os.environ.get("SECRET_KEY", "").strip()
    if env_val:
        return env_val
    dotenv_val = _load_backend_dotenv_value("SECRET_KEY")
    if dotenv_val:
        return dotenv_val
    return DEFAULT_DEV_SECRET_KEY


def is_auth_required() -> bool:
    raw = os.environ.get("COVER_STUDIO_REQUIRE_AUTH", "").strip().lower()
    if not raw:
        raw = (_load_backend_dotenv_value("COVER_STUDIO_REQUIRE_AUTH") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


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


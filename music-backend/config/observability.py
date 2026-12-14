"""Structured JSON logging, request tracing middleware & optional Sentry for Django Accounts.

Self-contained under `config/` so the lightweight Accounts container does not import `cover_studio`.
"""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import os
import re
import time
import uuid
from typing import Any

_ctx_request_id: ContextVar[str | None] = ContextVar("accounts_request_id", default=None)
_ctx_user_id: ContextVar[int | None] = ContextVar("accounts_user_id", default=None)

_SAFE_REQ_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_SENSITIVE_KEY_RE = re.compile(
    r"(?:password|passwd|secret|token|authorization|cookie|api[_-]?key|checksum|jwt|otp|verify_code)",
    re.IGNORECASE,
)
_STD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)

_SENTRY_ENABLED = False


def _sanitize_value(value: Any, key_hint: str = "") -> Any:
    if key_hint and _SENSITIVE_KEY_RE.search(key_hint):
        return "[REDACTED]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:1000]
    if isinstance(value, dict):
        return {str(k): _sanitize_value(v, str(k)) for k, v in value.items()}
    return str(value)[:500]


class AccountsJsonFormatter(logging.Formatter):
    """Single-line NDJSON formatter for Django Accounts."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "service": "accounts",
            "environment": os.environ.get("ENVIRONMENT", "development").strip() or "development",
            "logger": record.name,
            "message": record.getMessage(),
        }
        req_id = _ctx_request_id.get()
        if req_id:
            payload["request_id"] = req_id
        user_id = _ctx_user_id.get()
        if user_id is not None:
            payload["user_id"] = user_id
        for k, v in record.__dict__.items():
            if k in _STD_ATTRS or k.startswith("_"):
                continue
            payload[k] = _sanitize_value(v, k)
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = {
                "type": record.exc_info[0].__name__,
                "message": str(record.exc_info[1])[:500] if record.exc_info[1] else "",
                "traceback": self.formatException(record.exc_info)[-4000:],
            }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def init_accounts_sentry() -> bool:
    global _SENTRY_ENABLED
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        _SENTRY_ENABLED = False
        return False
    try:
        import sentry_sdk  # type: ignore[import-not-found]
        from sentry_sdk.integrations.django import DjangoIntegration  # type: ignore[import-not-found]
        from sentry_sdk.integrations.logging import LoggingIntegration  # type: ignore[import-not-found]
    except Exception:
        _SENTRY_ENABLED = False
        return False

    try:
        sample_rate = float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.1") or "0.1")
    except ValueError:
        sample_rate = 0.1
    sample_rate = max(0.0, min(1.0, sample_rate))

    def _before_send(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
        req = event.get("request")
        if isinstance(req, dict) and isinstance(req.get("headers"), dict):
            req["headers"] = _sanitize_value(req["headers"])
        req_id = _ctx_request_id.get()
        if req_id:
            event.setdefault("tags", {})["request_id"] = req_id
        return event

    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT") or os.environ.get("ENVIRONMENT") or "development",
        release=os.environ.get("SENTRY_RELEASE") or os.environ.get("IMAGE_TAG") or None,
        traces_sample_rate=sample_rate,
        integrations=[DjangoIntegration(), LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
        send_default_pii=False,
        before_send=_before_send,
    )
    sentry_sdk.set_tag("service", "accounts")
    _SENTRY_ENABLED = True
    return True


def accounts_observability_status() -> dict[str, Any]:
    raw_fmt = os.environ.get("LOG_FORMAT", "").strip().lower()
    if raw_fmt not in {"json", "text"}:
        env = os.environ.get("ENVIRONMENT", "").strip().lower()
        debug = os.environ.get("DEBUG", "").strip().lower()
        raw_fmt = "json" if (env in {"prod", "production"} or debug in {"0", "false", "no", "off"}) else "text"
    return {
        "log_format": raw_fmt,
        "sentry_enabled": _SENTRY_ENABLED,
    }


class RequestTracingMiddleware:
    """Attach X-Request-ID & X-Response-Time-Ms headers and emit structured HTTP access logs."""

    def __init__(self, get_response):
        self.get_response = get_response
        self._log = logging.getLogger("accounts.http")

    def __call__(self, request):
        raw_id = (request.META.get("HTTP_X_REQUEST_ID") or "").strip()
        req_id = raw_id if _SAFE_REQ_ID_RE.match(raw_id) else f"req-{uuid.uuid4().hex[:12]}"
        request.request_id = req_id
        started = time.monotonic()

        tok_req = _ctx_request_id.set(req_id)
        tok_usr = _ctx_user_id.set(None)
        try:
            response = self.get_response(request)
            user = getattr(request, "user", None)
            uid = getattr(user, "user_id", None) if getattr(user, "is_authenticated", False) else None
            _ctx_user_id.set(uid)

            elapsed_ms = (time.monotonic() - started) * 1000.0
            response["X-Request-ID"] = req_id
            response["X-Response-Time-Ms"] = f"{elapsed_ms:.1f}"

            path = request.path
            status_code = getattr(response, "status_code", 200)
            if not (path in ("/healthz", "/healthz/") and status_code < 400 and elapsed_ms < 2000):
                lvl = logging.ERROR if status_code >= 500 else (logging.WARNING if status_code >= 400 else logging.INFO)
                self._log.log(
                    lvl,
                    "%s %s -> %d (%.1fms)",
                    request.method,
                    path,
                    status_code,
                    elapsed_ms,
                    extra={
                        "event": "http.request",
                        "http_method": request.method,
                        "http_path": path,
                        "http_status": status_code,
                        "duration_ms": round(elapsed_ms, 2),
                        "request_id": req_id,
                        "user_id": uid,
                    },
                )
            return response
        finally:
            _ctx_user_id.reset(tok_usr)
            _ctx_request_id.reset(tok_req)


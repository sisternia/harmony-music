"""Structured JSON logging, request/job tracing, Sentry/Logtail shipping & GPU anomaly alerting.

Designed for Harmony Auralis Cover Studio (FastAPI API + standalone Redis/Postgres workers):
- Zero external runtime dependencies required when running locally (Sentry / Logtail / Webhook
  are opt-in via environment variables and fail-safe if offline or SDK not installed).
- Automatically attaches `request_id`, `job_id`, `worker_id`, and `user_id` via `contextvars`.
- Redacts sensitive keys (tokens, secrets, passwords, cookies, authorization headers) before
  emitting logs or webhook payloads.
- Tracks rolling HTTP latency percentiles (p50/p95/p99), error rates, Prometheus `/metrics`,
  and detects abnormal GPU job durations (both static/audio-scaled SLA bounds and adaptive
  rolling-baseline spikes) as well as job failure spikes.
"""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import math
import os
import re
import sys
import threading
import time
import traceback
from typing import Any, Callable, Iterator
from urllib import request as urlrequest

# --------------------------------------------------------------------------- Context propagation

_ctx_request_id: ContextVar[str | None] = ContextVar("ha_request_id", default=None)
_ctx_user_id: ContextVar[int | None] = ContextVar("ha_user_id", default=None)
_ctx_job_id: ContextVar[str | None] = ContextVar("ha_job_id", default=None)
_ctx_worker_id: ContextVar[str | None] = ContextVar("ha_worker_id", default=None)

_SENSITIVE_KEY_RE = re.compile(
    r"(?:password|passwd|secret|token|authorization|cookie|api[_-]?key|checksum|credit[_-]?card|private[_-]?key)",
    re.IGNORECASE,
)
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")

_STANDARD_LOG_ATTRS = frozenset(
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

_SENTRY_STATE: dict[str, Any] = {
    "initialized": False,
    "enabled": False,
    "service": None,
    "error": None,
}
_LOGGING_CONFIGURED = False
_LOGGING_LOCK = threading.Lock()


def sanitize_request_id(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if _SAFE_REQUEST_ID_RE.match(cleaned):
        return cleaned
    return None


def get_trace_context() -> dict[str, Any]:
    ctx: dict[str, Any] = {}
    req_id = _ctx_request_id.get()
    if req_id:
        ctx["request_id"] = req_id
    user_id = _ctx_user_id.get()
    if user_id is not None:
        ctx["user_id"] = user_id
    job_id = _ctx_job_id.get()
    if job_id:
        ctx["job_id"] = job_id
    worker_id = _ctx_worker_id.get()
    if worker_id:
        ctx["worker_id"] = worker_id
    return ctx


def set_current_user_id(user_id: int | None) -> None:
    _ctx_user_id.set(user_id)


@contextmanager
def bind_trace_context(
    *,
    request_id: str | None = None,
    user_id: int | None = None,
    job_id: str | None = None,
    worker_id: str | None = None,
) -> Iterator[None]:
    tokens: list[tuple[ContextVar[Any], Any]] = []
    if request_id is not None:
        tokens.append((_ctx_request_id, _ctx_request_id.set(request_id)))
    if user_id is not None:
        tokens.append((_ctx_user_id, _ctx_user_id.set(user_id)))
    if job_id is not None:
        tokens.append((_ctx_job_id, _ctx_job_id.set(job_id)))
    if worker_id is not None:
        tokens.append((_ctx_worker_id, _ctx_worker_id.set(worker_id)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)


def redact_sensitive(value: Any, *, key_hint: str = "", depth: int = 0) -> Any:
    """Recursively scrub secrets and enforce JSON-safe primitives."""
    if key_hint and _SENSITIVE_KEY_RE.search(key_hint):
        return "[REDACTED]"
    if depth > 6:
        return str(value)[:240]
    if value is None or isinstance(value, (bool, int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return value
    if isinstance(value, str):
        if len(value) > 2000:
            return value[:2000] + "…"
        return value
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            ks = str(k)
            out[ks] = redact_sensitive(v, key_hint=ks, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple, set)):
        return [redact_sensitive(v, depth=depth + 1) for v in list(value)[:50]]
    return str(value)[:500]


def resolve_log_format() -> str:
    raw = os.environ.get("LOG_FORMAT", "").strip().lower()
    if raw in {"json", "text"}:
        return raw
    env = os.environ.get("ENVIRONMENT", "").strip().lower()
    debug = os.environ.get("DEBUG", "").strip().lower()
    if env in {"prod", "production"} or debug in {"0", "false", "no", "off"}:
        return "json"
    return "text"


def resolve_log_level() -> str:
    raw = os.environ.get("LOG_LEVEL", "INFO").strip().upper()
    if raw in {"DEBUG", "INFO", "WARNING", "WARN", "ERROR", "CRITICAL"}:
        return "WARNING" if raw == "WARN" else raw
    return "INFO"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# --------------------------------------------------------------------------- Formatters & Logtail

class StructuredJsonFormatter(logging.Formatter):
    """Single-line NDJSON formatter enriched with trace context and secret redaction."""

    def __init__(self, service: str = "cover-studio", environment: str | None = None) -> None:
        super().__init__()
        self.service = service
        self.environment = environment or os.environ.get("ENVIRONMENT", "development").strip() or "development"

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "service": self.service,
            "environment": self.environment,
            "logger": record.name,
            "message": record.getMessage(),
        }
        trace = get_trace_context()
        if trace:
            payload.update(trace)

        for key, val in record.__dict__.items():
            if key in _STANDARD_LOG_ATTRS or key.startswith("_"):
                continue
            payload[key] = redact_sensitive(val, key_hint=key)

        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = {
                "type": record.exc_info[0].__name__,
                "message": str(record.exc_info[1])[:500] if record.exc_info[1] else "",
                "traceback": self.formatException(record.exc_info)[-4000:],
            }
        elif record.exc_text:
            payload["exception"] = {"traceback": str(record.exc_text)[-4000:]}

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class CompactTextFormatter(logging.Formatter):
    """Readable single-line local development formatter with request/job correlation."""

    def __init__(self, service: str = "cover-studio") -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%H:%M:%S")
        trace = get_trace_context()
        extras: list[str] = []
        for k in ("request_id", "job_id", "user_id", "worker_id"):
            if k in trace:
                extras.append(f"{k}={trace[k]}")
        for key, val in record.__dict__.items():
            if key in _STANDARD_LOG_ATTRS or key.startswith("_") or key in trace:
                continue
            safe_val = redact_sensitive(val, key_hint=key)
            extras.append(f"{key}={safe_val}")
        suffix = f" | {' '.join(extras)}" if extras else ""
        line = f"{ts} [{record.levelname}] {self.service} {record.name}: {record.getMessage()}{suffix}"
        if record.exc_info and record.exc_info[0] is not None:
            line += "\n" + self.formatException(record.exc_info)
        return line


class LogtailAsyncHandler(logging.Handler):
    """Non-blocking background HTTP log shipper compatible with BetterStack / Logtail."""

    def __init__(
        self,
        source_token: str,
        ingest_url: str = "https://in.logs.betterstack.com/",
        *,
        service: str = "cover-studio",
        min_level: int = logging.INFO,
        max_queue: int = 500,
    ) -> None:
        super().__init__(level=min_level)
        self._token = source_token
        self._url = ingest_url
        self._formatter = StructuredJsonFormatter(service=service)
        self._queue: deque[dict[str, Any]] = deque(maxlen=max_queue)
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._closed = False
        self._thread = threading.Thread(target=self._loop, name="logtail-shipper", daemon=True)
        self._thread.start()

    def emit(self, record: logging.LogRecord) -> None:
        if self._closed:
            return
        try:
            raw = self._formatter.format(record)
            parsed = json.loads(raw)
            parsed["dt"] = parsed.get("timestamp") or _utc_now_iso()
            with self._lock:
                self._queue.append(parsed)
            self._event.set()
        except Exception:
            pass

    def _flush_once(self) -> None:
        batch: list[dict[str, Any]] = []
        with self._lock:
            while self._queue and len(batch) < 40:
                batch.append(self._queue.popleft())
        if not batch:
            return
        body = json.dumps(batch, ensure_ascii=False).encode("utf-8")
        req = urlrequest.Request(
            self._url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._token}",
                "User-Agent": "HarmonyAuralis-Observability/1.0",
            },
        )
        try:
            with urlrequest.urlopen(req, timeout=4.0) as resp:
                resp.read(64)
        except Exception:
            # Never crash the application if remote log ingestion is temporarily unreachable
            pass

    def _loop(self) -> None:
        while not self._closed:
            self._event.wait(timeout=2.0)
            self._event.clear()
            self._flush_once()

    def close(self) -> None:
        self._closed = True
        self._event.set()
        super().close()


def configure_structured_logging(
    service: str = "cover-studio",
    *,
    force: bool = False,
) -> dict[str, Any]:
    """Configure root Python logging with JSON or compact text output (+ optional Logtail)."""
    global _LOGGING_CONFIGURED
    fmt_name = resolve_log_format()
    level_name = resolve_log_level()
    logtail_token = os.environ.get("LOGTAIL_SOURCE_TOKEN", "").strip()
    logtail_url = os.environ.get("LOGTAIL_INGEST_URL", "https://in.logs.betterstack.com/").strip()

    with _LOGGING_LOCK:
        if _LOGGING_CONFIGURED and not force:
            return {
                "format": fmt_name,
                "level": level_name,
                "logtail_enabled": bool(logtail_token),
            }

        root = logging.getLogger()
        root.setLevel(getattr(logging, level_name, logging.INFO))

        # Remove previously installed handlers if reconfiguring
        for handler in list(root.handlers):
            if getattr(handler, "_ha_managed", False) or force:
                root.removeHandler(handler)
                try:
                    handler.close()
                except Exception:
                    pass

        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler._ha_managed = True  # type: ignore[attr-defined]
        stream_handler.setFormatter(
            StructuredJsonFormatter(service=service)
            if fmt_name == "json"
            else CompactTextFormatter(service=service)
        )
        root.addHandler(stream_handler)

        if logtail_token:
            lt_handler = LogtailAsyncHandler(
                logtail_token,
                ingest_url=logtail_url or "https://in.logs.betterstack.com/",
                service=service,
            )
            lt_handler._ha_managed = True  # type: ignore[attr-defined]
            root.addHandler(lt_handler)

        # Keep chatty third-party access loggers quiet so our structured middleware is authoritative
        logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
        _LOGGING_CONFIGURED = True

    return {
        "format": fmt_name,
        "level": level_name,
        "logtail_enabled": bool(logtail_token),
    }


# --------------------------------------------------------------------------- Sentry Integration

def _sentry_before_send(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
    req = event.get("request")
    if isinstance(req, dict):
        headers = req.get("headers")
        if isinstance(headers, dict):
            req["headers"] = redact_sensitive(headers)
    extra = event.get("extra")
    if isinstance(extra, dict):
        event["extra"] = redact_sensitive(extra)
    trace = get_trace_context()
    if trace:
        tags = event.setdefault("tags", {})
        for k in ("request_id", "job_id", "worker_id"):
            if k in trace:
                tags[k] = str(trace[k])
    return event


def init_sentry(service: str = "cover-studio") -> bool:
    """Initialize Sentry SDK if SENTRY_DSN is set. Safe no-op if DSN unset or SDK absent."""
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        _SENTRY_STATE.update({"initialized": True, "enabled": False, "service": service, "error": None})
        return False

    if _SENTRY_STATE.get("initialized") and _SENTRY_STATE.get("enabled") and _SENTRY_STATE.get("service") == service:
        return True

    try:
        import sentry_sdk  # type: ignore[import-not-found]
        from sentry_sdk.integrations.logging import LoggingIntegration  # type: ignore[import-not-found]
    except Exception as exc:
        _SENTRY_STATE.update(
            {"initialized": True, "enabled": False, "service": service, "error": f"sentry-sdk unavailable: {exc}"}
        )
        logging.getLogger("cover_studio.observability").warning(
            "SENTRY_DSN is set but sentry-sdk is not installed (%s)", exc
        )
        return False

    integrations: list[Any] = [LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)]
    try:
        if service == "accounts":
            from sentry_sdk.integrations.django import DjangoIntegration  # type: ignore[import-not-found]

            integrations.append(DjangoIntegration())
        else:
            from sentry_sdk.integrations.fastapi import FastApiIntegration  # type: ignore[import-not-found]
            from sentry_sdk.integrations.starlette import StarletteIntegration  # type: ignore[import-not-found]

            integrations.append(StarletteIntegration())
            integrations.append(FastApiIntegration())
    except Exception:
        pass

    try:
        sample_rate = float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.1") or "0.1")
    except ValueError:
        sample_rate = 0.1
    sample_rate = max(0.0, min(1.0, sample_rate))

    env_name = (
        os.environ.get("SENTRY_ENVIRONMENT", "").strip()
        or os.environ.get("ENVIRONMENT", "").strip()
        or "development"
    )
    release = os.environ.get("SENTRY_RELEASE", "").strip() or os.environ.get("IMAGE_TAG", "").strip() or None

    sentry_sdk.init(
        dsn=dsn,
        environment=env_name,
        release=release,
        traces_sample_rate=sample_rate,
        integrations=integrations,
        send_default_pii=False,
        before_send=_sentry_before_send,
    )
    sentry_sdk.set_tag("service", service)
    _SENTRY_STATE.update({"initialized": True, "enabled": True, "service": service, "error": None})
    return True


def capture_exception(exc: BaseException, *, context: dict[str, Any] | None = None) -> None:
    if not _SENTRY_STATE.get("enabled"):
        return
    try:
        import sentry_sdk  # type: ignore[import-not-found]

        with sentry_sdk.push_scope() as scope:
            for k, v in get_trace_context().items():
                scope.set_tag(k, str(v))
            if context:
                for k, v in redact_sensitive(context).items():
                    scope.set_extra(k, v)
            sentry_sdk.capture_exception(exc)
    except Exception:
        pass


def capture_message(
    message: str,
    *,
    level: str = "warning",
    context: dict[str, Any] | None = None,
) -> None:
    if not _SENTRY_STATE.get("enabled"):
        return
    try:
        import sentry_sdk  # type: ignore[import-not-found]

        with sentry_sdk.push_scope() as scope:
            for k, v in get_trace_context().items():
                scope.set_tag(k, str(v))
            if context:
                for k, v in redact_sensitive(context).items():
                    scope.set_extra(k, v)
            sentry_sdk.capture_message(message, level=level)
    except Exception:
        pass


# --------------------------------------------------------------------------- Alert Webhook Dispatcher

class AlertWebhookDispatcher:
    """Async alert dispatcher supporting Discord, Slack, and generic JSON webhooks with cooldown deduplication."""

    def __init__(
        self,
        webhook_url: str | None = None,
        *,
        cooldown_sec: float | None = None,
        sender: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self._url_override = webhook_url
        self._cooldown_override = cooldown_sec
        self._sender = sender
        self._last_sent: dict[str, float] = {}
        self._lock = threading.Lock()

    @property
    def webhook_url(self) -> str:
        if self._url_override is not None:
            return self._url_override.strip()
        return os.environ.get("ALERT_WEBHOOK_URL", "").strip()

    @property
    def cooldown_sec(self) -> float:
        if self._cooldown_override is not None:
            return max(0.0, float(self._cooldown_override))
        try:
            return max(0.0, float(os.environ.get("ALERT_COOLDOWN_SEC", "300") or "300"))
        except ValueError:
            return 300.0

    @property
    def enabled(self) -> bool:
        return bool(self.webhook_url)

    def build_payload(self, alert: dict[str, Any], url: str) -> dict[str, Any]:
        sev = str(alert.get("severity") or "warning").upper()
        title = str(alert.get("title") or "Harmony Auralis Alert")
        message = str(alert.get("message") or "")
        cat = str(alert.get("category") or "runtime")
        env = os.environ.get("ENVIRONMENT", "development").strip() or "development"
        summary = f"[{sev}] ({env}/{cat}) {title}\n{message}"

        if "discord.com/api/webhooks" in url or "discordapp.com/api/webhooks" in url:
            color_map = {"CRITICAL": 12266064, "WARNING": 13535534, "INFO": 4616542}
            fields = []
            for key, label in (
                ("service", "Service"),
                ("job_id", "Job ID"),
                ("job_kind", "Loại tác vụ"),
                ("compute_backend", "Backend"),
                ("request_id", "Request ID"),
                ("duration_sec", "Thời gian (s)"),
            ):
                val = alert.get(key)
                if val is not None and val != "":
                    fields.append({"name": label, "value": f"`{val}`", "inline": True})
            return {
                "username": "Harmony Auralis Monitor",
                "embeds": [
                    {
                        "title": f"[{sev}] {title}",
                        "description": message[:1800],
                        "color": color_map.get(sev, 13535534),
                        "fields": fields,
                        "timestamp": alert.get("created_at") or _utc_now_iso(),
                    }
                ],
            }

        if "hooks.slack.com" in url:
            return {"text": summary}

        return {
            "event": "harmony_auralis.alert",
            "environment": env,
            "severity": sev.lower(),
            "category": cat,
            "title": title,
            "message": message,
            "alert": redact_sensitive(alert),
        }

    def dispatch(self, alert: dict[str, Any], *, dedupe_key: str | None = None, force: bool = False) -> bool:
        url = self.webhook_url
        if not url:
            return False

        now_m = time.monotonic()
        key = dedupe_key or f"{alert.get('category')}:{alert.get('job_kind')}:{alert.get('compute_backend')}"
        if not force and self.cooldown_sec > 0:
            with self._lock:
                prev = self._last_sent.get(key)
                if prev is not None and (now_m - prev) < self.cooldown_sec:
                    return False
                self._last_sent[key] = now_m
        else:
            with self._lock:
                self._last_sent[key] = now_m

        payload = self.build_payload(alert, url)
        if self._sender is not None:
            try:
                self._sender(url, payload)
                return True
            except Exception:
                return False

        def _post() -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urlrequest.Request(
                url,
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "HarmonyAuralis-AlertBot/1.0",
                },
            )
            try:
                with urlrequest.urlopen(req, timeout=5.0) as resp:
                    resp.read(128)
            except Exception as exc:
                logging.getLogger("cover_studio.observability").warning(
                    "Alert webhook dispatch failed: %s", exc
                )

        threading.Thread(target=_post, name="alert-webhook", daemon=True).start()
        return True


# --------------------------------------------------------------------------- Runtime & GPU Anomaly Monitor

DEFAULT_GPU_SLA_SEC: dict[str, float] = {
    "transcribe": 180.0,
    "generate": 150.0,
    "songscription": 240.0,
    "score": 120.0,
    "style": 300.0,
    "retranscribe": 90.0,
}

DEFAULT_AUDIO_DURATION_FACTOR: dict[str, float] = {
    "transcribe": 1.2,
    "songscription": 1.5,
    "generate": 0.9,
}


def _env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        return default


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * max(0.0, min(1.0, p))
    lo = int(math.floor(idx))
    hi = min(len(ordered) - 1, lo + 1)
    frac = idx - lo
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * frac, 2)


class ObservabilityMonitor:
    """Thread-safe HTTP telemetry, GPU SLA anomaly detector, and Prometheus metrics exporter."""

    def __init__(
        self,
        *,
        usage_store: Any | None = None,
        webhook: AlertWebhookDispatcher | None = None,
        service: str = "cover-studio",
    ) -> None:
        self.service = service
        self._usage = usage_store
        self.webhook = webhook or AlertWebhookDispatcher()
        self._started_mono = time.monotonic()
        self._started_at = _utc_now_iso()
        self._lock = threading.Lock()

        # Rolling HTTP metrics
        self._http_total = 0
        self._http_2xx = 0
        self._http_4xx = 0
        self._http_5xx = 0
        self._http_slow = 0
        self._http_latencies_ms: deque[float] = deque(maxlen=500)
        self._route_stats: dict[str, dict[str, Any]] = {}

        # Rolling job metrics & recent outcome window (for error-rate spike alerts)
        self._jobs_completed = 0
        self._jobs_failed = 0
        self._jobs_cancelled = 0
        self._gpu_anomalies_detected = 0
        self._recent_outcomes: deque[tuple[str, str, float]] = deque(maxlen=20)
        self._consecutive_failures = 0
        self._job_durations_by_kind: dict[str, deque[float]] = {}
        self._stuck_alerted_jobs: set[str] = set()

        # In-memory fallback alert buffer (always kept even if usage_store is absent)
        self._mem_alerts: deque[dict[str, Any]] = deque(maxlen=200)
        self._log = logging.getLogger("cover_studio.observability")

    @property
    def slow_http_ms(self) -> float:
        return _env_float("ALERT_SLOW_HTTP_MS", 5000.0, minimum=100.0)

    @property
    def anomaly_ratio(self) -> float:
        return _env_float("GPU_ANOMALY_RATIO", 2.5, minimum=1.2)

    def sla_threshold_sec(self, job_kind: str, *, audio_duration_sec: float | None = None) -> float:
        kind = (job_kind or "").strip().lower()
        env_key = f"GPU_ALERT_{kind.upper()}_SEC"
        base = _env_float(env_key, DEFAULT_GPU_SLA_SEC.get(kind, 180.0), minimum=1.0)
        if audio_duration_sec is not None and audio_duration_sec > 0:
            factor = DEFAULT_AUDIO_DURATION_FACTOR.get(kind, 0.0)
            if factor > 0:
                base = max(base, float(audio_duration_sec) * factor)
        return round(base, 2)

    def _emit_alert(
        self,
        *,
        severity: str,
        category: str,
        title: str,
        message: str,
        job_id: str | None = None,
        job_kind: str | None = None,
        compute_backend: str | None = None,
        request_id: str | None = None,
        duration_sec: float | None = None,
        expected_max_sec: float | None = None,
        metadata: dict[str, Any] | None = None,
        dedupe_key: str | None = None,
        force_webhook: bool = False,
    ) -> dict[str, Any]:
        clean_meta = redact_sensitive(metadata or {})
        alert: dict[str, Any]
        if self._usage is not None and hasattr(self._usage, "record_system_alert"):
            try:
                alert = self._usage.record_system_alert(
                    severity=severity,
                    category=category,
                    title=title,
                    message=message,
                    service=self.service,
                    job_id=job_id,
                    job_kind=job_kind,
                    compute_backend=compute_backend,
                    request_id=request_id or _ctx_request_id.get(),
                    duration_sec=duration_sec,
                    expected_max_sec=expected_max_sec,
                    metadata=clean_meta,
                )
            except Exception as exc:
                self._log.warning("Could not persist system alert to DB: %s", exc)
                alert = {
                    "id": int(time.time() * 1000),
                    "severity": severity,
                    "category": category,
                    "title": title,
                    "message": message,
                    "service": self.service,
                    "job_id": job_id,
                    "job_kind": job_kind,
                    "compute_backend": compute_backend,
                    "request_id": request_id or _ctx_request_id.get(),
                    "duration_sec": duration_sec,
                    "expected_max_sec": expected_max_sec,
                    "metadata": clean_meta,
                    "acknowledged": False,
                    "acknowledged_by": None,
                    "acknowledged_at": None,
                    "created_at": _utc_now_iso(),
                }
        else:
            alert = {
                "id": int(time.time() * 1000),
                "severity": severity,
                "category": category,
                "title": title,
                "message": message,
                "service": self.service,
                "job_id": job_id,
                "job_kind": job_kind,
                "compute_backend": compute_backend,
                "request_id": request_id or _ctx_request_id.get(),
                "duration_sec": duration_sec,
                "expected_max_sec": expected_max_sec,
                "metadata": clean_meta,
                "acknowledged": False,
                "acknowledged_by": None,
                "acknowledged_at": None,
                "created_at": _utc_now_iso(),
            }

        with self._lock:
            self._mem_alerts.appendleft(alert)

        log_level = logging.ERROR if severity == "critical" else logging.WARNING
        self._log.log(
            log_level,
            "alert.%s: %s — %s",
            category,
            title,
            message,
            extra={
                "event": f"alert.{category}",
                "severity": severity,
                "alert_id": alert.get("id"),
                "job_id": job_id,
                "job_kind": job_kind,
                "compute_backend": compute_backend,
                "duration_sec": duration_sec,
                "expected_max_sec": expected_max_sec,
            },
        )
        capture_message(
            f"[{severity.upper()}] {title}: {message}",
            level="error" if severity == "critical" else "warning",
            context=alert,
        )
        self.webhook.dispatch(alert, dedupe_key=dedupe_key, force=force_webhook)
        return alert

    # ------------------------------------------------------------ HTTP telemetry
    def record_http_request(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        duration_ms: float,
        request_id: str | None = None,
        user_id: int | None = None,
        client_ip: str | None = None,
    ) -> None:
        norm_path = self._normalize_route_path(path)
        is_media_stream = path.endswith(("/audio", "/media", "/download", "/wav", "/mp3"))
        is_slow = duration_ms >= self.slow_http_ms and not is_media_stream
        with self._lock:
            self._http_total += 1
            if 200 <= status_code < 400:
                self._http_2xx += 1
            elif 400 <= status_code < 500:
                self._http_4xx += 1
            elif status_code >= 500:
                self._http_5xx += 1
            if is_slow:
                self._http_slow += 1
            self._http_latencies_ms.append(round(duration_ms, 2))

            route_key = f"{method} {norm_path}"
            st = self._route_stats.get(route_key)
            if st is None:
                if len(self._route_stats) >= 120:
                    # Evict least-hit entry to keep memory bounded
                    cold = min(self._route_stats.items(), key=lambda item: item[1]["count"])[0]
                    del self._route_stats[cold]
                st = {"count": 0, "errors": 0, "total_ms": 0.0, "max_ms": 0.0}
                self._route_stats[route_key] = st
            st["count"] += 1
            if status_code >= 500:
                st["errors"] += 1
            st["total_ms"] += duration_ms
            if duration_ms > st["max_ms"]:
                st["max_ms"] = duration_ms

        skip_noise = path in ("/healthz", "/metrics") and status_code < 400 and not is_slow
        if not skip_noise:
            level = logging.ERROR if status_code >= 500 else (logging.WARNING if is_slow else logging.INFO)
            self._log.log(
                level,
                "%s %s -> %d (%.1fms)",
                method,
                path,
                status_code,
                duration_ms,
                extra={
                    "event": "http.request",
                    "http_method": method,
                    "http_path": path,
                    "http_status": status_code,
                    "duration_ms": round(duration_ms, 2),
                    "client_ip": client_ip,
                    "user_id": user_id,
                    "request_id": request_id,
                },
            )

        if is_slow and status_code < 500:
            self._emit_alert(
                severity="warning",
                category="http_slow",
                title=f"Phản hồi API chậm bất thường ({method} {norm_path})",
                message=f"Yêu cầu {method} {path} mất {duration_ms / 1000:.2f}s (ngưỡng cảnh báo {self.slow_http_ms / 1000:.1f}s).",
                request_id=request_id,
                duration_sec=round(duration_ms / 1000.0, 3),
                expected_max_sec=round(self.slow_http_ms / 1000.0, 2),
                metadata={"method": method, "path": path, "status_code": status_code},
                dedupe_key=f"http_slow:{method}:{norm_path}",
            )

    def record_unhandled_exception(
        self,
        exc: BaseException,
        *,
        method: str,
        path: str,
        request_id: str | None = None,
        user_id: int | None = None,
    ) -> dict[str, Any]:
        capture_exception(exc, context={"method": method, "path": path, "request_id": request_id, "user_id": user_id})
        tb_tail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-1200:]
        return self._emit_alert(
            severity="critical",
            category="http_5xx",
            title=f"Lỗi runtime 500 tại {method} {self._normalize_route_path(path)}",
            message=f"{type(exc).__name__}: {str(exc)[:300]}",
            request_id=request_id,
            metadata={"method": method, "path": path, "exception_type": type(exc).__name__, "traceback_tail": tb_tail},
            dedupe_key=f"http_5xx:{method}:{self._normalize_route_path(path)}:{type(exc).__name__}",
        )

    @staticmethod
    def _normalize_route_path(path: str) -> str:
        # Collapse hex/UUID/numeric segments so route aggregation stays low-cardinality
        parts = []
        for seg in (path or "/").split("/"):
            if not seg:
                continue
            if re.fullmatch(r"\d+", seg) or re.fullmatch(r"[0-9a-fA-F-]{8,}", seg):
                parts.append(":id")
            else:
                parts.append(seg)
        return "/" + "/".join(parts)

    # ------------------------------------------------------------ Job & GPU Anomaly Monitoring
    def record_job_result(
        self,
        *,
        job_id: str,
        job_kind: str,
        status: str,
        duration_sec: float,
        compute_backend: str | None = None,
        owner_id: int | None = None,
        audio_duration_sec: float | None = None,
        error: str | None = None,
    ) -> list[dict[str, Any]]:
        """Record completed/failed/cancelled GPU job and trigger alerts if SLA or error-rate breaches."""
        alerts_fired: list[dict[str, Any]] = []
        dur = max(0.0, float(duration_sec or 0.0))
        backend = compute_backend or "unknown"

        with self._lock:
            self._stuck_alerted_jobs.discard(job_id)
            if status == "done":
                self._jobs_completed += 1
                self._consecutive_failures = 0
                self._recent_outcomes.append((job_id, "done", dur))
                bucket = self._job_durations_by_kind.setdefault(job_kind, deque(maxlen=100))
                bucket.append(dur)
            elif status == "error":
                self._jobs_failed += 1
                self._consecutive_failures += 1
                self._recent_outcomes.append((job_id, "error", dur))
            elif status == "cancelled":
                self._jobs_cancelled += 1

            recent_snapshot = list(self._recent_outcomes)
            consec_fails = self._consecutive_failures

        if status == "done":
            sla_max = self.sla_threshold_sec(job_kind, audio_duration_sec=audio_duration_sec)
            baseline_avg: float | None = None
            baseline_samples = 0
            if self._usage is not None and hasattr(self._usage, "get_job_duration_baseline"):
                try:
                    base_info = self._usage.get_job_duration_baseline(
                        job_kind, backend, exclude_job_id=job_id
                    )
                    baseline_avg = base_info.get("avg_sec")
                    baseline_samples = int(base_info.get("samples") or 0)
                except Exception:
                    baseline_avg = None

            adaptive_limit: float | None = None
            if baseline_avg is not None and baseline_samples >= 5 and baseline_avg >= 1.0:
                adaptive_limit = round(max(10.0, baseline_avg * self.anomaly_ratio), 2)

            breach_sla = dur > sla_max
            breach_adaptive = adaptive_limit is not None and dur > adaptive_limit and dur >= 10.0

            if breach_sla or breach_adaptive:
                with self._lock:
                    self._gpu_anomalies_detected += 1
                effective_limit = sla_max if breach_sla else (adaptive_limit or sla_max)
                severity = "critical" if dur > effective_limit * 1.5 else "warning"
                reason = (
                    f"vượt ngưỡng SLA {sla_max:.0f}s"
                    if breach_sla
                    else f"cao gấp {dur / max(baseline_avg or 1.0, 0.1):.1f}× mức trung bình ({baseline_avg:.1f}s)"
                )
                alerts_fired.append(
                    self._emit_alert(
                        severity=severity,
                        category="gpu_slow",
                        title=f"Thời gian xử lý GPU bất thường ({job_kind})",
                        message=(
                            f"Tác vụ {job_id} ({job_kind} trên {backend}) mất {dur:.1f}s — {reason}."
                        ),
                        job_id=job_id,
                        job_kind=job_kind,
                        compute_backend=backend,
                        duration_sec=round(dur, 3),
                        expected_max_sec=effective_limit,
                        metadata={
                            "owner_id": owner_id,
                            "audio_duration_sec": audio_duration_sec,
                            "sla_max_sec": sla_max,
                            "baseline_avg_sec": baseline_avg,
                            "baseline_samples": baseline_samples,
                            "adaptive_limit_sec": adaptive_limit,
                        },
                        dedupe_key=f"gpu_slow:{job_kind}:{backend}",
                    )
                )

        elif status == "error":
            alerts_fired.append(
                self._emit_alert(
                    severity="warning",
                    category="job_failure",
                    title=f"Tác vụ AI thất bại ({job_kind})",
                    message=f"Tác vụ {job_id} trên {backend} lỗi sau {dur:.1f}s: {(error or 'Không rõ lỗi')[:280]}",
                    job_id=job_id,
                    job_kind=job_kind,
                    compute_backend=backend,
                    duration_sec=round(dur, 3),
                    metadata={"owner_id": owner_id, "error": (error or "")[:500]},
                    dedupe_key=f"job_failure:{job_kind}:{backend}:{job_id}",
                )
            )

            # Check failure spike (>= 3 consecutive errors OR >= 40% errors across >= 5 recent jobs)
            recent_total = len(recent_snapshot)
            recent_errors = sum(1 for _, st, _ in recent_snapshot if st == "error")
            error_rate = (recent_errors / recent_total) if recent_total else 0.0
            if consec_fails >= 3 or (recent_total >= 5 and error_rate >= 0.4):
                alerts_fired.append(
                    self._emit_alert(
                        severity="critical",
                        category="gpu_error_spike",
                        title="Cảnh báo tỷ lệ lỗi GPU/AI tăng đột biến",
                        message=(
                            f"Phát hiện {consec_fails} tác vụ lỗi liên tiếp "
                            f"({recent_errors}/{recent_total} = {error_rate * 100:.0f}% gần đây). "
                            f"Kiểm tra Modal GPU / VRAM / kết nối mạng ngay."
                        ),
                        job_id=job_id,
                        job_kind=job_kind,
                        compute_backend=backend,
                        metadata={
                            "consecutive_failures": consec_fails,
                            "recent_errors": recent_errors,
                            "recent_total": recent_total,
                            "error_rate_pct": round(error_rate * 100, 1),
                        },
                        dedupe_key="gpu_error_spike",
                    )
                )

        return alerts_fired

    def check_active_jobs_for_stalls(self, active_jobs: list[Any]) -> list[dict[str, Any]]:
        """Detect currently running jobs whose wall-clock duration already exceeds their SLA threshold."""
        stalled: list[dict[str, Any]] = []
        now_dt = datetime.now(timezone.utc)
        for job in active_jobs:
            if getattr(job, "state", None) != "running":
                continue
            started_iso = getattr(job, "started", None)
            elapsed = 0.0
            if getattr(job, "_started_mono", None) is not None:
                elapsed = max(0.0, time.monotonic() - float(job._started_mono))
            elif started_iso:
                try:
                    dt = datetime.fromisoformat(str(started_iso).replace("Z", "+00:00"))
                    elapsed = max(0.0, (now_dt - dt).total_seconds())
                except ValueError:
                    elapsed = 0.0
            if elapsed <= 0:
                continue
            limit = self.sla_threshold_sec(getattr(job, "kind", ""))
            if elapsed > limit:
                info = {
                    "job_id": job.id,
                    "job_kind": job.kind,
                    "compute_backend": getattr(job, "compute_backend", None),
                    "elapsed_sec": round(elapsed, 1),
                    "sla_sec": limit,
                    "worker_id": getattr(job, "worker_id", None),
                }
                stalled.append(info)
                should_alert = False
                with self._lock:
                    if job.id not in self._stuck_alerted_jobs:
                        self._stuck_alerted_jobs.add(job.id)
                        should_alert = True
                if should_alert:
                    self._emit_alert(
                        severity="critical",
                        category="gpu_slow",
                        title=f"Tác vụ GPU đang bị treo hoặc chạy quá lâu ({job.kind})",
                        message=(
                            f"Tác vụ {job.id} đã chạy {elapsed:.0f}s (vượt ngưỡng {limit:.0f}s) "
                            f"trên {getattr(job, 'compute_backend', None) or 'backend chưa rõ'}."
                        ),
                        job_id=job.id,
                        job_kind=job.kind,
                        compute_backend=getattr(job, "compute_backend", None),
                        duration_sec=round(elapsed, 1),
                        expected_max_sec=limit,
                        metadata=info,
                        dedupe_key=f"gpu_stall:{job.id}",
                    )
        return stalled

    def send_test_alert(self, *, triggered_by: str) -> dict[str, Any]:
        return self._emit_alert(
            severity="info",
            category="test",
            title="Kiểm thử hệ thống cảnh báo Harmony Auralis",
            message=f"Cảnh báo thử nghiệm được kích hoạt bởi {triggered_by} nhằm xác nhận đường truyền log, DB và webhook.",
            metadata={"triggered_by": triggered_by},
            force_webhook=True,
        )

    # ------------------------------------------------------------ Snapshots & Prometheus Export
    def integrations_status(self) -> dict[str, Any]:
        return {
            "log_format": resolve_log_format(),
            "log_level": resolve_log_level(),
            "sentry_enabled": bool(_SENTRY_STATE.get("enabled")),
            "sentry_error": _SENTRY_STATE.get("error"),
            "logtail_enabled": bool(os.environ.get("LOGTAIL_SOURCE_TOKEN", "").strip()),
            "webhook_enabled": self.webhook.enabled,
            "slow_http_ms": self.slow_http_ms,
            "gpu_anomaly_ratio": self.anomaly_ratio,
            "gpu_sla_thresholds_sec": {
                kind: self.sla_threshold_sec(kind) for kind in DEFAULT_GPU_SLA_SEC
            },
        }

    def snapshot(self, *, active_jobs: list[Any] | None = None, alert_limit: int = 40) -> dict[str, Any]:
        stalled_jobs = self.check_active_jobs_for_stalls(active_jobs or [])
        with self._lock:
            lat = list(self._http_latencies_ms)
            http_total = self._http_total
            http_2xx = self._http_2xx
            http_4xx = self._http_4xx
            http_5xx = self._http_5xx
            http_slow = self._http_slow
            top_routes = sorted(
                (
                    {
                        "route": r,
                        "count": s["count"],
                        "errors": s["errors"],
                        "avg_ms": round(s["total_ms"] / max(1, s["count"]), 2),
                        "max_ms": round(s["max_ms"], 2),
                    }
                    for r, s in self._route_stats.items()
                ),
                key=lambda x: (-x["max_ms"], -x["count"]),
            )[:10]
            jobs_stats = {
                "active_running": sum(1 for j in (active_jobs or []) if getattr(j, "state", None) == "running"),
                "active_queued": sum(1 for j in (active_jobs or []) if getattr(j, "state", None) == "queued"),
                "completed_since_boot": self._jobs_completed,
                "failed_since_boot": self._jobs_failed,
                "cancelled_since_boot": self._jobs_cancelled,
                "gpu_anomalies_since_boot": self._gpu_anomalies_detected,
                "consecutive_failures": self._consecutive_failures,
            }
            mem_alerts = list(self._mem_alerts)[:alert_limit]

        if self._usage is not None and hasattr(self._usage, "list_system_alerts"):
            alerts_payload = self._usage.list_system_alerts(limit=alert_limit)
        else:
            unack = sum(1 for a in mem_alerts if not a.get("acknowledged"))
            alerts_payload = {
                "alerts": mem_alerts,
                "unacknowledged_total": unack,
                "unacknowledged_critical": sum(
                    1 for a in mem_alerts if not a.get("acknowledged") and a.get("severity") == "critical"
                ),
                "unacknowledged_warning": sum(
                    1 for a in mem_alerts if not a.get("acknowledged") and a.get("severity") == "warning"
                ),
            }

        error_rate_pct = round((http_5xx / http_total) * 100.0, 2) if http_total else 0.0
        return {
            "service": self.service,
            "started_at": self._started_at,
            "uptime_sec": round(max(0.0, time.monotonic() - self._started_mono), 1),
            "integrations": self.integrations_status(),
            "http": {
                "total_requests": http_total,
                "status_2xx": http_2xx,
                "status_4xx": http_4xx,
                "status_5xx": http_5xx,
                "slow_requests": http_slow,
                "error_rate_pct": error_rate_pct,
                "latency_ms": {
                    "avg": round(sum(lat) / len(lat), 2) if lat else 0.0,
                    "p50": _percentile(lat, 0.50),
                    "p95": _percentile(lat, 0.95),
                    "p99": _percentile(lat, 0.99),
                    "max": round(max(lat), 2) if lat else 0.0,
                },
                "slowest_routes": top_routes,
            },
            "jobs": jobs_stats,
            "stalled_jobs": stalled_jobs,
            "alerts": alerts_payload["alerts"],
            "alerts_summary": {
                "unacknowledged_total": alerts_payload["unacknowledged_total"],
                "unacknowledged_critical": alerts_payload["unacknowledged_critical"],
                "unacknowledged_warning": alerts_payload["unacknowledged_warning"],
            },
        }

    def render_prometheus(self, *, active_jobs: list[Any] | None = None) -> str:
        snap = self.snapshot(active_jobs=active_jobs, alert_limit=1)
        http = snap["http"]
        jobs = snap["jobs"]
        alerts = snap["alerts_summary"]
        lines = [
            "# HELP harmony_uptime_seconds Process uptime in seconds",
            "# TYPE harmony_uptime_seconds gauge",
            f'harmony_uptime_seconds{{service="{self.service}"}} {snap["uptime_sec"]}',
            "# HELP harmony_http_requests_total Total HTTP requests processed",
            "# TYPE harmony_http_requests_total counter",
            f'harmony_http_requests_total{{service="{self.service}",status_class="2xx"}} {http["status_2xx"]}',
            f'harmony_http_requests_total{{service="{self.service}",status_class="4xx"}} {http["status_4xx"]}',
            f'harmony_http_requests_total{{service="{self.service}",status_class="5xx"}} {http["status_5xx"]}',
            "# HELP harmony_http_latency_ms Rolling HTTP request latency percentiles in milliseconds",
            "# TYPE harmony_http_latency_ms gauge",
            f'harmony_http_latency_ms{{service="{self.service}",quantile="0.50"}} {http["latency_ms"]["p50"]}',
            f'harmony_http_latency_ms{{service="{self.service}",quantile="0.95"}} {http["latency_ms"]["p95"]}',
            f'harmony_http_latency_ms{{service="{self.service}",quantile="0.99"}} {http["latency_ms"]["p99"]}',
            "# HELP harmony_jobs_active Current active GPU/AI jobs by state",
            "# TYPE harmony_jobs_active gauge",
            f'harmony_jobs_active{{state="running"}} {jobs["active_running"]}',
            f'harmony_jobs_active{{state="queued"}} {jobs["active_queued"]}',
            "# HELP harmony_jobs_total Processed GPU/AI jobs since boot",
            "# TYPE harmony_jobs_total counter",
            f'harmony_jobs_total{{status="done"}} {jobs["completed_since_boot"]}',
            f'harmony_jobs_total{{status="error"}} {jobs["failed_since_boot"]}',
            f'harmony_jobs_total{{status="cancelled"}} {jobs["cancelled_since_boot"]}',
            "# HELP harmony_gpu_anomalies_total Abnormal GPU job durations detected since boot",
            "# TYPE harmony_gpu_anomalies_total counter",
            f'harmony_gpu_anomalies_total {jobs["gpu_anomalies_since_boot"]}',
            "# HELP harmony_alerts_unacknowledged Current unacknowledged system alerts",
            "# TYPE harmony_alerts_unacknowledged gauge",
            f'harmony_alerts_unacknowledged{{severity="critical"}} {alerts["unacknowledged_critical"]}',
            f'harmony_alerts_unacknowledged{{severity="warning"}} {alerts["unacknowledged_warning"]}',
            f'harmony_alerts_unacknowledged{{severity="all"}} {alerts["unacknowledged_total"]}',
        ]
        return "\n".join(lines) + "\n"

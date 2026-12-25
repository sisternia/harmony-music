"""Harmony Auralis Cover Studio FastAPI application entrypoint.

Routes are modularized by domain under `cover_studio.routers`:
- `projects.py`      : /healthz, /api/config, /api/engine/unload, /api/projects*, /api/styles*
- `takes.py`         : /api/projects/{pid}/takes*, scoring, instant-score, fingering
- `midi_adaptive.py` : /api/projects/{pid}/midi-repair/*, /api/adaptive-difficulty/*
- `songscriptions.py`: /api/songscriptions*
- `billing_admin.py` : /api/jobs*, /api/usage/*, /api/billing/*, /api/storage/me, /api/admin/*
- `coach_shares.py`  : /api/practice/sessions, /api/shares/*, /api/public/shares/*
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from .auth_guard import get_cors_config, resolve_request_user, validate_security_config
from .engine import Engine
from .observability import (
    bind_trace_context,
    configure_structured_logging,
    init_sentry,
    sanitize_request_id,
    set_current_user_id,
)
from .routers import (
    AppContext,
    attachment as _attachment,
    build_billing_admin_router,
    build_coach_shares_router,
    build_compositions_router,
    build_explore_router,
    build_midi_adaptive_router,
    build_projects_router,
    build_songscriptions_router,
    build_takes_router,
)
from .schemas import (  # noqa: F401 - re-exported for backward compatibility
    API_VERSION,
    AUDIO_EXTS,
    MEDIA_EXTS,
    MIDI_EXTS,
    STUDIO_DEFAULTS,
    AdaptiveArrangeApplyIn,
    AdaptiveArrangeBatchIn,
    AdaptiveArrangePreviewIn,
    AdminRefundApproveIn,
    AdminRefundRejectIn,
    AdminServerStatusIn,
    AdminUserLockIn,
    AdminWalletTopupIn,
    BillingOrderCreateIn,
    ContinueFrom,
    GenerateIn,
    InstantScoreIn,
    MidiRepairApplyIn,
    MidiRepairPreviewIn,
    MidiRepairRevertIn,
    PracticeSessionIn,
    ProjectPatch,
    RefundRequestCreateIn,
    ScoreIn,
    SongscriptionAlignIn,
    SongscriptionPatch,
    SongscriptionRetranscribeIn,
    StyleIn,
    StylePatch,
    TakePatch,
    studio_params,
)
from .storage import MediaStorage
from .youtube import download_youtube_audio  # noqa: F401 - patchable entrypoint for tests


def create_app(
    root: str | Path,
    engine: Engine,
    *,
    storage: MediaStorage | None = None,
    database_url: str | None = None,
    redis_url: str | None = None,
    embedded_worker: bool | None = None,
    worker_concurrency: int | None = None,
    keep_queued_on_shutdown: bool | None = None,
) -> FastAPI:
    configure_structured_logging(service="cover-studio")
    init_sentry(service="cover-studio")
    validate_security_config()
    ctx = AppContext(
        root,
        engine,
        storage=storage,
        database_url=database_url,
        redis_url=redis_url,
        embedded_worker=embedded_worker,
        worker_concurrency=worker_concurrency,
        keep_queued_on_shutdown=keep_queued_on_shutdown,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        reconcile_task: asyncio.Task[None] | None = None
        env_name = os.environ.get("ENVIRONMENT", "").strip().lower()
        try:
            interval_sec = float(os.environ.get("PAYOS_AUTO_RECONCILE_INTERVAL_SEC", "30") or "30")
        except ValueError:
            interval_sec = 30.0
        if env_name != "test" and interval_sec > 0:
            reconcile_log = logging.getLogger("cover_studio.payos_reconciler")

            async def _payos_reconcile_loop() -> None:
                await asyncio.sleep(5.0)
                while True:
                    try:
                        summary = await asyncio.to_thread(
                            ctx.usage.reconcile_pending_payos_orders,
                            max_orders=15,
                            include_recent_expired=False,
                        )
                        if summary.get("paid") or summary.get("expired") or summary.get("cancelled"):
                            reconcile_log.info(
                                "PayOS auto-reconcile updated orders: paid=%s expired=%s cancelled=%s checked=%s",
                                summary.get("paid"),
                                summary.get("expired"),
                                summary.get("cancelled"),
                                summary.get("checked"),
                            )
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        reconcile_log.warning("PayOS auto-reconcile error: %s", exc)
                    await asyncio.sleep(max(10.0, interval_sec))

            reconcile_task = asyncio.create_task(_payos_reconcile_loop())
        try:
            yield
        finally:
            if reconcile_task is not None:
                reconcile_task.cancel()
                try:
                    await reconcile_task
                except asyncio.CancelledError:
                    pass
            ctx.close()

    app = FastAPI(title="Harmony Auralis Cover Studio", lifespan=lifespan)

    @app.middleware("http")
    async def server_maintenance_middleware(request: Request, call_next):
        """Block locked user accounts (403) and non-admin API traffic (503) while server is closed."""
        if request.method != "OPTIONS":
            path = request.url.path
            if path.startswith("/api/"):
                exempt = (
                    path in ("/api/config", "/api/system/status")
                    or path.startswith("/api/admin/")
                    or path.startswith("/api/billing/webhook")
                )
                if not exempt:
                    user = None
                    try:
                        user = resolve_request_user(request, required=False, allow_query_token=True)
                    except HTTPException:
                        user = None

                    if user is not None and not user.is_admin:
                        lock_info = ctx.usage.is_user_locked(user.user_id)
                        if lock_info is not None:
                            return JSONResponse(
                                {
                                    "detail": "Tài khoản của bạn đã bị Quản trị viên tạm khóa. Vui lòng liên hệ hỗ trợ để được mở khóa.",
                                    "code": "ACCOUNT_LOCKED",
                                    "reason": lock_info.get("reason", ""),
                                },
                                status_code=403,
                                headers={"Cache-Control": "no-store"},
                            )

                    server_status = ctx.usage.get_server_status()
                    if server_status.get("is_closed"):
                        is_admin = bool(user and user.is_admin)
                        if not is_admin:
                            return JSONResponse(
                                {
                                    "detail": server_status["message"],
                                    "code": "SERVER_CLOSED",
                                    "server_status": server_status,
                                },
                                status_code=503,
                                headers={"Cache-Control": "no-store", "Retry-After": "120"},
                            )
        return await call_next(request)

    @app.middleware("http")
    async def request_tracing_middleware(request: Request, call_next):
        """Attach X-Request-ID trace context, emit structured HTTP logs, and capture unhandled 500s."""
        req_id = sanitize_request_id(request.headers.get("x-request-id")) or f"req-{uuid.uuid4().hex[:12]}"
        request.state.request_id = req_id
        started = time.monotonic()
        client_ip = (
            (request.headers.get("cf-connecting-ip") or "").strip()
            or (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
            or (request.client.host if request.client else "")
        )
        user_id: int | None = None
        try:
            user_obj = resolve_request_user(request, required=False, allow_query_token=True)
            if user_obj is not None:
                user_id = user_obj.user_id
        except HTTPException:
            user_id = None

        with bind_trace_context(request_id=req_id, user_id=user_id):
            set_current_user_id(user_id)
            try:
                response = await call_next(request)
            except Exception as exc:  # noqa: BLE001
                elapsed_ms = (time.monotonic() - started) * 1000.0
                ctx.monitor.record_unhandled_exception(
                    exc,
                    method=request.method,
                    path=request.url.path,
                    request_id=req_id,
                    user_id=user_id,
                )
                ctx.monitor.record_http_request(
                    method=request.method,
                    path=request.url.path,
                    status_code=500,
                    duration_ms=elapsed_ms,
                    request_id=req_id,
                    user_id=user_id,
                    client_ip=client_ip,
                )
                return JSONResponse(
                    {
                        "detail": "Lỗi hệ thống nội bộ. Vui lòng thử lại sau.",
                        "code": "INTERNAL_SERVER_ERROR",
                        "request_id": req_id,
                    },
                    status_code=500,
                    headers={
                        "X-Request-ID": req_id,
                        "X-Response-Time-Ms": f"{elapsed_ms:.1f}",
                        "Cache-Control": "no-store",
                    },
                )

            elapsed_ms = (time.monotonic() - started) * 1000.0
            response.headers["X-Request-ID"] = req_id
            response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.1f}"
            ctx.monitor.record_http_request(
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=elapsed_ms,
                request_id=req_id,
                user_id=user_id,
                client_ip=client_ip,
            )
            return response

    cors_origins, cors_origin_regex = get_cors_config()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=cors_origin_regex,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Response-Time-Ms"],
    )
    app.state.context = ctx
    app.state.db = ctx.db
    app.state.metadata = ctx.metadata
    app.state.job_store = ctx.job_store
    app.state.runner = ctx.runner
    app.state.engine = ctx.engine
    app.state.usage = ctx.usage
    app.state.monitor = ctx.monitor
    app.state.storage = ctx.media
    app.state.rate_limiter = ctx.rate_limiter

    app.include_router(build_projects_router(ctx))
    app.include_router(build_takes_router(ctx))
    app.include_router(build_midi_adaptive_router(ctx))
    app.include_router(build_songscriptions_router(ctx))
    app.include_router(build_billing_admin_router(ctx))
    app.include_router(build_coach_shares_router(ctx))
    app.include_router(build_explore_router(ctx))
    app.include_router(build_compositions_router(ctx))

    @app.exception_handler(ValueError)
    def value_error(_, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    frontend_dist = Path(__file__).resolve().parents[3] / "music-frontend" / "dist"

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        """Serve built Expo web frontend if present; otherwise redirect to FastAPI /docs."""
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        if not (frontend_dist / "index.html").is_file():
            return RedirectResponse("/docs")
        file = (frontend_dist / path).resolve()
        if path and file.is_file() and file.is_relative_to(frontend_dist.resolve()):
            return FileResponse(file)
        return FileResponse(frontend_dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def create_app_from_env() -> FastAPI:
    """ASGI app factory for multi-worker Uvicorn (`uvicorn --factory cover_studio.app:create_app_from_env`)."""
    from piano_ar.hub import HF_REPOS

    from .engine import REPO_ROOT, TsumugiSetup, find_models, find_score_models

    def _opt_dir(env_name: str, default: Path | None) -> Path | None:
        raw = os.environ.get(env_name)
        if raw is None:
            return default
        raw = raw.strip()
        return Path(raw).resolve() if raw else None

    root = Path(os.environ.get("COVER_STUDIO_ROOT") or (REPO_ROOT / "music-backend" / "projects")).resolve()
    pretrained_dir = _opt_dir("COVER_STUDIO_PRETRAINED_DIR", None)
    checkpoints_dir = _opt_dir("COVER_STUDIO_CHECKPOINTS_DIR", None)
    hub_raw = os.environ.get("COVER_STUDIO_HUB_REPOS", "").strip()
    hub_repos = [r.strip() for r in hub_raw.split(",") if r.strip()] if hub_raw else list(HF_REPOS)
    device = os.environ.get("COVER_STUDIO_DEVICE", "cpu").strip() or "cpu"

    models = find_models(pretrained_dir, checkpoints_dir, hub_repos)
    score_models = find_score_models(pretrained_dir, checkpoints_dir, hub_repos)
    tsumugi = TsumugiSetup.detect(None, None, None)
    engine = Engine(models, device, tsumugi, None, None, score_models)
    return create_app(root, engine)

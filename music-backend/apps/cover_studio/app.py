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

from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from .auth_guard import get_cors_config, resolve_request_user, validate_security_config
from .engine import Engine
from .routers import (
    AppContext,
    attachment as _attachment,
    build_billing_admin_router,
    build_coach_shares_router,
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
        yield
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

    cors_origins, cors_origin_regex = get_cors_config()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=cors_origin_regex,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.context = ctx
    app.state.db = ctx.db
    app.state.metadata = ctx.metadata
    app.state.job_store = ctx.job_store
    app.state.runner = ctx.runner
    app.state.engine = ctx.engine
    app.state.usage = ctx.usage
    app.state.storage = ctx.media
    app.state.rate_limiter = ctx.rate_limiter

    app.include_router(build_projects_router(ctx))
    app.include_router(build_takes_router(ctx))
    app.include_router(build_midi_adaptive_router(ctx))
    app.include_router(build_songscriptions_router(ctx))
    app.include_router(build_billing_admin_router(ctx))
    app.include_router(build_coach_shares_router(ctx))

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

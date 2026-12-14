"""Standalone durable background worker for Harmony Auralis Cover Studio.

Run one or more instances alongside multi-worker FastAPI API containers:
    python -m cover_studio.worker --root /data/projects --concurrency 2

Shares PostgreSQL (`DATABASE_URL`) and Redis (`REDIS_URL`) with the API service so:
- AI / GPU jobs execute outside API HTTP worker RAM.
- Jobs survive API or worker restarts without losing queue state.
- Multiple worker replicas scale horizontally using atomic Redis BZPOPMIN + DB lease claims.
"""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import signal
import sys
import threading

from piano_ar.hub import HF_REPOS

from .auth_guard import validate_security_config
from .engine import REPO_ROOT, Engine, TsumugiSetup, find_models, find_score_models
from .observability import configure_structured_logging, init_sentry
from .routers.context import AppContext

log = logging.getLogger("cover_studio.worker")


def _optional_dir(value: str) -> Path | None:
    return Path(value).resolve() if value else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cover_studio.worker",
        description="Run dedicated Cover Studio background job worker(s) backed by PostgreSQL & Redis.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("COVER_STUDIO_ROOT") or (REPO_ROOT / "music-backend" / "projects")),
        help="Shared projects root directory",
    )
    parser.add_argument("--pretrained-dir", type=_optional_dir, default=_optional_dir(os.environ.get("COVER_STUDIO_PRETRAINED_DIR", "")))
    parser.add_argument("--checkpoints-dir", type=_optional_dir, default=_optional_dir(os.environ.get("COVER_STUDIO_CHECKPOINTS_DIR", "")))
    parser.add_argument("--hub-repo", nargs="*", default=list(HF_REPOS))
    parser.add_argument("--device", default=os.environ.get("COVER_STUDIO_DEVICE", "cpu"))
    parser.add_argument(
        "--concurrency",
        type=int,
        default=int(os.environ.get("COVER_STUDIO_WORKER_CONCURRENCY", "2") or "2"),
        help="Concurrent worker threads per container (use 2-4 with Modal cloud GPU, 1 with local GPU)",
    )
    parser.add_argument("--reap-interval", type=float, default=30.0, help="Seconds between orphaned-lease recovery sweeps")
    args = parser.parse_args(argv)

    configure_structured_logging(service="cover-studio-worker")
    init_sentry(service="cover-studio-worker")

    validate_security_config()
    hub_repos = [repo for repo in args.hub_repo if repo]
    models = find_models(args.pretrained_dir, args.checkpoints_dir, hub_repos)
    score_models = find_score_models(args.pretrained_dir, args.checkpoints_dir, hub_repos)
    tsumugi = TsumugiSetup.detect(None, None, None)
    engine = Engine(models, args.device, tsumugi, None, None, score_models)

    ctx = AppContext(
        args.root,
        engine,
        embedded_worker=True,
        worker_concurrency=max(1, int(args.concurrency)),
        keep_queued_on_shutdown=True,
    )

    log.info(
        "Cover Studio worker started (db=%s, queue=%s, concurrency=%d, root=%s)",
        ctx.db.backend,
        ctx.runner.queue_backend,
        ctx.runner.concurrency,
        ctx.root,
    )

    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        log.info("Received signal %s — draining active jobs gracefully...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    try:
        reap_every = max(5.0, float(args.reap_interval))
        while not stop_event.wait(reap_every):
            try:
                stats = ctx.runner.recover_and_requeue()
                if stats["requeued"] or stats["failed"] or stats["cancelled"]:
                    log.info("Orphan lease recovery sweep: %s", stats)
                ctx.monitor.check_active_jobs_for_stalls(ctx.runner.active_jobs())
            except Exception:
                log.exception("Error during orphan lease recovery sweep")
    finally:
        ctx.close()
        log.info("Cover Studio worker shut down cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


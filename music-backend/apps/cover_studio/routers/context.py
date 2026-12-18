"""Shared runtime state, job orchestration, and media helpers for Cover Studio routers."""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from fastapi import HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from ..auth_guard import (
    AuthUser,
    SlidingWindowRateLimiter,
    assert_resource_access,
    client_identity,
    is_commercial_safe_mode,
    is_guest_gpu_allowed,
    is_production_env,
)
from ..composition_store import CompositionStore
from ..db import Database
from ..engine import Engine
from ..explore_store import ExploreStore
from ..job_store import (
    DurableJobStore,
    RedisJobBroker,
    create_redis_broker_from_env,
    resolve_redis_url,
)
from ..jobs import Job, Runner
from ..metadata_store import StudioMetadataStore
from ..observability import ObservabilityMonitor
from ..project import Project, now, projects
from ..songscription import SongscriptionStore, run_songscription_job
from ..storage import MediaStorage
from ..styles import StyleStore
from ..usage_store import UsageStore, probe_media_duration_sec
from ..youtube import MAX_AUDIO_BYTES


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw not in {"0", "false", "no", "off"}


def _env_int(name: str, default: int, *, minimum: int = 1, maximum: int = 16) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, min(maximum, int(raw)))
    except ValueError:
        return default


def attachment(name: str) -> str:
    return f"attachment; filename*=UTF-8''{quote(name)}"


class AppContext:
    """Centralized state container shared by all Cover Studio domain routers & background workers."""

    def __init__(
        self,
        root: str | Path,
        engine: Engine,
        *,
        storage: MediaStorage | None = None,
        youtube_downloader: Callable[[str, Path], tuple[Path, str]] | None = None,
        database_url: str | None = None,
        redis_url: str | None = None,
        embedded_worker: bool | None = None,
        worker_concurrency: int | None = None,
        keep_queued_on_shutdown: bool | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

        self.db = Database(sqlite_path=self.root / ".usage.db", database_url=database_url)
        self.usage = UsageStore(self.root, db=self.db)
        self.monitor = ObservabilityMonitor(usage_store=self.usage, service="cover-studio")
        self.metadata = StudioMetadataStore(self.db)
        self.job_store = DurableJobStore(self.db)
        self.explore = ExploreStore(self.db, self.root)
        self.compositions = CompositionStore(self.db, self.root)

        resolved_redis = resolve_redis_url(redis_url)
        if redis_url is not None:
            self.redis_broker: RedisJobBroker | None = (
                RedisJobBroker(resolved_redis) if resolved_redis else None
            )
        else:
            self.redis_broker = create_redis_broker_from_env()

        self.engine = engine
        self.styles = StyleStore(self.root, metadata_store=self.metadata)
        self.songscriptions = SongscriptionStore(self.root, metadata_store=self.metadata)
        self.media = storage if storage is not None else MediaStorage(self.root)
        self.rate_limiter = SlidingWindowRateLimiter(redis_url=resolved_redis if self.redis_broker else None)
        self._youtube_downloader = youtube_downloader

        # Mirror any legacy disk JSON metadata into the unified DB idempotently
        self.metadata.sync_from_disk(self.root)

        eff_embedded = (
            _env_bool("COVER_STUDIO_EMBEDDED_WORKER", True)
            if embedded_worker is None
            else bool(embedded_worker)
        )
        eff_concurrency = (
            _env_int("COVER_STUDIO_WORKER_CONCURRENCY", 1)
            if worker_concurrency is None
            else max(1, int(worker_concurrency))
        )
        self.runner = Runner(
            self._handle_job,
            self._on_job_end,
            on_start=self._on_job_start,
            job_store=self.job_store,
            redis_broker=self.redis_broker,
            embedded_worker=eff_embedded,
            concurrency=eff_concurrency,
            keep_queued_on_shutdown=keep_queued_on_shutdown,
        )

        # Recover stale project/style/songscription items without touching items owned by active durable jobs
        active_jobs = self.runner.active_jobs()
        active_transcribe_pids = {j.project for j in active_jobs if j.kind == "transcribe" and j.project}
        active_takes_by_pid: dict[str, set[str]] = {}
        active_sids: set[str] = set()
        active_style_ids: set[str] = set()
        active_comp_ids: set[str] = set()
        for j in active_jobs:
            if j.kind in ("generate", "score") and j.project:
                active_takes_by_pid.setdefault(j.project, set()).update(j.takes)
            elif j.kind == "songscription" and j.takes:
                active_sids.add(j.takes[0])
            elif j.kind == "style" and j.takes:
                active_style_ids.add(j.takes[0])
            elif j.kind in ("compose_song", "compose_lyrics") and j.takes:
                active_comp_ids.add(j.takes[0])

        for p in projects(self.root, metadata_store=self.metadata):
            p.recover(
                active_transcribe=(p.id in active_transcribe_pids),
                active_take_ids=active_takes_by_pid.get(p.id),
            )
        self.styles.recover(active_style_ids=active_style_ids)
        self.songscriptions.recover(active_sids=active_sids)
        self.compositions.recover(active_ids=active_comp_ids)

    def download_youtube_audio(self, url: str, target_dir: Path) -> tuple[Path, str]:
        if self._youtube_downloader is not None:
            return self._youtube_downloader(url, target_dir)
        from .. import app as app_mod

        return app_mod.download_youtube_audio(url, target_dir)

    def close(self) -> None:
        self.runner.close()
        self.media.close()
        if self.redis_broker is not None:
            self.redis_broker.close()
        self.db.close()

    def serve_media(
        self,
        local_path: Path | None,
        *,
        not_found_msg: str,
        media_type: str | None = None,
        filename: str | None = None,
        headers: dict[str, str] | None = None,
        request: Request | None = None,
    ):
        if local_path is None:
            raise HTTPException(404, not_found_msg)
        if not local_path.is_file():
            self.media.ensure_local(local_path)
        direct_proxy = request is not None and request.query_params.get("direct") == "1"
        resolve_url = request is not None and request.query_params.get("resolve") == "1"
        if self.media.is_remote and not direct_proxy:
            presigned = self.media.presigned_url(
                local_path,
                download_name=filename,
                content_type=media_type,
                ensure_uploaded=True,
            )
            if presigned:
                if resolve_url:
                    return JSONResponse(
                        {"url": presigned, "backend": "s3"},
                        headers={"Cache-Control": "no-store"},
                    )
                return RedirectResponse(presigned, status_code=307, headers={"Cache-Control": "no-store"})
        if not local_path.is_file():
            raise HTTPException(404, not_found_msg)
        if resolve_url:
            return JSONResponse({"url": None, "backend": "local"}, headers={"Cache-Control": "no-store"})
        resp_headers = dict(headers or {})
        if filename and "Content-Disposition" not in resp_headers:
            resp_headers["Content-Disposition"] = attachment(filename)
        return FileResponse(local_path, media_type=media_type, headers=resp_headers or None)

    def detect_compute_backend(self) -> str:
        try:
            from ..modal_client import is_modal_enabled

            if is_modal_enabled():
                return "modal-l4"
        except Exception:
            pass
        try:
            dev = str(self.engine.describe().get("device") or "").lower()
            if "cuda" in dev:
                return "local-cuda"
        except Exception:
            pass
        return "local-cpu"

    def can_isolate_vocals(self) -> bool:
        return self.engine.tsumugi is not None or self.detect_compute_backend() == "modal-l4"

    def can_transcribe_audio(self) -> bool:
        return (not is_commercial_safe_mode()) and self.can_isolate_vocals()

    def open_project(self, pid: str, user: AuthUser | None = None, *, check_access: bool = False) -> Project:
        d = self.root / pid
        if pid in ("", ".", "..") or Path(pid).name != pid:
            raise HTTPException(404, f"Không tìm thấy dự án: {pid}")
        if not (d / "project.json").is_file() and self.metadata.get_project(pid) is None:
            raise HTTPException(404, f"Không tìm thấy dự án: {pid}")
        try:
            proj = Project(d, metadata_store=self.metadata)
        except FileNotFoundError as exc:
            raise HTTPException(404, f"Không tìm thấy dự án: {pid}") from exc
        if check_access:
            assert_resource_access(proj.data.get("owner_id"), user, "dự án")
        return proj

    def find_take(self, p: Project, tid: str) -> dict:
        try:
            return p.take(tid)
        except KeyError as e:
            raise HTTPException(404, f"Không tìm thấy bản phối: {tid}") from e

    def _handle_job(self, job: Job) -> None:
        def progress(value: float | None, message: str) -> None:
            job.sync_progress(value, message)

        if job.kind == "compose_lyrics":
            from ..modal_client import ModalConfigurationError, is_modal_enabled, modal_generate_lyrics
            from ..song_composer import count_lyric_lines

            cid = job.takes[0]
            comp = self.compositions.update(cid, state="writing_lyrics", error=None)
            progress(0.08, "Đang kết nối GPU đám mây Qwen 3…")
            job.add_log(f"Bắt đầu viết {comp['line_count']} câu lời bằng Qwen 3 ({comp['language']}).")
            if not is_modal_enabled():
                raise ModalConfigurationError(
                    "Tính năng viết lời AI (Qwen 3) cần bật Modal GPU (USE_MODAL_GPU=true và MODAL_TOKEN_ID/SECRET)."
                )

            def _on_lyrics_wait(elapsed: float) -> None:
                if elapsed < 25:
                    progress(0.22, f"Đang khởi động GPU Qwen 3 ({int(elapsed)}s)…")
                elif elapsed < 90:
                    progress(0.55, f"Đang tải/chạy Qwen 3 để sáng tác lời ({int(elapsed)}s)…")
                else:
                    progress(0.82, f"Qwen 3 đang hoàn thiện bố cục & số câu ({int(elapsed)}s)…")

            outline = comp.get("lyrics_text") or ""
            section_tags = []
            if not comp.get("instrumental") and count_lyric_lines(outline) == 0:
                section_tags = [line.strip() for line in outline.splitlines() if line.strip()]
            lyrics_res = modal_generate_lyrics(
                topic=comp.get("topic") or ("" if section_tags else comp.get("title") or "Giai điệu bình yên"),
                section_tags=section_tags,
                language=str(comp.get("language") or "vi"),
                line_count=int(comp.get("line_count") or 12),
                genre=str(comp.get("genre") or "ballad"),
                mood=str(comp.get("mood") or "emotional"),
                vocal_style=str(comp.get("vocal_style") or "female_warm"),
                instrumental=bool(comp.get("instrumental")),
                duration_sec=int(comp.get("duration_sec") or 90),
                should_stop=job._stop.is_set,
                on_wait=_on_lyrics_wait,
            )
            next_state = "done" if comp.get("has_audio") else "draft"
            self.compositions.update(
                cid,
                state=next_state,
                error=None,
                title=str(lyrics_res.get("title") or comp["title"]),
                line_count=int(lyrics_res.get("line_count", 0)),
                bpm=int(lyrics_res.get("bpm") or comp.get("bpm") or 90),
                key_label=str(lyrics_res.get("key_label") or comp.get("key_label") or "C major"),
                chords=list(lyrics_res.get("chords") or comp.get("chords") or []),
                style_tags=str(lyrics_res.get("style_tags") or comp.get("style_tags") or ""),
                lyrics_text=str(lyrics_res.get("lyrics_text") or ""),
                sections=list(lyrics_res.get("sections") or []),
                lyrics_model=str(lyrics_res.get("model_id") or "Qwen/Qwen3-8B"),
            )
            progress(1.0, "Hoàn tất viết lời bài hát!")
            job.add_log(f"Hoàn tất viết {lyrics_res.get('line_count', 0)} câu lời bằng Qwen 3.")
            return

        if job.kind == "compose_song":
            from ..modal_client import ModalConfigurationError, is_modal_enabled, modal_generate_song
            from ..song_composer import build_composition_piano_midi

            cid = job.takes[0]
            comp = self.compositions.update(cid, state="running", error=None)
            progress(0.08, "Đang kết nối GPU đám mây ACE-Step 1.5…")
            job.add_log(f"Bắt đầu sinh bản nhạc '{comp['title']}' ({comp['duration_sec']}s, {comp['bpm']} BPM).")
            if not is_modal_enabled():
                raise ModalConfigurationError(
                    "Tính năng sinh nhạc AI (ACE-Step 1.5) cần bật Modal GPU (USE_MODAL_GPU=true và MODAL_TOKEN_ID/SECRET)."
                )

            def _on_wait(elapsed: float) -> None:
                if elapsed < 25:
                    progress(0.18, f"Đang khởi động GPU ACE-Step 1.5 ({int(elapsed)}s)…")
                elif elapsed < 90:
                    progress(0.45, f"AI đang sáng tác giai điệu, hòa âm & giọng hát ({int(elapsed)}s)…")
                else:
                    progress(0.75, f"Đang tinh chỉnh bản phối & nén âm thanh ({int(elapsed)}s)…")

            result = modal_generate_song(
                caption=comp.get("style_tags") or "",
                lyrics=comp.get("lyrics_text") or "[Instrumental]",
                duration_sec=float(comp.get("duration_sec") or 90),
                vocal_language=str(comp.get("language") or "vi"),
                bpm=int(comp.get("bpm") or 90),
                keyscale=str(comp.get("key_label") or ""),
                instrumental=bool(comp.get("instrumental")),
                seed=int(comp.get("seed") if comp.get("seed") is not None else -1),
                audio_format="mp3",
                should_stop=job._stop.is_set,
                on_wait=_on_wait,
            )
            progress(0.88, "Đang lưu tệp âm thanh & tạo bản đệm Piano tương tác…")
            comp_dir = self.compositions.item_dir(cid)
            comp_dir.mkdir(parents=True, exist_ok=True)
            ext = str(result.get("audio_ext") or ".mp3").lower()
            if not ext.startswith("."):
                ext = f".{ext}"
            audio_fname = f"song{ext}"
            audio_file = comp_dir / audio_fname
            audio_file.write_bytes(result["audio_bytes"])

            actual_dur = float(result.get("duration_sec") or comp.get("duration_sec") or 90.0)
            final_bpm = int(result.get("bpm") or comp.get("bpm") or 90)
            final_key = str(result.get("keyscale") or comp.get("key_label") or "C major").strip() or "C major"
            midi_fname = "piano_guide.mid"
            midi_file = comp_dir / midi_fname
            build_composition_piano_midi(
                midi_file,
                bpm=final_bpm,
                key_label=final_key,
                chords=list(comp.get("chords") or []),
                duration_sec=actual_dur,
                genre=str(comp.get("genre") or "ballad"),
                seed_text=f"{cid}:{comp.get('title')}:{result.get('seed', 0)}",
            )

            self.compositions.update(
                cid,
                state="done",
                error=None,
                audio_filename=audio_fname,
                piano_midi_filename=midi_fname,
                actual_duration_sec=actual_dur,
                bpm=final_bpm,
                key_label=final_key,
                seed=int(result.get("seed", comp.get("seed", -1))),
                music_model=str(result.get("model_id") or "ACE-Step/Ace-Step1.5"),
            )
            progress(1.0, "Hoàn tất sáng tác bản nhạc!")
            job.add_log(f"Hoàn tất sinh âm thanh ({actual_dur:.1f}s) và bản đệm Piano.")
            return

        if job.kind == "songscription":
            sid = job.takes[0]
            meta = self.songscriptions.get(sid)
            chords = None
            if meta.get("project_id"):
                try:
                    from ..midi_view import source_view

                    proj = self.open_project(meta["project_id"])
                    if proj.has_source:
                        chords = source_view(proj.source_path).get("chords")
                except Exception:
                    chords = None
            run_songscription_job(self.songscriptions, self.engine, sid, chords, progress, job._stop.is_set, job.add_log)
            return

        if job.kind == "style":
            style = self.styles.update(job.takes[0], state="running", error=None)
            favorites = []
            for ref in style["takes"]:
                try:
                    project = self.open_project(ref["project"])
                    favorites.append((project, project.take(ref["take"])))
                except (HTTPException, KeyError):
                    job.add_log(f"Không tìm thấy nên bỏ qua: {ref['project']} {ref['take']}")
            result = self.engine.train_style(
                style["model"]["id"], favorites, style["init"], progress, job._stop.is_set, job.add_log
            )
            self.styles.update(job.takes[0], state="done", trained=now(), **result)
            return

        p = self.open_project(job.project)
        if job.kind == "transcribe":
            p.update(transcribe={"state": "running", "error": None})
            live = self.runner.make_live_tracker(job)

            def log_line(line: str) -> None:
                job.add_log(line)
                live.on_log(line)

            self.engine.transcribe(p, progress, job._stop.is_set, log_line, live.on_live)
        elif job.kind == "score":
            take_id = job.takes[0]
            p.update_take(take_id, score={**p.take(take_id)["score"], "state": "running", "error": None})
            measures = self.engine.score(p, take_id, progress, job._stop.is_set, job.add_log)
            p.update_take(
                take_id, score={**p.take(take_id)["score"], "state": "done", "measures": measures, "created": now()}
            )
        else:
            style = p.take(job.takes[0])["params"].get("style")
            vector = None
            if style:
                try:
                    vector = self.styles.get(style).get("vector")
                except KeyError:
                    vector = None
                if vector is None:
                    raise ValueError("Không tìm thấy vector phong cách (có thể đã bị xóa hoặc chưa học xong).")
            self.engine.generate(p, job.takes, progress, job._stop.is_set, job.add_log, style=vector)

    def _on_job_start(self, job: Job) -> None:
        self.usage.mark_started(job.id, compute_backend=job.compute_backend)
        logging.getLogger("cover_studio.jobs").info(
            "job.started kind=%s backend=%s",
            job.kind,
            job.compute_backend or "unknown",
            extra={
                "event": "job.started",
                "job_id": job.id,
                "job_kind": job.kind,
                "project_id": job.project,
                "compute_backend": job.compute_backend,
                "owner_id": job.owner_id,
                "worker_id": job.worker_id,
                "priority": job.priority,
                "attempts": job.attempts,
            },
        )

    def _on_job_end(self, job: Job) -> None:
        self.usage.mark_finished(
            job_id=job.id,
            status=job.state,
            duration_sec=job.duration_sec,
            compute_backend=job.compute_backend,
            error=job.error,
        )
        job_log = logging.getLogger("cover_studio.jobs")
        lvl = logging.ERROR if job.state == "error" else logging.INFO
        job_log.log(
            lvl,
            "job.%s kind=%s backend=%s duration=%.2fs",
            job.state,
            job.kind,
            job.compute_backend or "unknown",
            float(job.duration_sec or 0.0),
            extra={
                "event": f"job.{job.state}",
                "job_id": job.id,
                "job_kind": job.kind,
                "project_id": job.project,
                "compute_backend": job.compute_backend,
                "owner_id": job.owner_id,
                "worker_id": job.worker_id,
                "duration_sec": job.duration_sec,
                "error": job.error,
            },
        )
        try:
            audio_dur = self.usage.get_job_audio_duration(job.id)
            self.monitor.record_job_result(
                job_id=job.id,
                job_kind=job.kind,
                status=job.state,
                duration_sec=job.duration_sec,
                compute_backend=job.compute_backend,
                owner_id=job.owner_id,
                audio_duration_sec=audio_dur,
                error=job.error,
            )
        except Exception:
            job_log.exception("Failed to evaluate observability monitor for job %s", job.id)
        if job.kind in ("compose_song", "compose_lyrics"):
            try:
                comp = self.compositions.get(job.takes[0])
            except KeyError:
                return
            if comp.get("state") in ("queued", "running", "writing_lyrics"):
                state = "cancelled" if job.state == "cancelled" else "error"
                self.compositions.update(comp["id"], state=state, error=job.error)
            elif job.state == "done":
                self.media.sync_dir_async(self.compositions.item_dir(comp["id"]))
            return
        if job.kind == "songscription":
            try:
                item = self.songscriptions.get(job.takes[0])
            except KeyError:
                return
            if item.get("state") in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                self.songscriptions.update(item["id"], state=state, error=job.error)
            elif job.state == "done":
                self.media.sync_dir_async(self.songscriptions.dir / item["id"])
                sha1 = item.get("audio_sha1")
                if sha1:
                    if self.songscriptions.cache.has_vocal(str(sha1)):
                        self.media.put_file_async(self.songscriptions.cache.vocal_path(str(sha1)))
                    inst = self.songscriptions.cache.existing_instrumental_path(str(sha1), require_studio_stem=False)
                    if inst is not None:
                        self.media.put_file_async(inst)
            return
        if job.kind == "style":
            try:
                style = self.styles.get(job.takes[0])
            except KeyError:
                return
            if style["state"] in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                self.styles.update(style["id"], state=state, error=job.error)
            return
        try:
            p = self.open_project(job.project)
        except HTTPException:
            return
        if job.kind == "transcribe":
            state = {"done": "done", "cancelled": "cancelled"}.get(job.state, "error")
            p.update(transcribe={"state": state, "error": job.error})
            if state == "done":
                self.media.sync_dir_async(p.dir)
            return
        if job.kind == "score":
            try:
                score = p.take(job.takes[0]).get("score") or {}
            except KeyError:
                return
            if score.get("state") in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                p.update_take(job.takes[0], score={**score, "state": state, "error": job.error})
            elif job.state == "done":
                self.media.sync_dir_async(p.take_dir(job.takes[0]))
            return
        for take_id in job.takes:
            try:
                take = p.take(take_id)
            except KeyError:
                continue
            if take["state"] in ("queued", "running"):
                state = "cancelled" if job.state == "cancelled" else "error"
                p.update_take(take_id, state=state, error=job.error)
            elif job.state == "done":
                self.media.sync_dir_async(p.take_dir(take_id))

    def submit_tracked_job(
        self,
        kind: str,
        project_id: str,
        takes: list[str] | None = None,
        *,
        user: AuthUser | None = None,
        count: int = 1,
        audio_duration_sec: float | None = None,
        request: Request | None = None,
    ) -> Job:
        backend = self.detect_compute_backend()
        if user is None and (backend == "modal-l4" or is_production_env()) and not is_guest_gpu_allowed():
            raise HTTPException(
                401,
                "Vui lòng đăng nhập để sử dụng tác vụ AI / GPU đám mây.",
            )
        self.rate_limiter.check("gpu_jobs", client_identity(request, user))
        job_id = uuid.uuid4().hex[:12]
        ent = self.usage.get_user_entitlements(user)
        queue_priority = int(ent.get("queue_priority") or 0)
        self.usage.reserve_credits(
            job_id=job_id,
            user=user,
            job_kind=kind,
            project_id=project_id,
            compute_backend=backend,
            count=count,
            audio_duration_sec=audio_duration_sec,
        )
        return self.runner.submit(
            kind,
            project_id,
            takes,
            job_id=job_id,
            owner_id=user.user_id if user else None,
            compute_backend=backend,
            priority=queue_priority,
        )

    def detail(self, p: Project) -> dict:
        data = p.data
        jobs = self.runner.jobs(p.id)
        live, scoring = {}, {}
        for job in jobs:
            if job.active and job.kind == "generate":
                for take_id in job.takes:
                    live[take_id] = job
            elif job.active and job.kind == "score":
                scoring[job.takes[0]] = job
        takes = []
        for take in p.takes():
            job = live.get(take["id"])
            if job is not None:
                take = {**take, "job": job.id, "progress": job.progress, "message": job.message}
            job = scoring.get(take["id"])
            if job is not None and take.get("score"):
                score = {**take["score"], "job": job.id, "progress": job.progress, "message": job.message}
                take = {**take, "score": score}
            takes.append(take)
        transcribe = data.get("transcribe")
        job = next((j for j in jobs if j.kind == "transcribe"), None)
        if transcribe is not None and job is not None:
            transcribe = {**transcribe, "job": job.id, "message": job.message, "log": job.log[-80:]}
            if job.active:
                transcribe["state"] = job.state
        return {
            "id": p.id,
            "title": data["title"],
            "created": data["created"],
            "owner_id": data.get("owner_id"),
            "owner_email": data.get("owner_email"),
            "audio": p.audio_path.name if p.audio_path else None,
            "source": data.get("source") if p.has_source else None,
            "transcribe": transcribe,
            "takes": takes,
            "busy": any(j.active for j in jobs),
        }

    def summary(self, p: Project) -> dict:
        data = p.data
        takes = p.takes()
        return {
            "id": p.id,
            "title": data["title"],
            "created": data["created"],
            "owner_id": data.get("owner_id"),
            "owner_email": data.get("owner_email"),
            "audio": p.audio_path.name if p.audio_path else None,
            "has_source": p.has_source,
            "transcribe": data.get("transcribe"),
            "takes": len(takes),
            "favorites": sum(t.get("favorite", False) for t in takes),
            "busy": bool(self.runner.active_for(p.id)),
        }

    def save_upload(self, upload: UploadFile, exts: tuple[str, ...]) -> Path:
        name = Path(upload.filename or "").name
        if Path(name).suffix.lower() not in exts:
            raise HTTPException(400, f"Định dạng tệp không được hỗ trợ ({' / '.join(exts)}): {name}")
        path = self.root / ".uploads" / uuid.uuid4().hex / name
        path.parent.mkdir(parents=True)
        size = 0
        try:
            with open(path, "wb") as f:
                while chunk := upload.file.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_AUDIO_BYTES:
                        raise HTTPException(413, "File phải nhỏ hơn 100 MB.")
                    f.write(chunk)
        except BaseException:
            shutil.rmtree(path.parent, ignore_errors=True)
            raise
        return path

    def submit_transcribe(self, p: Project, user: AuthUser | None = None) -> Job:
        if is_commercial_safe_mode():
            raise HTTPException(
                403,
                "Chế độ Commercial-Safe đang bật: tính năng tách nốt âm thanh bằng trọng số nghiên cứu (CC BY-NC 4.0) tạm khóa. Hãy tải lên tệp MIDI hợp pháp để chỉnh sửa, chuyển soạn 4 trình độ và luyện tập.",
            )
        if not self.can_transcribe_audio():
            raise HTTPException(
                400,
                "Chưa cài đặt bộ tách nốt tsumugi và chưa bật Modal GPU nên không thể phân tích âm thanh (hãy tải kèm tệp MIDI).",
            )
        audio_dur = probe_media_duration_sec(p.audio_path)
        job = self.submit_tracked_job("transcribe", p.id, user=user, audio_duration_sec=audio_dur)
        p.update(transcribe={"state": "queued", "error": None})
        return job


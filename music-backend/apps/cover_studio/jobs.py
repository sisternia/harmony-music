"""Durable priority job runner supporting embedded, multi-worker, and Redis + PostgreSQL modes.

Preserves full backward compatibility with single-process/unit-test callers while decoupling
job queues and state from process RAM whenever `DurableJobStore` and/or `RedisJobBroker`
are attached.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .job_store import (
    DEFAULT_LEASE_SEC,
    DurableJobStore,
    RedisJobBroker,
    default_worker_id,
)
from .observability import bind_trace_context, capture_exception
from .project import now

log = logging.getLogger(__name__)

MAX_LOG_LINES = 300
KEEP_FINISHED = 200
_SYNC_MIN_INTERVAL_SEC = 0.35


# 採譜の段階をログの行から見分ける (tsumugi の出力の書き出し)
_STAGES = (
    ("Separating stems", "separate"),
    ("Transcribing stem", "transcribe"),
    ("Refin", "refine"),
    ("elocity", "velocity"),
    ("beat, chord", "beat"),
)


class LiveTranscription:
    """採譜中に worker から届くノートと進み具合。events は届いた順の [id, stem, start, end, pitch, final] で、
    画面は since (前回までに受け取った数) から後ろだけを取りに来る。同じ id は伸びていく途中のノートの更新"""

    def __init__(self, *, on_snapshot: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.events: list[list] = []
        self.stems: dict[str, dict] = {}  # ステム名 -> {"duration", "pos", "done"} (届いた順)
        self.stage: str | None = None
        # 今の段階の進み具合 {"done", "total"}。段階が変わったら None に戻す
        self.progress: dict | None = None
        self._lock = threading.Lock()
        self._on_snapshot = on_snapshot
        self._last_publish = 0.0

    def _stem(self, name: str) -> dict:
        return self.stems.setdefault(name, {"duration": 0.0, "pos": 0.0, "done": False})

    def _maybe_publish(self, *, force: bool = False) -> None:
        if self._on_snapshot is None:
            return
        now_m = time.monotonic()
        if not force and (now_m - self._last_publish) < 0.3:
            return
        self._last_publish = now_m
        snap = {
            "seq": len(self.events),
            "events": list(self.events),
            "stems": [{"stem": name, **info} for name, info in self.stems.items()],
            "stage": self.stage,
            "progress": self.progress,
        }
        try:
            self._on_snapshot(snap)
        except Exception:
            pass

    def on_live(self, kind: str, data: dict) -> None:
        with self._lock:
            stem = str(data.get("stem", ""))
            force = False
            if kind == "stem":
                self.stems[stem] = {"duration": float(data.get("duration", 0.0)), "pos": 0.0, "done": False}
                self.stage = "transcribe"
                self.progress = None  # 分離は終わっている
                force = True
            elif kind == "progress":
                self.stage = str(data.get("stage") or self.stage or "")
                self.progress = {"done": int(data.get("done", 0)), "total": int(data.get("total", 0))}
            elif kind == "notes":
                info = self._stem(stem)
                info["pos"] = max(info["pos"], float(data.get("pos", 0.0)))
                for note_id, start, end, pitch, final in data.get("notes", []):
                    self.events.append([note_id, stem, start, end, pitch, final])
            elif kind == "stem_done":
                info = self._stem(stem)
                info["done"], info["pos"] = True, info["duration"]
                force = True
            self._maybe_publish(force=force)

    def on_log(self, line: str) -> None:
        with self._lock:  # on_live / since と揃える (中途半端な組を返さない)
            for prefix, stage in _STAGES:
                if prefix in line:
                    if stage != self.stage:
                        self.progress = None  # 別の段階に移ったら前の段階の進み具合は捨てる
                    self.stage = stage
                    self._maybe_publish(force=True)
                    return

    def flush(self) -> None:
        with self._lock:
            self._maybe_publish(force=True)

    def since(self, start: int) -> dict:
        with self._lock:
            start = max(0, min(start, len(self.events)))
            return {
                "seq": len(self.events),
                "events": self.events[start:],
                "stems": [{"stem": name, **info} for name, info in self.stems.items()],
                "stage": self.stage,
                "progress": self.progress,
            }


@dataclass
class Job:
    id: str
    kind: str  # transcribe | generate | score | style | lyrics | songscription
    project: str
    takes: list[str] = field(default_factory=list)
    state: str = "queued"  # queued | running | done | error | cancelled
    progress: float | None = None  # 0..1 (分からなければ None)
    message: str = ""
    error: str | None = None
    log: list[str] = field(default_factory=list)
    created: str = field(default_factory=now)
    started: str | None = None
    finished: str | None = None
    owner_id: int | None = None
    compute_backend: str | None = None
    priority: int = 0
    duration_sec: float = 0.0
    worker_id: str | None = None
    modal_call_id: str | None = None
    attempts: int = 0
    _started_mono: float | None = field(default=None, repr=False, compare=False)
    _stop: threading.Event = field(default_factory=threading.Event, repr=False, compare=False)
    _ended: threading.Event = field(default_factory=threading.Event, repr=False, compare=False)
    # 採譜の途中経過 (LiveTranscription)。大きいので to_dict には入れず、別の API で差分だけ返す
    _live: LiveTranscription | None = field(default=None, repr=False, compare=False)
    _on_sync: Callable[[Job], None] | None = field(default=None, repr=False, compare=False)
    _last_sync_mono: float = field(default=0.0, repr=False, compare=False)

    @property
    def active(self) -> bool:
        return self.state in ("queued", "running")

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if not k.startswith("_")}

    def sync_progress(self, progress: float | None, message: str, *, force: bool = False) -> None:
        self.progress = progress
        self.message = message
        self._maybe_sync(force=force)

    def add_log(self, line: str) -> None:
        self.log.append(line)
        del self.log[:-MAX_LOG_LINES]
        self._maybe_sync(force=False)

    def _maybe_sync(self, *, force: bool = False) -> None:
        if self._on_sync is None:
            return
        now_m = time.monotonic()
        if not force and (now_m - self._last_sync_mono) < _SYNC_MIN_INTERVAL_SEC:
            return
        self._last_sync_mono = now_m
        try:
            self._on_sync(self)
        except Exception:
            pass

    def wait(self, timeout: float | None = None) -> bool:
        return self._ended.wait(timeout)

    @classmethod
    def from_record(cls, rec: dict[str, Any]) -> Job:
        job = cls(
            id=str(rec["id"]),
            kind=str(rec["kind"]),
            project=str(rec.get("project") or ""),
            takes=list(rec.get("takes") or []),
            state=str(rec.get("state") or "queued"),
            progress=rec.get("progress"),
            message=str(rec.get("message") or ""),
            error=rec.get("error"),
            log=list(rec.get("log") or []),
            created=str(rec.get("created") or now()),
            started=rec.get("started"),
            finished=rec.get("finished"),
            owner_id=rec.get("owner_id"),
            compute_backend=rec.get("compute_backend"),
            priority=int(rec.get("priority") or 0),
            duration_sec=float(rec.get("duration_sec") or 0.0),
            worker_id=rec.get("worker_id"),
            modal_call_id=rec.get("modal_call_id"),
            attempts=int(rec.get("attempts") or 0),
        )
        if not job.active:
            job._ended.set()
        if rec.get("cancel_requested"):
            job._stop.set()
        return job


class Runner:
    """Durable multi-worker job runner backed by PostgreSQL/SQLite and optional Redis broker."""

    def __init__(
        self,
        handle: Callable[[Job], None],
        on_end: Callable[[Job], None],
        on_start: Callable[[Job], None] | None = None,
        *,
        job_store: DurableJobStore | None = None,
        redis_broker: RedisJobBroker | None = None,
        embedded_worker: bool = True,
        concurrency: int = 1,
        worker_id: str | None = None,
        keep_queued_on_shutdown: bool | None = None,
        lease_sec: int = DEFAULT_LEASE_SEC,
    ) -> None:
        self._handle = handle
        self._on_end = on_end
        self._on_start = on_start
        self._job_store = job_store
        self._redis = redis_broker
        self._embedded_worker = bool(embedded_worker)
        self._concurrency = max(1, min(16, int(concurrency)))
        self._worker_base_id = worker_id or default_worker_id()
        self._lease_sec = max(15, int(lease_sec))
        if keep_queued_on_shutdown is None:
            self._keep_queued_on_shutdown = bool(
                (redis_broker is not None)
                or (job_store is not None and job_store.db.is_postgres)
                or (not self._embedded_worker)
            )
        else:
            self._keep_queued_on_shutdown = bool(keep_queued_on_shutdown)

        self._jobs: dict[str, Job] = {}
        self._queue: queue.PriorityQueue[tuple[int, int, str | None]] = queue.PriorityQueue()
        self._seq = 0
        self._lock = threading.Lock()
        self._shutdown = threading.Event()
        self._threads: list[threading.Thread] = []

        if self._job_store is not None:
            self.recover_and_requeue()

        if self._embedded_worker:
            for slot in range(self._concurrency):
                wid = f"{self._worker_base_id}:w{slot + 1}"
                t = threading.Thread(
                    target=self._work,
                    args=(wid,),
                    name=f"cover-studio-worker-{slot + 1}",
                    daemon=True,
                )
                t.start()
                self._threads.append(t)

    @property
    def queue_backend(self) -> str:
        if self._redis is not None:
            return "redis"
        if self._job_store is not None:
            return f"database:{self._job_store.db.backend}"
        return "memory"

    @property
    def worker_mode(self) -> str:
        return "embedded" if self._embedded_worker else "external"

    @property
    def concurrency(self) -> int:
        return self._concurrency if self._embedded_worker else 0

    def recover_and_requeue(self) -> dict[str, int]:
        """Recover orphaned running jobs and ensure surviving queued jobs are dispatchable."""
        if self._job_store is None:
            return {"requeued": 0, "failed": 0, "cancelled": 0, "seeded": 0}
        only_expired = bool(self._redis is not None or self._job_store.db.is_postgres or not self._embedded_worker)
        recovered = self._job_store.recover_orphaned_running(only_expired=only_expired)
        for rec in recovered["failed"] + recovered["cancelled"]:
            try:
                self._on_end(Job.from_record(rec))
            except Exception:
                log.exception("Failed finalizing recovered job %s", rec.get("id"))

        seeded = 0
        queued = self._job_store.list_queued_descriptors()
        for prio, seq, jid in queued:
            if self._redis is not None:
                self._redis.enqueue(jid, priority=prio, seq=seq)
                seeded += 1
            elif self._embedded_worker:
                rec = self._job_store.get(jid)
                if rec is not None:
                    with self._lock:
                        if jid not in self._jobs:
                            self._jobs[jid] = Job.from_record(rec)
                        self._seq = max(self._seq, seq)
                    self._queue.put((-prio, seq, jid))
                    seeded += 1
        return {
            "requeued": len(recovered["requeued"]),
            "failed": len(recovered["failed"]),
            "cancelled": len(recovered["cancelled"]),
            "seeded": seeded,
        }

    def close(self) -> None:
        self._shutdown.set()
        with self._lock:
            for job in list(self._jobs.values()):
                if job.state == "queued" and not self._keep_queued_on_shutdown:
                    if self._job_store is not None:
                        self._job_store.finish_job(job.id, "cancelled", duration_sec=0.0, log_lines=job.log)
                    self._end(job, "cancelled", persist=False)
                elif job.state == "running":
                    job._stop.set()
            for _ in self._threads:
                self._seq += 1
                self._queue.put((-999, self._seq, None))
        for t in self._threads:
            t.join(timeout=30)
        self._threads.clear()

    def submit(
        self,
        kind: str,
        project: str,
        takes: list[str] | None = None,
        *,
        job_id: str | None = None,
        owner_id: int | None = None,
        compute_backend: str | None = None,
        priority: int = 0,
    ) -> Job:
        norm_priority = max(0, min(10, int(priority)))
        jid = job_id or uuid.uuid4().hex[:12]
        take_list = list(takes or [])

        if self._job_store is not None:
            rec = self._job_store.create_job(
                job_id=jid,
                kind=kind,
                project=project,
                takes=take_list,
                owner_id=owner_id,
                compute_backend=compute_backend,
                priority=norm_priority,
            )
            job = Job.from_record(rec)
            seq = int(rec.get("seq") or 0)
            with self._lock:
                self._jobs[job.id] = job
                self._prune_local_cache_locked()
                self._seq = max(self._seq, seq)
            if self._redis is not None:
                self._redis.clear_cancel(job.id)
                self._redis.enqueue(job.id, priority=norm_priority, seq=seq)
            elif self._embedded_worker:
                self._queue.put((-norm_priority, seq, job.id))
            return job

        job = Job(
            jid,
            kind,
            project,
            take_list,
            owner_id=owner_id,
            compute_backend=compute_backend,
            priority=norm_priority,
        )
        with self._lock:
            self._jobs[job.id] = job
            self._prune_local_cache_locked()
            self._seq += 1
            seq = self._seq
        # Higher priority (academy=2, pro=1) dequeues before free=0; ties stay FIFO via seq
        self._queue.put((-norm_priority, seq, job.id))
        return job

    def _prune_local_cache_locked(self) -> None:
        finished = [j.id for j in self._jobs.values() if not j.active]
        for jid in finished[: max(len(finished) - KEEP_FINISHED, 0)]:
            del self._jobs[jid]

    def _is_distributed_read(self) -> bool:
        return bool(
            self._job_store is not None
            and (not self._embedded_worker or self._redis is not None or self._job_store.db.is_postgres)
        )

    def get(self, job_id: str) -> Job | None:
        if self._job_store is not None:
            if self._is_distributed_read():
                rec = self._job_store.get(job_id)
                if rec is None:
                    return None
                job = Job.from_record(rec)
                local = self._jobs.get(job_id)
                if local is not None and local._live is not None:
                    job._live = local._live
                return job
            local = self._jobs.get(job_id)
            if local is not None:
                return local
            rec = self._job_store.get(job_id)
            return Job.from_record(rec) if rec is not None else None
        return self._jobs.get(job_id)

    def jobs(self, project: str | None = None) -> list[Job]:
        """新しい順"""
        if self._job_store is not None:
            if self._is_distributed_read():
                out = []
                for rec in self._job_store.list_jobs(project):
                    job = Job.from_record(rec)
                    local = self._jobs.get(job.id)
                    if local is not None and local._live is not None:
                        job._live = local._live
                    out.append(job)
                return out
            # Embedded SQLite: prefer live in-memory instances + append any persisted pre-restart records
            with self._lock:
                local_map = {
                    j.id: j for j in self._jobs.values() if project is None or j.project == project
                }
            recs = self._job_store.list_jobs(project)
            out: list[Job] = []
            seen: set[str] = set()
            for rec in recs:
                jid = str(rec["id"])
                seen.add(jid)
                out.append(local_map.get(jid) or Job.from_record(rec))
            for jid, job in reversed(list(local_map.items())):
                if jid not in seen:
                    out.insert(0, job)
            return out

        with self._lock:
            jobs = [j for j in self._jobs.values() if project is None or j.project == project]
        return jobs[::-1]

    def active_for(self, project: str) -> list[Job]:
        if self._job_store is not None and self._is_distributed_read():
            return [Job.from_record(r) for r in self._job_store.active_jobs(project)]
        return [j for j in self.jobs(project) if j.active]

    def active_jobs(self) -> list[Job]:
        if self._job_store is not None and self._is_distributed_read():
            return [Job.from_record(r) for r in self._job_store.active_jobs()]
        return [j for j in self.jobs() if j.active]

    def live_state(self, job_id: str, since: int = 0) -> dict[str, Any] | None:
        """Return live transcription delta from local memory or Redis relay across workers."""
        local = self._jobs.get(job_id)
        if local is not None and local._live is not None:
            return {**local._live.since(since), "active": local.active}
        if self._redis is not None:
            snap = self._redis.get_live(job_id)
            if snap is not None:
                events = snap.get("events") or []
                start = max(0, min(int(since), len(events)))
                job = self.get(job_id)
                return {
                    "seq": len(events),
                    "events": events[start:],
                    "stems": snap.get("stems") or [],
                    "stage": snap.get("stage"),
                    "progress": snap.get("progress"),
                    "active": bool(job and job.active),
                }
        return None

    def make_live_tracker(self, job: Job) -> LiveTranscription:
        """Create a LiveTranscription instance wired to Redis relay when distributed."""
        if self._redis is not None:
            redis_ref = self._redis
            jid = job.id
            live = LiveTranscription(on_snapshot=lambda snap: redis_ref.publish_live(jid, snap))
        else:
            live = LiveTranscription()
        job._live = live
        return live

    def cancel(self, job_id: str) -> Job | None:
        """Cancel a queued job immediately or signal a running job (locally or across workers) to stop."""
        if self._redis is not None:
            self._redis.remove(job_id)
            self._redis.set_cancel(job_id)

        if self._job_store is not None:
            rec, cancelled_now = self._job_store.request_cancel(job_id)
            if rec is None:
                return None
            with self._lock:
                local = self._jobs.get(job_id)
                if local is not None:
                    local._stop.set()
                    if cancelled_now:
                        local.state = "cancelled"
                        local.finished = rec.get("finished")
                    elif local.state == "running":
                        local.message = "stopping"
            job = local if local is not None else Job.from_record(rec)
            if cancelled_now:
                self._end(job, "cancelled", persist=False)
            return job

        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or not job.active:
                return job
            if job.state == "queued":
                self._end(job, "cancelled", persist=False)
                return job
            job._stop.set()
            job.message = "stopping"  # 画面が言語に合わせて訳す
            return job

    def forget(self, project: str) -> None:
        if self._job_store is not None:
            self._job_store.forget_project(project)
        with self._lock:
            for jid in [j.id for j in self._jobs.values() if j.project == project and not j.active]:
                del self._jobs[jid]

    def _sync_job_to_store(self, job: Job) -> None:
        if self._job_store is None:
            return
        self._job_store.update_progress(
            job.id,
            progress=job.progress,
            message=job.message,
            log_lines=job.log,
            modal_call_id=job.modal_call_id,
        )

    def _end(self, job: Job, state: str, *, persist: bool = True) -> None:
        if job._live is not None:
            job._live.flush()
        job.state, job.finished = state, now()
        if job._started_mono is not None:
            job.duration_sec = round(max(0.0, time.monotonic() - job._started_mono), 3)
        if persist and self._job_store is not None:
            self._job_store.finish_job(
                job.id,
                state,
                progress=job.progress,
                error=job.error,
                duration_sec=job.duration_sec,
                log_lines=job.log,
            )
            self._job_store.prune_finished(keep=KEEP_FINISHED)
        try:
            self._on_end(job)
        except Exception:
            log.exception("Không thể hoàn tất dọn dẹp tác vụ")
        job._ended.set()

    def _execute_job(self, job: Job, worker_id: str) -> None:
        from .engine import Cancelled

        job.state = "running"
        job.started = job.started or now()
        job.worker_id = worker_id
        job._started_mono = time.monotonic()
        if self._job_store is not None:
            job._on_sync = self._sync_job_to_store

        stop_heartbeat = threading.Event()
        hb_thread: threading.Thread | None = None
        if self._job_store is not None:
            hb_interval = max(1.0, min(15.0, self._lease_sec / 6.0))
            renew_every = max(5.0, self._lease_sec / 3.0)

            def _heartbeat_loop() -> None:
                last_renew = time.monotonic()
                while not stop_heartbeat.wait(hb_interval):
                    if (self._redis is not None and self._redis.is_cancelled(job.id)) or (
                        self._job_store is not None and self._job_store.is_cancel_requested(job.id)
                    ):
                        job._stop.set()
                        job.message = "stopping"
                        break
                    now_m = time.monotonic()
                    if (now_m - last_renew) >= renew_every:
                        try:
                            assert self._job_store is not None
                            self._job_store.renew_lease(job.id, worker_id, lease_sec=self._lease_sec)
                            last_renew = now_m
                        except Exception:
                            pass

            hb_thread = threading.Thread(
                target=_heartbeat_loop,
                name=f"job-hb-{job.id}",
                daemon=True,
            )
            hb_thread.start()

        with bind_trace_context(job_id=job.id, worker_id=worker_id, user_id=job.owner_id):
            if self._on_start is not None:
                try:
                    self._on_start(job)
                except Exception:
                    log.exception("Không thể ghi nhận bắt đầu tác vụ")

            try:
                self._handle(job)
            except Cancelled:
                self._end(job, "cancelled")
            except Exception as e:  # noqa: BLE001
                job.add_log(traceback.format_exc().rstrip())
                log.exception(
                    "Job %s (%s) failed: %s",
                    job.id,
                    job.kind,
                    e,
                    extra={"event": "job.exception", "job_kind": job.kind, "compute_backend": job.compute_backend},
                )
                capture_exception(
                    e,
                    context={
                        "job_id": job.id,
                        "job_kind": job.kind,
                        "project_id": job.project,
                        "compute_backend": job.compute_backend,
                        "owner_id": job.owner_id,
                        "worker_id": worker_id,
                    },
                )
                job.error = f"{type(e).__name__}: {e}"
                self._end(job, "error")
            else:
                job.progress = 1.0
                self._end(job, "done")
            finally:
                stop_heartbeat.set()
                if hb_thread is not None:
                    hb_thread.join(timeout=2)
                job._on_sync = None

    def _work(self, worker_id: str) -> None:
        if self._redis is not None and self._job_store is not None:
            while not self._shutdown.is_set():
                try:
                    job_id = self._redis.pop_next(timeout_sec=1.0)
                except Exception as exc:
                    if self._shutdown.is_set():
                        return
                    log.warning("Redis pop_next transient error (%s); retrying...", exc)
                    time.sleep(1.0)
                    continue
                if job_id is None:
                    continue
                rec = self._job_store.claim_job(job_id, worker_id, lease_sec=self._lease_sec)
                if rec is None:
                    continue
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is None:
                        job = Job.from_record(rec)
                        self._jobs[job_id] = job
                    else:
                        job.state = "running"
                        job.started = rec.get("started")
                        job.worker_id = worker_id
                        job.attempts = int(rec.get("attempts") or 1)
                self._execute_job(job, worker_id)
            return

        while True:
            _prio, _seq, job_id = self._queue.get()
            if job_id is None:
                return
            if self._job_store is not None:
                rec = self._job_store.claim_job(job_id, worker_id, lease_sec=self._lease_sec)
                if rec is None:
                    continue
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is None:
                        job = Job.from_record(rec)
                        self._jobs[job_id] = job
                    else:
                        job.state = "running"
                        job.started = rec.get("started")
                        job.worker_id = worker_id
                        job.attempts = int(rec.get("attempts") or 1)
                self._execute_job(job, worker_id)
                continue

            job = self._jobs.get(job_id)
            if job is None or job.state != "queued":
                continue
            self._execute_job(job, worker_id)

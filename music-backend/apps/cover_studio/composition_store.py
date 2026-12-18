"""Persistent AI Song Compositions store for Harmony Auralis.

Dual-backend compatible (PostgreSQL 16 + SQLite WAL via `cover_studio.db.Database`)
with per-composition disk folder under `<root>/.compositions/<cid>/` mirrored cleanly
to Cloudflare R2 (`<id> - <account>/compositions/<cid>/...`).
"""

from __future__ import annotations

import json
import secrets
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .auth_guard import AuthUser
from .db import Database
from .project import write_json


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_json_loads(raw: Any, fallback: Any) -> Any:
    if raw is None:
        return fallback
    if isinstance(raw, (list, dict)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return fallback


class CompositionStore:
    """Stores AI-generated song drafts, lyrics, audio outputs, and Studio/Piano links."""

    def __init__(self, db: Database, root: Path) -> None:
        self.db = db
        self.root = Path(root).resolve()
        self.dir = self.root / ".compositions"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _init_schema(self) -> None:
        with self.db.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS compositions (
                    id TEXT PRIMARY KEY,
                    owner_id INTEGER,
                    owner_email TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    topic TEXT NOT NULL DEFAULT '',
                    language TEXT NOT NULL DEFAULT 'vi',
                    line_count INTEGER NOT NULL DEFAULT 12,
                    genre TEXT NOT NULL DEFAULT 'ballad',
                    mood TEXT NOT NULL DEFAULT 'emotional',
                    vocal_style TEXT NOT NULL DEFAULT 'female_warm',
                    instrumental INTEGER NOT NULL DEFAULT 0,
                    duration_sec INTEGER NOT NULL DEFAULT 90,
                    actual_duration_sec REAL,
                    bpm INTEGER NOT NULL DEFAULT 90,
                    key_label TEXT NOT NULL DEFAULT 'C major',
                    chords_json TEXT NOT NULL DEFAULT '[]',
                    style_tags TEXT NOT NULL DEFAULT '',
                    lyrics_text TEXT NOT NULL DEFAULT '',
                    sections_json TEXT NOT NULL DEFAULT '[]',
                    audio_filename TEXT NOT NULL DEFAULT '',
                    piano_midi_filename TEXT NOT NULL DEFAULT '',
                    seed INTEGER NOT NULL DEFAULT -1,
                    lyrics_model TEXT NOT NULL DEFAULT '',
                    music_model TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'draft',
                    error TEXT,
                    linked_project_id TEXT NOT NULL DEFAULT '',
                    linked_songscription_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_compositions_owner_created
                    ON compositions (owner_id, created_at DESC);
                """
            )

    def item_dir(self, cid: str) -> Path:
        if not cid or Path(cid).name != cid:
            raise KeyError(cid)
        return self.dir / cid

    def audio_path(self, item: dict[str, Any]) -> Path | None:
        fname = str(item.get("audio_filename") or "").strip()
        if not fname:
            return None
        return self.item_dir(item["id"]) / fname

    def piano_midi_path(self, item: dict[str, Any]) -> Path | None:
        fname = str(item.get("piano_midi_filename") or "").strip()
        if not fname:
            return None
        return self.item_dir(item["id"]) / fname

    def _write_disk_meta(self, item: dict[str, Any]) -> None:
        """Mirror ownership & lightweight metadata to `.compositions/<cid>/item.json` for R2 owner mapping."""
        d = self.item_dir(item["id"])
        d.mkdir(parents=True, exist_ok=True)
        write_json(
            d / "item.json",
            {
                "id": item["id"],
                "owner_id": item.get("owner_id"),
                "owner_email": item.get("owner_email") or "",
                "title": item.get("title") or "",
                "updated_at": item.get("updated_at") or _utc_now(),
            },
        )

    @staticmethod
    def _row_to_dict(row: Any) -> dict[str, Any]:
        d = dict(row)
        chords = _safe_json_loads(d.pop("chords_json", "[]"), [])
        sections = _safe_json_loads(d.pop("sections_json", "[]"), [])
        d["chords"] = chords if isinstance(chords, list) else []
        d["sections"] = sections if isinstance(sections, list) else []
        d["instrumental"] = bool(d.get("instrumental"))
        d["has_audio"] = bool(str(d.get("audio_filename") or "").strip())
        d["has_piano_midi"] = bool(str(d.get("piano_midi_filename") or "").strip())
        return d

    def create(
        self,
        *,
        user: AuthUser | None,
        title: str,
        topic: str = "",
        language: str = "vi",
        line_count: int = 12,
        genre: str = "ballad",
        mood: str = "emotional",
        vocal_style: str = "female_warm",
        instrumental: bool = False,
        duration_sec: int = 90,
        bpm: int = 90,
        key_label: str = "C major",
        chords: list[str] | None = None,
        style_tags: str = "",
        lyrics_text: str = "",
        sections: list[dict[str, Any]] | None = None,
        lyrics_model: str = "",
        state: str = "draft",
    ) -> dict[str, Any]:
        cid = f"cmp_{secrets.token_hex(6)}"
        now = _utc_now()
        owner_id = user.user_id if user is not None else None
        owner_email = user.email if user is not None else ""
        chords_json = json.dumps(chords or [], ensure_ascii=False)
        sections_json = json.dumps(sections or [], ensure_ascii=False)
        with self._lock, self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO compositions (
                    id, owner_id, owner_email, title, topic, language, line_count,
                    genre, mood, vocal_style, instrumental, duration_sec, actual_duration_sec,
                    bpm, key_label, chords_json, style_tags, lyrics_text, sections_json,
                    audio_filename, piano_midi_filename, seed, lyrics_model, music_model,
                    state, error, linked_project_id, linked_songscription_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, '', '', -1, ?, '', ?, NULL, '', '', ?, ?)
                """,
                (
                    cid,
                    owner_id,
                    owner_email,
                    (title or "Sáng tác mới").strip()[:140],
                    (topic or "").strip()[:1000],
                    (language or "vi").strip().lower()[:16],
                    max(0, min(64, int(line_count))),
                    (genre or "ballad").strip().lower()[:32],
                    (mood or "emotional").strip().lower()[:32],
                    (vocal_style or "female_warm").strip().lower()[:32],
                    1 if instrumental else 0,
                    max(15, min(300, int(duration_sec))),
                    max(50, min(200, int(bpm))),
                    (key_label or "C major").strip()[:32],
                    chords_json,
                    (style_tags or "").strip()[:600],
                    (lyrics_text or "").strip()[:8000],
                    sections_json,
                    (lyrics_model or "").strip()[:120],
                    state,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM compositions WHERE id = ?", (cid,)).fetchone()
        item = self._row_to_dict(row)
        self._write_disk_meta(item)
        return item

    def get(self, cid: str) -> dict[str, Any]:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM compositions WHERE id = ?", (cid,)).fetchone()
        if row is None:
            raise KeyError(cid)
        return self._row_to_dict(row)

    def list_for_user(self, user: AuthUser | None, *, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(100, int(limit)))
        with self._lock, self.db.connect() as conn:
            if user is None:
                rows = conn.execute(
                    "SELECT * FROM compositions ORDER BY created_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
            elif user.is_admin:
                rows = conn.execute(
                    "SELECT * FROM compositions ORDER BY created_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM compositions WHERE owner_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user.user_id, lim),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def update(self, cid: str, **fields: Any) -> dict[str, Any]:
        allowed = {
            "title",
            "topic",
            "language",
            "line_count",
            "genre",
            "mood",
            "vocal_style",
            "instrumental",
            "duration_sec",
            "actual_duration_sec",
            "bpm",
            "key_label",
            "chords",
            "style_tags",
            "lyrics_text",
            "sections",
            "audio_filename",
            "piano_midi_filename",
            "seed",
            "lyrics_model",
            "music_model",
            "state",
            "error",
            "linked_project_id",
            "linked_songscription_id",
        }
        sets: list[str] = []
        params: list[Any] = []
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k == "chords":
                sets.append("chords_json = ?")
                params.append(json.dumps(v or [], ensure_ascii=False))
            elif k == "sections":
                sets.append("sections_json = ?")
                params.append(json.dumps(v or [], ensure_ascii=False))
            elif k == "instrumental":
                sets.append("instrumental = ?")
                params.append(1 if v else 0)
            else:
                sets.append(f"{k} = ?")
                params.append(v)
        sets.append("updated_at = ?")
        params.append(_utc_now())
        params.append(cid)

        with self._lock, self.db.connect() as conn:
            cur = conn.execute(f"UPDATE compositions SET {', '.join(sets)} WHERE id = ?", tuple(params))
            if cur.rowcount == 0:
                raise KeyError(cid)
            row = conn.execute("SELECT * FROM compositions WHERE id = ?", (cid,)).fetchone()
        item = self._row_to_dict(row)
        self._write_disk_meta(item)
        return item

    def reserve_unique_seed(self, cid: str) -> int:
        """Assign a random generation seed not used by this owner's compositions."""
        with self._lock, self.db.connect() as conn:
            if conn.backend == "sqlite":
                conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT owner_id FROM compositions WHERE id = ?", (cid,)).fetchone()
            if row is None:
                raise KeyError(cid)
            owner_id = row["owner_id"]
            if conn.backend == "postgresql":
                conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(COALESCE(owner_id, '__guest__'))) "
                    "FROM compositions WHERE id = ?",
                    (cid,),
                )
            if owner_id is None:
                rows = conn.execute("SELECT seed FROM compositions WHERE owner_id IS NULL AND seed >= 0").fetchall()
            else:
                rows = conn.execute("SELECT seed FROM compositions WHERE owner_id = ? AND seed >= 0", (owner_id,)).fetchall()
            used = {int(seed_row["seed"]) for seed_row in rows}
            seed = secrets.randbelow(2**31)
            while seed in used:
                seed = secrets.randbelow(2**31)
            conn.execute("UPDATE compositions SET seed = ?, updated_at = ? WHERE id = ?", (seed, _utc_now(), cid))
            updated = conn.execute("SELECT * FROM compositions WHERE id = ?", (cid,)).fetchone()
        self._write_disk_meta(self._row_to_dict(updated))
        return seed

    def delete(self, cid: str) -> None:
        with self._lock, self.db.connect() as conn:
            conn.execute("DELETE FROM compositions WHERE id = ?", (cid,))
        d = self.dir / cid
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)

    def recover(self, *, active_ids: set[str] | None = None) -> None:
        """Mark interrupted queued/running/writing_lyrics compositions as error on cold boot."""
        active = active_ids or set()
        now = _utc_now()
        with self._lock, self.db.connect() as conn:
            rows = conn.execute(
                "SELECT id FROM compositions WHERE state IN ('queued', 'running', 'writing_lyrics')"
            ).fetchall()
            for r in rows:
                cid = str(r["id"])
                if cid in active:
                    continue
                conn.execute(
                    "UPDATE compositions SET state = 'error', error = ?, updated_at = ? WHERE id = ?",
                    ("Máy chủ khởi động lại khi đang xử lý tác phẩm. Vui lòng thử lại.", now, cid),
                )


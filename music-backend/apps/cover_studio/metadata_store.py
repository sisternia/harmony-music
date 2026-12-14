"""Shared PostgreSQL / SQLite metadata store for Projects, Takes, Songscriptions, and Styles.

Eliminates disk-directory scanning and loose JSON-only metadata fragility across multi-worker
containers while staying 100% write-through compatible with local media folders & Cloudflare R2.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import Database


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dump_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _load_json(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except Exception:
        return default


class StudioMetadataStore:
    """Persistent relational metadata store sharing the unified `Database` connection pool."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.RLock()
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self.db.connect() as conn:
            bigint = "BIGINT" if conn.is_postgres else "INTEGER"
            conn.executescript(
                f"""
                CREATE TABLE IF NOT EXISTS studio_projects (
                    id TEXT PRIMARY KEY,
                    owner_id {bigint},
                    owner_email TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    data_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_studio_projects_owner ON studio_projects(owner_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_studio_projects_created ON studio_projects(created_at DESC);

                CREATE TABLE IF NOT EXISTS studio_takes (
                    project_id TEXT NOT NULL,
                    take_id TEXT NOT NULL,
                    number INTEGER NOT NULL DEFAULT 0,
                    state TEXT NOT NULL DEFAULT 'queued',
                    favorite INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    PRIMARY KEY (project_id, take_id)
                );
                CREATE INDEX IF NOT EXISTS idx_studio_takes_proj_num ON studio_takes(project_id, number DESC);

                CREATE TABLE IF NOT EXISTS studio_songscriptions (
                    id TEXT PRIMARY KEY,
                    project_id TEXT,
                    owner_id {bigint},
                    owner_email TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'queued',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    item_json TEXT NOT NULL,
                    transcript_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_studio_songscriptions_owner ON studio_songscriptions(owner_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_studio_songscriptions_updated ON studio_songscriptions(updated_at DESC);

                CREATE TABLE IF NOT EXISTS studio_styles (
                    id TEXT PRIMARY KEY,
                    owner_id {bigint},
                    owner_email TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'queued',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    data_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_studio_styles_owner ON studio_styles(owner_id, created_at DESC);
                """
            )

    # ------------------------------------------------------------ Projects & Takes
    def upsert_project(self, project_id: str, data: dict[str, Any]) -> None:
        now = _utc_now()
        created = str(data.get("created") or now)
        owner_id = data.get("owner_id")
        owner_id_val = int(owner_id) if owner_id is not None else None
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO studio_projects (id, owner_id, owner_email, title, created_at, updated_at, data_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner_id = excluded.owner_id,
                    owner_email = excluded.owner_email,
                    title = excluded.title,
                    updated_at = excluded.updated_at,
                    data_json = excluded.data_json
                """,
                (
                    project_id,
                    owner_id_val,
                    str(data.get("owner_email") or ""),
                    str(data.get("title") or project_id),
                    created,
                    now,
                    _dump_json(data),
                ),
            )

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM studio_projects WHERE id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            return None
        return _load_json(row["data_json"], None)

    def list_projects(self, owner_id: int | None = None) -> list[tuple[str, dict[str, Any]]]:
        with self.db.connect() as conn:
            if owner_id is not None:
                rows = conn.execute(
                    "SELECT id, data_json FROM studio_projects WHERE owner_id = ? ORDER BY created_at DESC",
                    (int(owner_id),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, data_json FROM studio_projects ORDER BY created_at DESC"
                ).fetchall()
        out: list[tuple[str, dict[str, Any]]] = []
        for r in rows:
            parsed = _load_json(r["data_json"], None)
            if isinstance(parsed, dict):
                out.append((str(r["id"]), parsed))
        return out

    def delete_project(self, project_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM studio_takes WHERE project_id = ?", (project_id,))
            conn.execute("DELETE FROM studio_projects WHERE id = ?", (project_id,))

    def upsert_take(self, project_id: str, take: dict[str, Any]) -> None:
        now = _utc_now()
        take_id = str(take["id"])
        created = str(take.get("created") or now)
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO studio_takes (project_id, take_id, number, state, favorite, created_at, updated_at, data_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_id, take_id) DO UPDATE SET
                    number = excluded.number,
                    state = excluded.state,
                    favorite = excluded.favorite,
                    updated_at = excluded.updated_at,
                    data_json = excluded.data_json
                """,
                (
                    project_id,
                    take_id,
                    int(take.get("number") or 0),
                    str(take.get("state") or "queued"),
                    1 if take.get("favorite") else 0,
                    created,
                    now,
                    _dump_json(take),
                ),
            )

    def get_take(self, project_id: str, take_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT data_json FROM studio_takes WHERE project_id = ? AND take_id = ?",
                (project_id, take_id),
            ).fetchone()
        if row is None:
            return None
        return _load_json(row["data_json"], None)

    def list_takes(self, project_id: str) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT data_json FROM studio_takes WHERE project_id = ? ORDER BY number DESC",
                (project_id,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            parsed = _load_json(r["data_json"], None)
            if isinstance(parsed, dict):
                out.append(parsed)
        return out

    def delete_take(self, project_id: str, take_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM studio_takes WHERE project_id = ? AND take_id = ?",
                (project_id, take_id),
            )

    # ------------------------------------------------------------ Songscriptions
    def upsert_songscription(
        self,
        sid: str,
        item: dict[str, Any],
        *,
        transcript: dict[str, Any] | None = None,
        preserve_transcript: bool = True,
    ) -> None:
        now = _utc_now()
        clean_item = {k: v for k, v in item.items() if k != "transcript"}
        created = str(clean_item.get("created") or now)
        updated = str(clean_item.get("updated") or clean_item.get("completed") or created)
        owner_id = clean_item.get("owner_id")
        owner_id_val = int(owner_id) if owner_id is not None else None
        tr_json = _dump_json(transcript) if transcript is not None else None
        with self.db.connect() as conn:
            if transcript is None and preserve_transcript:
                conn.execute(
                    """
                    INSERT INTO studio_songscriptions (
                        id, project_id, owner_id, owner_email, title, state,
                        created_at, updated_at, item_json, transcript_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    ON CONFLICT(id) DO UPDATE SET
                        project_id = excluded.project_id,
                        owner_id = excluded.owner_id,
                        owner_email = excluded.owner_email,
                        title = excluded.title,
                        state = excluded.state,
                        updated_at = excluded.updated_at,
                        item_json = excluded.item_json
                    """,
                    (
                        sid,
                        clean_item.get("project_id"),
                        owner_id_val,
                        str(clean_item.get("owner_email") or ""),
                        str(clean_item.get("title") or sid),
                        str(clean_item.get("state") or "queued"),
                        created,
                        updated,
                        _dump_json(clean_item),
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO studio_songscriptions (
                        id, project_id, owner_id, owner_email, title, state,
                        created_at, updated_at, item_json, transcript_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        project_id = excluded.project_id,
                        owner_id = excluded.owner_id,
                        owner_email = excluded.owner_email,
                        title = excluded.title,
                        state = excluded.state,
                        updated_at = excluded.updated_at,
                        item_json = excluded.item_json,
                        transcript_json = excluded.transcript_json
                    """,
                    (
                        sid,
                        clean_item.get("project_id"),
                        owner_id_val,
                        str(clean_item.get("owner_email") or ""),
                        str(clean_item.get("title") or sid),
                        str(clean_item.get("state") or "queued"),
                        created,
                        updated,
                        _dump_json(clean_item),
                        tr_json,
                    ),
                )

    def get_songscription(self, sid: str) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT item_json, transcript_json FROM studio_songscriptions WHERE id = ?",
                (sid,),
            ).fetchone()
        if row is None:
            return None
        item = _load_json(row["item_json"], None)
        if not isinstance(item, dict):
            return None
        tr = _load_json(row["transcript_json"], None)
        return item, tr if isinstance(tr, dict) else None

    def list_songscriptions(self) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT item_json, transcript_json FROM studio_songscriptions ORDER BY updated_at DESC, created_at DESC"
            ).fetchall()
        out: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        for r in rows:
            item = _load_json(r["item_json"], None)
            if isinstance(item, dict):
                tr = _load_json(r["transcript_json"], None)
                out.append((item, tr if isinstance(tr, dict) else None))
        return out

    def delete_songscription(self, sid: str) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM studio_songscriptions WHERE id = ?", (sid,))

    # ------------------------------------------------------------ Styles
    def upsert_style(self, style_id: str, data: dict[str, Any]) -> None:
        now = _utc_now()
        created = str(data.get("created") or now)
        owner_id = data.get("owner_id")
        owner_id_val = int(owner_id) if owner_id is not None else None
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO studio_styles (id, owner_id, owner_email, name, state, created_at, updated_at, data_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    owner_id = excluded.owner_id,
                    owner_email = excluded.owner_email,
                    name = excluded.name,
                    state = excluded.state,
                    updated_at = excluded.updated_at,
                    data_json = excluded.data_json
                """,
                (
                    style_id,
                    owner_id_val,
                    str(data.get("owner_email") or ""),
                    str(data.get("name") or style_id),
                    str(data.get("state") or "queued"),
                    created,
                    now,
                    _dump_json(data),
                ),
            )

    def get_style(self, style_id: str) -> dict[str, Any] | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT data_json FROM studio_styles WHERE id = ?", (style_id,)).fetchone()
        if row is None:
            return None
        return _load_json(row["data_json"], None)

    def list_styles(self) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute("SELECT data_json FROM studio_styles ORDER BY created_at DESC").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            parsed = _load_json(r["data_json"], None)
            if isinstance(parsed, dict):
                out.append(parsed)
        return out

    def delete_style(self, style_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM studio_styles WHERE id = ?", (style_id,))

    # ------------------------------------------------------------ Backfill from legacy JSON on disk
    def sync_from_disk(self, root: Path) -> dict[str, int]:
        """Idempotently mirror existing disk JSON metadata into the unified DB on startup."""
        root = Path(root).resolve()
        counts = {"projects": 0, "takes": 0, "songscriptions": 0, "styles": 0}
        if not root.is_dir():
            return counts

        existing_projects = {pid for pid, _ in self.list_projects()}
        for d in root.iterdir():
            pjson = d / "project.json"
            if not (d.is_dir() and pjson.is_file()):
                continue
            try:
                pdata = json.loads(pjson.read_text(encoding="utf-8-sig"))
                if d.name not in existing_projects and isinstance(pdata, dict):
                    self.upsert_project(d.name, pdata)
                    counts["projects"] += 1
                takes_dir = d / "takes"
                if takes_dir.is_dir():
                    existing_takes = {t["id"] for t in self.list_takes(d.name) if "id" in t}
                    for td in takes_dir.iterdir():
                        tjson = td / "take.json"
                        if td.is_dir() and tjson.is_file() and td.name not in existing_takes:
                            tdata = json.loads(tjson.read_text(encoding="utf-8-sig"))
                            if isinstance(tdata, dict) and "id" in tdata:
                                self.upsert_take(d.name, tdata)
                                counts["takes"] += 1
            except Exception:
                continue

        ss_dir = root / ".songscriptions"
        if ss_dir.is_dir():
            existing_ss = {str(it.get("id")) for it, _ in self.list_songscriptions()}
            for d in ss_dir.iterdir():
                ij = d / "item.json"
                if not (d.is_dir() and ij.is_file()) or d.name in existing_ss:
                    continue
                try:
                    idata = json.loads(ij.read_text(encoding="utf-8-sig"))
                    tj = d / "transcript.json"
                    tdata = json.loads(tj.read_text(encoding="utf-8-sig")) if tj.is_file() else None
                    if isinstance(idata, dict):
                        self.upsert_songscription(
                            str(idata.get("id") or d.name),
                            idata,
                            transcript=tdata if isinstance(tdata, dict) else None,
                            preserve_transcript=False,
                        )
                        counts["songscriptions"] += 1
                except Exception:
                    continue

        st_dir = root / ".styles"
        if st_dir.is_dir():
            existing_st = {str(s.get("id")) for s in self.list_styles()}
            for f in st_dir.glob("*.json"):
                if f.stem in existing_st:
                    continue
                try:
                    sdata = json.loads(f.read_text(encoding="utf-8-sig"))
                    if isinstance(sdata, dict) and sdata.get("id"):
                        self.upsert_style(str(sdata["id"]), sdata)
                        counts["styles"] += 1
                except Exception:
                    continue

        return counts


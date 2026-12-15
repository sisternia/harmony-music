"""Explore Library, Public Domain Classics, Likes, and AI Piano Coach Leaderboard store.

Dual-backend compatible (PostgreSQL 16 + SQLite WAL via `cover_studio.db.Database`).
Tables:
- `explore_items`  : Curated Public Domain classics (`kind='classic'`) + Community published arrangements (`kind='community'`)
- `explore_likes`  : Per-user like toggles (`PRIMARY KEY (item_id, user_id)`)
- `explore_scores` : Best AI Piano Coach score per `(item_id, user_id)` powering live leaderboards
"""

from __future__ import annotations

import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .auth_guard import AuthUser
from .db import Database
from .public_domain_samples import PUBLIC_DOMAIN_CLASSICS, compute_classic_metrics

VALID_GENRES = ("classical", "anime", "ballad", "game", "pop", "jazz", "other")
VALID_DIFFICULTY_LEVELS = ("beginner", "intermediate", "concert", "vocal_accompaniment")
VALID_HAND_SIZES = ("small", "medium", "large")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _display_name_from_email(email: str) -> str:
    clean = (email or "").strip()
    if "@" in clean:
        return clean.split("@", 1)[0]
    return clean or "Nghệ sĩ ẩn danh"


class ExploreStore:
    def __init__(self, db: Database, root: Path) -> None:
        self.db = db
        self.root = Path(root)
        self._lock = threading.RLock()
        self._init_schema()
        self._seed_public_domain_classics()

    def _init_schema(self) -> None:
        id_pk = "BIGSERIAL PRIMARY KEY" if self.db.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self.db.connect() as conn:
            conn.executescript(
                f"""
                CREATE TABLE IF NOT EXISTS explore_items (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL DEFAULT 'community',
                    project_id TEXT NOT NULL DEFAULT '',
                    take_id TEXT NOT NULL DEFAULT '',
                    share_token TEXT NOT NULL DEFAULT '',
                    owner_id INTEGER,
                    owner_email TEXT NOT NULL DEFAULT '',
                    author_name TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    composer TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    genre TEXT NOT NULL DEFAULT 'other',
                    difficulty_level TEXT,
                    difficulty_score REAL,
                    ergonomic_score REAL,
                    hand_size TEXT NOT NULL DEFAULT 'medium',
                    duration_sec REAL NOT NULL DEFAULT 0,
                    note_count INTEGER NOT NULL DEFAULT 0,
                    key_label TEXT NOT NULL DEFAULT '',
                    bpm INTEGER NOT NULL DEFAULT 100,
                    allow_clone INTEGER NOT NULL DEFAULT 1,
                    plays_count INTEGER NOT NULL DEFAULT 0,
                    likes_count INTEGER NOT NULL DEFAULT 0,
                    clones_count INTEGER NOT NULL DEFAULT 0,
                    featured INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_explore_items_kind_featured
                    ON explore_items (kind, featured, created_at);
                CREATE INDEX IF NOT EXISTS idx_explore_items_genre_level
                    ON explore_items (genre, difficulty_level);
                CREATE INDEX IF NOT EXISTS idx_explore_items_project_take
                    ON explore_items (project_id, take_id);

                CREATE TABLE IF NOT EXISTS explore_likes (
                    item_id TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (item_id, user_id)
                );
                CREATE INDEX IF NOT EXISTS idx_explore_likes_user
                    ON explore_likes (user_id);

                CREATE TABLE IF NOT EXISTS explore_scores (
                    id {id_pk},
                    item_id TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    user_email TEXT NOT NULL DEFAULT '',
                    display_name TEXT NOT NULL DEFAULT '',
                    mode TEXT NOT NULL DEFAULT 'wait',
                    practice_hand TEXT NOT NULL DEFAULT 'both',
                    speed REAL NOT NULL DEFAULT 1.0,
                    score_total INTEGER NOT NULL DEFAULT 0,
                    pitch_accuracy REAL NOT NULL DEFAULT 0,
                    timing_accuracy REAL NOT NULL DEFAULT 0,
                    max_streak INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    UNIQUE (item_id, user_id)
                );
                CREATE INDEX IF NOT EXISTS idx_explore_scores_rank
                    ON explore_scores (item_id, score_total DESC, speed DESC, pitch_accuracy DESC);
                """
            )

    def _seed_public_domain_classics(self) -> None:
        """Idempotently seed the 5 curated Public Domain classical pieces on startup."""
        now = _utc_now()
        with self._lock, self.db.connect() as conn:
            for spec in PUBLIC_DOMAIN_CLASSICS:
                existing = conn.execute("SELECT id FROM explore_items WHERE id = ?", (spec.id,)).fetchone()
                if existing is not None:
                    continue
                try:
                    metrics = compute_classic_metrics(self.root, spec)
                except Exception:
                    metrics = {
                        "duration_sec": 30.0,
                        "note_count": 96,
                        "difficulty_score": 3.5,
                        "ergonomic_score": 90.0,
                    }
                conn.execute(
                    """
                    INSERT INTO explore_items (
                        id, kind, project_id, take_id, share_token,
                        owner_id, owner_email, author_name,
                        title, composer, description, genre,
                        difficulty_level, difficulty_score, ergonomic_score,
                        hand_size, duration_sec, note_count, key_label, bpm,
                        allow_clone, plays_count, likes_count, clones_count,
                        featured, created_at, updated_at
                    ) VALUES (?, 'classic', '', '', '', NULL, '', 'Harmony Auralis · Public Domain',
                              ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, 0, 1, ?, ?)
                    """,
                    (
                        spec.id,
                        spec.title,
                        spec.composer,
                        spec.description,
                        spec.genre,
                        spec.difficulty_level,
                        metrics["difficulty_score"],
                        metrics["ergonomic_score"],
                        spec.hand_size,
                        metrics["duration_sec"],
                        metrics["note_count"],
                        spec.key_label,
                        spec.bpm,
                        now,
                        now,
                    ),
                )

    @staticmethod
    def _serialize_item(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "kind": str(row["kind"]),
            "project_id": str(row.get("project_id") or ""),
            "take_id": str(row.get("take_id") or ""),
            "share_token": str(row.get("share_token") or ""),
            "owner_id": int(row["owner_id"]) if row.get("owner_id") is not None else None,
            "author_name": str(row.get("author_name") or ""),
            "title": str(row["title"]),
            "composer": str(row.get("composer") or ""),
            "description": str(row.get("description") or ""),
            "genre": str(row.get("genre") or "other"),
            "difficulty_level": row.get("difficulty_level"),
            "difficulty_score": round(float(row["difficulty_score"]), 1) if row.get("difficulty_score") is not None else None,
            "ergonomic_score": round(float(row["ergonomic_score"]), 1) if row.get("ergonomic_score") is not None else None,
            "hand_size": str(row.get("hand_size") or "medium"),
            "duration_sec": round(float(row.get("duration_sec") or 0.0), 1),
            "note_count": int(row.get("note_count") or 0),
            "key_label": str(row.get("key_label") or ""),
            "bpm": int(row.get("bpm") or 100),
            "allow_clone": bool(row.get("allow_clone", 1)),
            "plays_count": int(row.get("plays_count") or 0),
            "likes_count": int(row.get("likes_count") or 0),
            "clones_count": int(row.get("clones_count") or 0),
            "featured": bool(row.get("featured")),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    @staticmethod
    def _serialize_score(row: dict[str, Any], rank: int) -> dict[str, Any]:
        return {
            "rank": rank,
            "user_id": int(row["user_id"]),
            "display_name": str(row.get("display_name") or _display_name_from_email(str(row.get("user_email") or ""))),
            "mode": str(row.get("mode") or "wait"),
            "practice_hand": str(row.get("practice_hand") or "both"),
            "speed": float(row.get("speed") or 1.0),
            "score_total": int(row.get("score_total") or 0),
            "pitch_accuracy": round(float(row.get("pitch_accuracy") or 0.0), 1),
            "timing_accuracy": round(float(row.get("timing_accuracy") or 0.0), 1),
            "max_streak": int(row.get("max_streak") or 0),
            "updated_at": str(row["updated_at"]),
        }

    # ------------------------------------------------------------------ Query
    def list_items(
        self,
        *,
        q: str = "",
        genre: str = "all",
        level: str = "all",
        source: str = "all",
        sort: str = "featured",
        viewer_user_id: int | None = None,
        limit: int = 60,
    ) -> dict[str, Any]:
        with self._lock, self.db.connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM explore_items").fetchall()]

            liked_ids: set[str] = set()
            if viewer_user_id is not None:
                liked_rows = conn.execute(
                    "SELECT item_id FROM explore_likes WHERE user_id = ?",
                    (viewer_user_id,),
                ).fetchall()
                liked_ids = {str(r["item_id"]) for r in liked_rows}

            # Top score & player count per item
            score_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT item_id, display_name, score_total, speed, pitch_accuracy
                    FROM explore_scores
                    ORDER BY score_total DESC, speed DESC, pitch_accuracy DESC, updated_at ASC
                    """
                ).fetchall()
            ]

        top_by_item: dict[str, dict[str, Any]] = {}
        count_by_item: dict[str, int] = {}
        for sr in score_rows:
            iid = str(sr["item_id"])
            count_by_item[iid] = count_by_item.get(iid, 0) + 1
            if iid not in top_by_item:
                top_by_item[iid] = {
                    "score_total": int(sr["score_total"]),
                    "display_name": str(sr["display_name"]),
                }

        total_items = len(rows)
        classic_count = sum(1 for r in rows if r["kind"] == "classic")
        community_count = sum(1 for r in rows if r["kind"] == "community")
        total_plays = sum(int(r.get("plays_count") or 0) for r in rows)
        total_scores = len(score_rows)

        # Apply filters
        q_norm = (q or "").strip().lower()
        genre_norm = (genre or "all").strip().lower()
        level_norm = (level or "all").strip().lower()
        source_norm = (source or "all").strip().lower()

        filtered: list[dict[str, Any]] = []
        for r in rows:
            item = self._serialize_item(r)
            if source_norm in ("classic", "community") and item["kind"] != source_norm:
                continue
            if genre_norm and genre_norm != "all" and item["genre"] != genre_norm:
                continue
            if level_norm and level_norm != "all" and item["difficulty_level"] != level_norm:
                continue
            if q_norm:
                haystack = f"{item['title']} {item['composer']} {item['author_name']} {item['description']}".lower()
                if q_norm not in haystack:
                    continue
            top = top_by_item.get(item["id"])
            item["liked_by_me"] = item["id"] in liked_ids
            item["is_mine"] = viewer_user_id is not None and item["owner_id"] == viewer_user_id
            item["player_count"] = count_by_item.get(item["id"], 0)
            item["top_score"] = top["score_total"] if top else None
            item["top_player_name"] = top["display_name"] if top else None
            filtered.append(item)

        if sort == "popular":
            filtered.sort(key=lambda x: (-x["plays_count"], -x["likes_count"], x["title"].lower()))
        elif sort == "likes":
            filtered.sort(key=lambda x: (-x["likes_count"], -x["plays_count"], x["title"].lower()))
        elif sort == "newest":
            filtered.sort(key=lambda x: (x["created_at"], x["id"]), reverse=True)
        else:
            # featured: classics & featured first, then community by likes/plays/newest
            filtered.sort(
                key=lambda x: (
                    0 if x["kind"] == "classic" else 1,
                    0 if x["featured"] else 1,
                    -x["likes_count"],
                    -x["plays_count"],
                    x["title"].lower(),
                )
            )

        return {
            "items": filtered[: max(1, min(120, int(limit)))],
            "stats": {
                "total_items": total_items,
                "classic_count": classic_count,
                "community_count": community_count,
                "total_plays": total_plays,
                "total_scores": total_scores,
            },
        }

    def get_item(self, item_id: str, viewer_user_id: int | None = None) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM explore_items WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                return None
            item = self._serialize_item(dict(row))
            liked = False
            if viewer_user_id is not None:
                lk = conn.execute(
                    "SELECT 1 FROM explore_likes WHERE item_id = ? AND user_id = ?",
                    (item_id, viewer_user_id),
                ).fetchone()
                liked = lk is not None
            lb_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT * FROM explore_scores
                    WHERE item_id = ?
                    ORDER BY score_total DESC, speed DESC, pitch_accuracy DESC, updated_at ASC
                    """,
                    (item_id,),
                ).fetchall()
            ]

        leaderboard = [self._serialize_score(r, idx + 1) for idx, r in enumerate(lb_rows[:10])]
        my_best = None
        if viewer_user_id is not None:
            for idx, r in enumerate(lb_rows):
                if int(r["user_id"]) == viewer_user_id:
                    my_best = self._serialize_score(r, idx + 1)
                    break

        item["liked_by_me"] = liked
        item["is_mine"] = viewer_user_id is not None and item["owner_id"] == viewer_user_id
        item["player_count"] = len(lb_rows)
        item["top_score"] = leaderboard[0]["score_total"] if leaderboard else None
        item["top_player_name"] = leaderboard[0]["display_name"] if leaderboard else None
        return {
            "item": item,
            "leaderboard": leaderboard,
            "my_best": my_best,
            "total_players": len(lb_rows),
        }

    def get_raw_item(self, item_id: str) -> dict[str, Any] | None:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT * FROM explore_items WHERE id = ?", (item_id,)).fetchone()
            return self._serialize_item(dict(row)) if row else None

    # ------------------------------------------------------------------ Mutations
    def increment_plays(self, item_id: str) -> None:
        with self._lock, self.db.connect() as conn:
            conn.execute("UPDATE explore_items SET plays_count = plays_count + 1 WHERE id = ?", (item_id,))

    def increment_clones(self, item_id: str) -> None:
        with self._lock, self.db.connect() as conn:
            conn.execute("UPDATE explore_items SET clones_count = clones_count + 1 WHERE id = ?", (item_id,))

    def toggle_like(self, item_id: str, user_id: int) -> dict[str, Any] | None:
        now = _utc_now()
        with self._lock, self.db.connect() as conn:
            exists = conn.execute("SELECT id FROM explore_items WHERE id = ?", (item_id,)).fetchone()
            if exists is None:
                return None
            cur = conn.execute(
                "SELECT 1 FROM explore_likes WHERE item_id = ? AND user_id = ?",
                (item_id, user_id),
            ).fetchone()
            if cur is not None:
                conn.execute(
                    "DELETE FROM explore_likes WHERE item_id = ? AND user_id = ?",
                    (item_id, user_id),
                )
                liked = False
            else:
                conn.execute(
                    "INSERT INTO explore_likes (item_id, user_id, created_at) VALUES (?, ?, ?)",
                    (item_id, user_id, now),
                )
                liked = True
            cnt = int(
                conn.execute(
                    "SELECT COUNT(*) AS c FROM explore_likes WHERE item_id = ?",
                    (item_id,),
                ).fetchone()["c"]
            )
            conn.execute(
                "UPDATE explore_items SET likes_count = ?, updated_at = ? WHERE id = ?",
                (cnt, now, item_id),
            )
            return {"item_id": item_id, "liked": liked, "likes_count": cnt}

    def publish_community_item(
        self,
        *,
        user: AuthUser,
        project_id: str,
        take_id: str,
        share_token: str,
        title: str,
        composer: str = "",
        description: str = "",
        genre: str = "other",
        difficulty_level: str | None = None,
        difficulty_score: float | None = None,
        ergonomic_score: float | None = None,
        hand_size: str = "medium",
        duration_sec: float = 0.0,
        note_count: int = 0,
        key_label: str = "",
        bpm: int = 100,
        allow_clone: bool = True,
    ) -> dict[str, Any]:
        clean_title = (title or "").strip()[:140]
        if not clean_title:
            raise ValueError("Tiêu đề bản phối công khai không được để trống.")
        norm_genre = genre if genre in VALID_GENRES else "other"
        norm_level = difficulty_level if difficulty_level in VALID_DIFFICULTY_LEVELS else None
        norm_hand = hand_size if hand_size in VALID_HAND_SIZES else "medium"
        author = _display_name_from_email(user.email)
        now = _utc_now()

        with self._lock, self.db.connect() as conn:
            existing = conn.execute(
                """
                SELECT * FROM explore_items
                WHERE kind = 'community' AND project_id = ? AND take_id = ?
                """,
                (project_id, take_id),
            ).fetchone()
            if existing is not None:
                eid = str(existing["id"])
                conn.execute(
                    """
                    UPDATE explore_items
                    SET share_token = ?, title = ?, composer = ?, description = ?, genre = ?,
                        difficulty_level = ?, difficulty_score = ?, ergonomic_score = ?,
                        hand_size = ?, duration_sec = ?, note_count = ?, key_label = ?,
                        bpm = ?, allow_clone = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        share_token,
                        clean_title,
                        (composer or "").strip()[:100],
                        (description or "").strip()[:500],
                        norm_genre,
                        norm_level,
                        difficulty_score,
                        ergonomic_score,
                        norm_hand,
                        round(float(duration_sec), 1),
                        max(0, int(note_count)),
                        (key_label or "").strip()[:48],
                        max(30, min(260, int(bpm or 100))),
                        int(bool(allow_clone)),
                        now,
                        eid,
                    ),
                )
                row = conn.execute("SELECT * FROM explore_items WHERE id = ?", (eid,)).fetchone()
                return self._serialize_item(dict(row))

            new_id = f"pub-{secrets.token_urlsafe(7).replace('-', '').replace('_', '')[:10]}"
            conn.execute(
                """
                INSERT INTO explore_items (
                    id, kind, project_id, take_id, share_token,
                    owner_id, owner_email, author_name,
                    title, composer, description, genre,
                    difficulty_level, difficulty_score, ergonomic_score,
                    hand_size, duration_sec, note_count, key_label, bpm,
                    allow_clone, plays_count, likes_count, clones_count,
                    featured, created_at, updated_at
                ) VALUES (?, 'community', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?)
                """,
                (
                    new_id,
                    project_id,
                    take_id,
                    share_token,
                    user.user_id,
                    user.email,
                    author,
                    clean_title,
                    (composer or "").strip()[:100],
                    (description or "").strip()[:500],
                    norm_genre,
                    norm_level,
                    difficulty_score,
                    ergonomic_score,
                    norm_hand,
                    round(float(duration_sec), 1),
                    max(0, int(note_count)),
                    (key_label or "").strip()[:48],
                    max(30, min(260, int(bpm or 100))),
                    int(bool(allow_clone)),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM explore_items WHERE id = ?", (new_id,)).fetchone()
            return self._serialize_item(dict(row))

    def delete_community_item(self, item_id: str) -> bool:
        with self._lock, self.db.connect() as conn:
            row = conn.execute("SELECT kind FROM explore_items WHERE id = ?", (item_id,)).fetchone()
            if row is None:
                return False
            if str(row["kind"]) == "classic":
                raise ValueError("Không thể xóa bài mẫu Cổ điển Public Domain mặc định của hệ thống.")
            conn.execute("DELETE FROM explore_likes WHERE item_id = ?", (item_id,))
            conn.execute("DELETE FROM explore_scores WHERE item_id = ?", (item_id,))
            conn.execute("DELETE FROM explore_items WHERE id = ?", (item_id,))
            return True

    # ------------------------------------------------------------------ Leaderboard
    def record_leaderboard_score(
        self,
        *,
        item_id: str,
        user: AuthUser,
        mode: str,
        practice_hand: str,
        speed: float,
        score_total: int,
        pitch_accuracy: float,
        timing_accuracy: float,
        max_streak: int,
    ) -> dict[str, Any] | None:
        norm_mode = mode if mode in ("wait", "flow") else "wait"
        norm_hand = practice_hand if practice_hand in ("both", "R", "L") else "both"
        norm_speed = round(max(0.25, min(2.0, float(speed))), 2)
        norm_score = max(0, min(100, int(score_total)))
        norm_pitch = round(max(0.0, min(100.0, float(pitch_accuracy))), 1)
        norm_timing = round(max(0.0, min(100.0, float(timing_accuracy))), 1)
        norm_streak = max(0, int(max_streak))
        display_name = _display_name_from_email(user.email)
        now = _utc_now()

        with self._lock, self.db.connect() as conn:
            item_row = conn.execute("SELECT id, title FROM explore_items WHERE id = ?", (item_id,)).fetchone()
            if item_row is None:
                return None

            existing = conn.execute(
                "SELECT * FROM explore_scores WHERE item_id = ? AND user_id = ?",
                (item_id, user.user_id),
            ).fetchone()

            is_new_best = False
            if existing is None:
                is_new_best = True
                conn.insert_returning_id(
                    """
                    INSERT INTO explore_scores (
                        item_id, user_id, user_email, display_name,
                        mode, practice_hand, speed, score_total,
                        pitch_accuracy, timing_accuracy, max_streak, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item_id,
                        user.user_id,
                        user.email,
                        display_name,
                        norm_mode,
                        norm_hand,
                        norm_speed,
                        norm_score,
                        norm_pitch,
                        norm_timing,
                        norm_streak,
                        now,
                    ),
                )
            else:
                prev_key = (
                    int(existing["score_total"]),
                    float(existing["speed"]),
                    float(existing["pitch_accuracy"]),
                )
                new_key = (norm_score, norm_speed, norm_pitch)
                if new_key >= prev_key:
                    is_new_best = new_key > prev_key
                    conn.execute(
                        """
                        UPDATE explore_scores
                        SET display_name = ?, mode = ?, practice_hand = ?, speed = ?,
                            score_total = ?, pitch_accuracy = ?, timing_accuracy = ?,
                            max_streak = ?, updated_at = ?
                        WHERE item_id = ? AND user_id = ?
                        """,
                        (
                            display_name,
                            norm_mode,
                            norm_hand,
                            norm_speed,
                            norm_score,
                            norm_pitch,
                            norm_timing,
                            norm_streak,
                            now,
                            item_id,
                            user.user_id,
                        ),
                    )

            lb_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT user_id, score_total FROM explore_scores
                    WHERE item_id = ?
                    ORDER BY score_total DESC, speed DESC, pitch_accuracy DESC, updated_at ASC
                    """,
                    (item_id,),
                ).fetchall()
            ]

        rank = 1
        best_score = norm_score
        for idx, r in enumerate(lb_rows):
            if int(r["user_id"]) == user.user_id:
                rank = idx + 1
                best_score = int(r["score_total"])
                break

        return {
            "item_id": item_id,
            "item_title": str(item_row["title"]),
            "rank": rank,
            "total_players": len(lb_rows),
            "is_new_best": is_new_best,
            "score_total": norm_score,
            "best_score": best_score,
        }


"""Unified PostgreSQL & SQLite database abstraction for Harmony Auralis Cover Studio.

Allows FastAPI Cover Studio (UsageStore, StudioMetadataStore, DurableJobStore) to share
the exact same PostgreSQL database as Django Accounts when `DATABASE_URL` (or `DB_NAME`)
is configured, while transparently falling back to local SQLite (WAL mode) for lightweight
single-node setups and isolated unit tests.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import quote_plus


def _is_test_env() -> bool:
    return os.environ.get("ENVIRONMENT", "").strip().lower() == "test"


def resolve_database_url(explicit_url: str | None = None) -> str:
    """Resolve PostgreSQL DSN from explicit arg or environment variables.

    Priority:
    1. `explicit_url` (if provided)
    2. `COVER_STUDIO_DATABASE_URL`
    3. `DATABASE_URL`
    4. `DB_NAME` + `DB_USER`/`DB_PASSWORD`/`DB_HOST`/`DB_PORT` (skipped in ENVIRONMENT=test)

    Returns empty string when no PostgreSQL configuration is active (triggers SQLite fallback).
    """
    raw = (
        (explicit_url or "").strip()
        or os.environ.get("COVER_STUDIO_DATABASE_URL", "").strip()
        or os.environ.get("DATABASE_URL", "").strip()
    )
    if not raw and not _is_test_env():
        db_name = os.environ.get("DB_NAME", "").strip()
        if db_name:
            db_user = os.environ.get("DB_USER", "").strip()
            db_pass = os.environ.get("DB_PASSWORD", "").strip()
            db_host = os.environ.get("DB_HOST", "localhost").strip() or "localhost"
            db_port = os.environ.get("DB_PORT", "5432").strip() or "5432"
            auth = ""
            if db_user:
                auth = quote_plus(db_user)
                if db_pass:
                    auth += f":{quote_plus(db_pass)}"
                auth += "@"
            raw = f"postgresql://{auth}{db_host}:{db_port}/{quote_plus(db_name)}"

    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    return raw


def translate_qmark_to_pyformat(sql: str) -> str:
    """Convert SQLite `?` parameter placeholders to psycopg2 `%s` safely.

    Skips single-quoted string literals (`'...'`) and `--` line comments so literal
    question marks inside SQL strings are preserved intact. Escapes literal `%` as `%%`.
    """
    out: list[str] = []
    i = 0
    n = len(sql)
    in_single = False
    in_line_comment = False

    while i < n:
        ch = sql[i]
        if in_line_comment:
            out.append(ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_single:
            if ch == "%":
                out.append("%%")
            else:
                out.append(ch)
            if ch == "'":
                if i + 1 < n and sql[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                in_single = False
            i += 1
            continue

        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            in_line_comment = True
            out.append("--")
            i += 2
            continue
        if ch == "'":
            in_single = True
            out.append(ch)
            i += 1
            continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        if ch == "%":
            out.append("%%")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def split_sql_statements(script: str) -> list[str]:
    """Split a semicolon-delimited DDL script respecting single-quoted string literals."""
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    in_line_comment = False
    i = 0
    n = len(script)

    while i < n:
        ch = script[i]
        if in_line_comment:
            buf.append(ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_single:
            buf.append(ch)
            if ch == "'":
                if i + 1 < n and script[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if ch == "-" and i + 1 < n and script[i + 1] == "-":
            in_line_comment = True
            buf.append("--")
            i += 2
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf.clear()
            i += 1
            continue
        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class DBCursor:
    """Thin cursor wrapper exposing consistent `fetchone`, `fetchall`, `rowcount`, `lastrowid`."""

    def __init__(self, raw_cursor: Any) -> None:
        self._cur = raw_cursor

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return list(self._cur.fetchall())

    @property
    def rowcount(self) -> int:
        return int(self._cur.rowcount)

    @property
    def lastrowid(self) -> int | None:
        return getattr(self._cur, "lastrowid", None)


class DBConnection:
    """Dialect-agnostic database connection wrapping either sqlite3 or psycopg2."""

    def __init__(self, raw_conn: Any, backend: str) -> None:
        self._conn = raw_conn
        self.backend = backend

    @property
    def is_postgres(self) -> bool:
        return self.backend == "postgresql"

    def execute(self, sql: str, params: Sequence[Any] = ()) -> DBCursor:
        if self.is_postgres:
            pg_sql = translate_qmark_to_pyformat(sql)
            cur = self._conn.cursor()
            cur.execute(pg_sql, tuple(params) if params else None)
            return DBCursor(cur)
        cur = self._conn.execute(sql, tuple(params))
        return DBCursor(cur)

    def executescript(self, sql_script: str) -> None:
        for stmt in split_sql_statements(sql_script):
            self.execute(stmt)

    def insert_returning_id(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Execute an INSERT statement and return the auto-generated `id` on both SQLite and PostgreSQL."""
        stripped = sql.strip().rstrip(";")
        if "RETURNING" not in stripped.upper():
            stripped = f"{stripped} RETURNING id"
        cur = self.execute(stripped, params)
        row = cur.fetchone()
        if row is not None:
            return int(row[0])
        if cur.lastrowid is not None:
            return int(cur.lastrowid)
        raise RuntimeError("INSERT statement did not return a generated id.")

    def table_columns(self, table_name: str) -> set[str]:
        if self.is_postgres:
            rows = self.execute(
                """
                SELECT column_name AS name
                FROM information_schema.columns
                WHERE table_schema = current_schema() AND table_name = ?
                """,
                (table_name,),
            ).fetchall()
            return {str(r["name"]) for r in rows}
        rows = self.execute(f"PRAGMA table_info({table_name})").fetchall()
        return {str(r["name"]) for r in rows}

    def table_exists(self, table_name: str) -> bool:
        if self.is_postgres:
            row = self.execute(
                """
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = current_schema() AND table_name = ?
                """,
                (table_name,),
            ).fetchone()
            return row is not None
        row = self.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
        return row is not None


class Database:
    """Thread-safe dual-backend database manager (PostgreSQL pool or SQLite WAL)."""

    def __init__(
        self,
        *,
        sqlite_path: str | Path | None = None,
        database_url: str | None = None,
        pool_min: int = 1,
        pool_max: int = 20,
    ) -> None:
        resolved_url = resolve_database_url(database_url)
        self.database_url = resolved_url
        self.sqlite_path: Path | None = Path(sqlite_path).resolve() if sqlite_path is not None else None
        self._lock = threading.RLock()
        self._pg_pool: Any = None
        self._closed = False

        if resolved_url and resolved_url.startswith("postgresql://"):
            self.backend = "postgresql"
            self._init_pg_pool(resolved_url, pool_min=pool_min, pool_max=pool_max)
        else:
            if self.sqlite_path is None:
                raise ValueError("sqlite_path is required when DATABASE_URL is not configured.")
            self.backend = "sqlite"
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            self._configure_sqlite_wal()

    @property
    def is_postgres(self) -> bool:
        return self.backend == "postgresql"

    def _init_pg_pool(self, dsn: str, *, pool_min: int, pool_max: int) -> None:
        try:
            import psycopg2
            from psycopg2.extras import DictCursor
            from psycopg2.pool import ThreadedConnectionPool
        except ImportError as exc:
            raise RuntimeError(
                "DATABASE_URL is configured for PostgreSQL, but `psycopg2-binary` is not installed. "
                "Install it with: pip install psycopg2-binary"
            ) from exc

        class _DictConnection(psycopg2.extensions.connection):
            def cursor(self, *args, **kwargs):
                kwargs.setdefault("cursor_factory", DictCursor)
                return super().cursor(*args, **kwargs)

        self._pg_pool = ThreadedConnectionPool(
            minconn=max(1, int(pool_min)),
            maxconn=max(2, int(pool_max)),
            dsn=dsn,
            connection_factory=_DictConnection,
            connect_timeout=10,
        )

    def _configure_sqlite_wal(self) -> None:
        assert self.sqlite_path is not None
        conn = sqlite3.connect(str(self.sqlite_path), timeout=15.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=15000")
        finally:
            conn.close()

    @contextmanager
    def connect(self) -> Iterator[DBConnection]:
        if self._closed:
            raise RuntimeError("Database pool has been closed.")
        if self.is_postgres:
            assert self._pg_pool is not None
            raw = self._pg_pool.getconn()
            broken = False
            try:
                wrapper = DBConnection(raw, "postgresql")
                yield wrapper
                raw.commit()
            except BaseException:
                try:
                    if not raw.closed:
                        raw.rollback()
                    else:
                        broken = True
                except Exception:
                    broken = True
                raise
            finally:
                self._pg_pool.putconn(raw, close=broken or bool(raw.closed))
            return

        assert self.sqlite_path is not None
        raw_sq = sqlite3.connect(str(self.sqlite_path), timeout=15.0)
        raw_sq.row_factory = sqlite3.Row
        try:
            raw_sq.execute("PRAGMA busy_timeout=15000")
            with raw_sq:
                yield DBConnection(raw_sq, "sqlite")
        finally:
            raw_sq.close()

    def healthcheck(self) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            with self.connect() as conn:
                row = conn.execute("SELECT 1").fetchone()
            ok = row is not None and int(row[0]) == 1
            return {
                "ok": ok,
                "backend": self.backend,
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
            }
        except Exception as exc:
            return {
                "ok": False,
                "backend": self.backend,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._pg_pool is not None:
                try:
                    self._pg_pool.closeall()
                except Exception:
                    pass
                self._pg_pool = None


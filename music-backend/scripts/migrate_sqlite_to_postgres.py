#!/usr/bin/env python3
"""Idempotent migration tool: SQLite (.usage.db) + disk JSON metadata -> unified PostgreSQL.

Usage (inside studio container or local Python with psycopg2-binary installed):
    python music-backend/scripts/migrate_sqlite_to_postgres.py \
        --usage-db /data/projects/.usage.db \
        --projects-root /data/projects \
        --database-url postgresql://harmony:PASSWORD@postgres:5432/harmony_auralis

Add `--dry-run` to inspect row counts without writing to PostgreSQL.
For Django Accounts (`db.sqlite3`), run Django's official dumpdata/loaddata:
    python manage.py dumpdata accounts roles_permissions --natural-foreign --indent 2 > accounts_dump.json
    DATABASE_URL=postgresql://... python manage.py migrate
    DATABASE_URL=postgresql://... python manage.py loaddata accounts_dump.json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

# Ensure `apps/` is importable when run as a standalone script
_BACKEND_DIR = Path(__file__).resolve().parents[1]
_APPS_DIR = _BACKEND_DIR / "apps"
if str(_APPS_DIR) not in sys.path:
    sys.path.insert(0, str(_APPS_DIR))

from cover_studio.db import Database  # noqa: E402
from cover_studio.job_store import DurableJobStore  # noqa: E402
from cover_studio.metadata_store import StudioMetadataStore  # noqa: E402
from cover_studio.usage_store import UsageStore  # noqa: E402

USAGE_TABLES: tuple[tuple[str, str, bool], ...] = (
    ("user_wallets", "user_id", False),
    ("gpu_usage_logs", "job_id", True),
    ("payment_orders", "order_code", False),
    ("wallet_transactions", "id", True),
    ("refund_requests", "id", True),
    ("practice_sessions", "id", True),
    ("public_shares", "token", False),
    ("system_state", "id", False),
    ("locked_users", "user_id", False),
)


def _sqlite_table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row is not None


def migrate_usage_and_metadata(
    *,
    usage_db: Path | None,
    projects_root: Path | None,
    target_db: Database,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Copy all Cover Studio usage tables and disk JSON metadata into `target_db` idempotently."""
    summary: dict[str, Any] = {
        "target_backend": target_db.backend,
        "dry_run": dry_run,
        "usage_tables": {},
        "metadata_synced": {"projects": 0, "takes": 0, "songscriptions": 0, "styles": 0},
    }

    # Ensure full schema exists on target DB before inserting rows
    root_for_init = projects_root or (usage_db.parent if usage_db else Path("."))
    UsageStore(root_for_init, db=target_db)
    meta_store = StudioMetadataStore(target_db)
    DurableJobStore(target_db)

    if usage_db is not None and usage_db.is_file():
        src = sqlite3.connect(f"file:{usage_db}?mode=ro", uri=True)
        src.row_factory = sqlite3.Row
        try:
            with target_db.connect() as dst:
                for table, conflict_col, has_serial_id in USAGE_TABLES:
                    if not _sqlite_table_exists(src, table):
                        summary["usage_tables"][table] = {"source_rows": 0, "migrated": 0}
                        continue
                    src_rows = src.execute(f"SELECT * FROM {table}").fetchall()
                    dst_cols = dst.table_columns(table)
                    migrated = 0
                    if src_rows and not dry_run:
                        src_cols = [c for c in src_rows[0].keys() if c in dst_cols]
                        col_list = ", ".join(src_cols)
                        placeholders = ", ".join(["?"] * len(src_cols))
                        sql = (
                            f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) "
                            f"ON CONFLICT({conflict_col}) DO NOTHING"
                        )
                        for row in src_rows:
                            cur = dst.execute(sql, tuple(row[c] for c in src_cols))
                            if cur.rowcount > 0:
                                migrated += 1
                        if has_serial_id and dst.is_postgres:
                            dst.execute(
                                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                                f"COALESCE((SELECT MAX(id) FROM {table}), 1), true)"
                            )
                    summary["usage_tables"][table] = {
                        "source_rows": len(src_rows),
                        "migrated": len(src_rows) if dry_run else migrated,
                    }
        finally:
            src.close()

    if projects_root is not None and projects_root.is_dir():
        if dry_run:
            p_count = sum(1 for d in projects_root.iterdir() if d.is_dir() and (d / "project.json").is_file())
            ss_dir = projects_root / ".songscriptions"
            ss_count = (
                sum(1 for d in ss_dir.iterdir() if d.is_dir() and (d / "item.json").is_file())
                if ss_dir.is_dir()
                else 0
            )
            st_dir = projects_root / ".styles"
            st_count = len(list(st_dir.glob("*.json"))) if st_dir.is_dir() else 0
            summary["metadata_synced"] = {
                "projects": p_count,
                "takes": 0,
                "songscriptions": ss_count,
                "styles": st_count,
            }
        else:
            summary["metadata_synced"] = meta_store.sync_from_disk(projects_root)

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate Harmony Auralis SQLite + JSON metadata to PostgreSQL.")
    parser.add_argument("--usage-db", type=Path, default=None, help="Path to source Cover Studio .usage.db")
    parser.add_argument("--projects-root", type=Path, default=None, help="Path to Cover Studio projects directory")
    parser.add_argument("--database-url", required=True, help="Target PostgreSQL DATABASE_URL")
    parser.add_argument("--dry-run", action="store_true", help="Inspect source counts without writing")
    args = parser.parse_args(argv)

    usage_db = args.usage_db
    if usage_db is None and args.projects_root is not None:
        candidate = args.projects_root / ".usage.db"
        if candidate.is_file():
            usage_db = candidate

    target = Database(database_url=args.database_url)
    try:
        result = migrate_usage_and_metadata(
            usage_db=usage_db,
            projects_root=args.projects_root,
            target_db=target,
            dry_run=args.dry_run,
        )
    finally:
        target.close()

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


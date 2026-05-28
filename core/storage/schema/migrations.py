"""Idempotent schema migrations.

Reads the current schema version from the `schema_version` table (created by
`metadata_schema.sql`) and applies any pending migration steps in order.
Each step runs inside a transaction. Re-running the migration on an already
current DB is a cheap version check + no-op.

How to add a new migration:
  1. Add the SQL/Python in a new function below.
  2. Append an entry to `_MIGRATIONS` with the target version.
  3. Both the from-scratch schema and the migration path must produce the
     same end state.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

logger = logging.getLogger(__name__)

_SCHEMA_DIR = Path(__file__).parent


def _current_version(conn: sqlite3.Connection) -> int:
    """Read the current schema version, defaulting to 1 for legacy DBs."""
    try:
        row = conn.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
    except sqlite3.OperationalError:
        # `schema_version` may not exist on very old installs — treat as v1
        # which matches what `metadata_schema.sql` inserts by default.
        return 1
    return int(row[0]) if row else 1


def _set_version(conn: sqlite3.Connection, version: int) -> None:
    # `schema_version` is a single-row table — update in place, or insert if
    # somehow empty (defensive for hand-edited DBs).
    cur = conn.execute("UPDATE schema_version SET version = ?", (version,))
    if cur.rowcount == 0:
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))


def _apply_v2_clusters(conn: sqlite3.Connection) -> None:
    """v2: add `clusters` and `cluster_members` tables."""
    sql = (_SCHEMA_DIR / "clusters_schema.sql").read_text(encoding="utf-8")
    conn.executescript(sql)


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r[1] == column for r in rows)


def _apply_v3_hierarchy_and_skills(conn: sqlite3.Connection) -> None:
    """v3: add cluster hierarchy columns + per-skill SQLite tables.

    The SQL file has unconditional `ALTER TABLE ADD COLUMN` statements
    (sqlite has no `ALTER ... IF NOT EXISTS`). We split out those three
    statements and guard each one so re-running the migration step is
    safe on partially-applied DBs.
    """
    sql = (_SCHEMA_DIR / "v3_hierarchy_and_skills.sql").read_text(encoding="utf-8")

    # Guarded ALTER TABLE clusters ADD COLUMN ...
    for column, ddl in (
        ("parent_id", "ALTER TABLE clusters ADD COLUMN parent_id INTEGER REFERENCES clusters(id) ON DELETE CASCADE"),
        ("level", "ALTER TABLE clusters ADD COLUMN level TEXT NOT NULL DEFAULT 'feature'"),
        ("kind", "ALTER TABLE clusters ADD COLUMN kind TEXT"),
    ):
        if not _column_exists(conn, "clusters", column):
            conn.execute(ddl)

    # Strip the ALTER statements out of the SQL before executescript runs
    # the rest. We split on the "-- ── Clusters: hierarchy" header and
    # take everything from the next section onward.
    marker = "-- ── Django"
    idx = sql.find(marker)
    if idx == -1:
        # Defensive: if the marker moves, just execute the whole script
        # but expect the alters to no-op (they were guarded above).
        rest = sql
    else:
        rest = sql[idx:]
    conn.executescript(rest)


# (target_version, applier). Steps run in order; each step is idempotent
# because every CREATE uses IF NOT EXISTS.
_MIGRATIONS: list[tuple[int, callable]] = [
    (2, _apply_v2_clusters),
    (3, _apply_v3_hierarchy_and_skills),
]


def run(conn: sqlite3.Connection) -> None:
    """Apply any pending migrations. Safe to call on every startup."""
    current = _current_version(conn)
    for target, applier in _MIGRATIONS:
        if current >= target:
            continue
        logger.info("applying schema migration: v%d → v%d", current, target)
        applier(conn)
        _set_version(conn, target)
        conn.commit()
        current = target

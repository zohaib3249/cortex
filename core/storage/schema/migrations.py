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


# (target_version, applier). Steps run in order; each step is idempotent
# because every CREATE uses IF NOT EXISTS.
_MIGRATIONS: list[tuple[int, callable]] = [
    (2, _apply_v2_clusters),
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

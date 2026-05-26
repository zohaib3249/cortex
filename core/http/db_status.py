"""SQLite metadata DB status for multi-process diagnostics."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def metadata_db_path(storage) -> Path:
    return Path(storage._db._db_path)


def probe_sqlite_status(db_path: Path) -> dict:
    """
    Check whether the metadata DB can accept a write lock.
    Other Cortex processes (cortex start, cortex serve) hold the same file.
    """
    out: dict = {
        "path": str(db_path),
        "exists": db_path.is_file(),
        "writable": True,
        "journal_mode": "wal",
        "busy_timeout_ms": 60_000,
        "hint": None,
    }
    if not out["exists"]:
        out["hint"] = "Database will be created on first index."
        return out

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=2.0)
        row = conn.execute("PRAGMA journal_mode").fetchone()
        if row:
            out["journal_mode"] = str(row[0])
        conn.execute("BEGIN IMMEDIATE")
        conn.rollback()
    except sqlite3.OperationalError as e:
        out["writable"] = False
        msg = str(e).lower()
        if "locked" in msg:
            out["hint"] = (
                "Another process holds the database (cortex start or Cursor MCP cortex serve). "
                "Stop the daemon and disable MCP before a standalone `cortex reindex`, "
                "or run reindex from this dashboard while the daemon is running (same process)."
            )
        else:
            out["hint"] = str(e)
    finally:
        if conn is not None:
            conn.close()

    return out

import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)

_SCHEMA_FILE = Path(__file__).parent.parent / "schema" / "metadata_schema.sql"
_BUSY_TIMEOUT_MS = 60_000
_MAX_INIT_ATTEMPTS = 8

# How many times to retry a single write when SQLite says "locked".
# `busy_timeout` already handles transient contention, but when several
# cortex processes (cortex start + cortex serve from Cursor + a manual
# reindex) touch the same DB at once, busy_timeout exhausts and bubbles
# up an OperationalError. We retry with exponential backoff so the user
# doesn't see watcher errors for what is recoverable contention.
_LOCK_RETRY_MAX = 6
_LOCK_RETRY_BASE_S = 0.10


class DatabaseLockedError(sqlite3.OperationalError):
    """SQLite metadata DB is in use by another Cortex process."""


def _locked_help(db_path: Path) -> str:
    return (
        f"Database locked: {db_path}\n"
        "Another Cortex process is using it (usually `cortex start` or Cursor MCP `cortex serve`).\n"
        "Fix:\n"
        "  1. cortex stop\n"
        "  2. Disable Cortex MCP in Cursor (or close the editor), wait a few seconds\n"
        "  3. .venv/bin/cortex reindex"
    )


class SqliteAdapter:
    def __init__(self, db_path: str):
        self._db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()

    def initialize(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        last_err: Exception | None = None

        for attempt in range(_MAX_INIT_ATTEMPTS):
            try:
                self._connect()
                self._apply_schema_if_needed()
                logger.info("sqlite initialized: %s", self._db_path)
                return
            except sqlite3.OperationalError as e:
                last_err = e
                if "locked" not in str(e).lower():
                    raise
                wait = min(2.0, 0.25 * (2**attempt))
                logger.warning(
                    "sqlite locked (attempt %d/%d), retry in %.1fs…",
                    attempt + 1,
                    _MAX_INIT_ATTEMPTS,
                    wait,
                )
                self.close()
                time.sleep(wait)

        raise DatabaseLockedError(_locked_help(self._db_path)) from last_err

    def _connect(self) -> None:
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")

    def _schema_present(self) -> bool:
        row = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='files'"
        ).fetchone()
        return row is not None

    def _apply_schema_if_needed(self) -> None:
        if not self._schema_present():
            schema = _SCHEMA_FILE.read_text(encoding="utf-8")
            self._conn.executescript(schema)
            self._conn.commit()
        # Always run the migration runner: it's a cheap version check on
        # already-current DBs and the only way existing installs pick up
        # new tables (see core/storage/schema/migrations.py).
        from core.storage.schema import migrations
        migrations.run(self._conn)

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SqliteAdapter not initialized")
        return self._conn

    @contextmanager
    def atomic(self):
        """Hold the DB lock for multi-statement index writes (one file at a time)."""
        with self._lock:
            yield

    def execute(self, sql: str, params=()) -> sqlite3.Cursor:
        with self._lock:
            return self._with_lock_retry(lambda: self.conn.execute(sql, params))

    def executemany(self, sql: str, params) -> sqlite3.Cursor:
        with self._lock:
            return self._with_lock_retry(lambda: self.conn.executemany(sql, params))

    def commit(self) -> None:
        with self._lock:
            self._with_lock_retry(self.conn.commit)

    def _with_lock_retry(self, fn):
        """Retry an inner DB call when SQLite reports `database is locked`.

        Required when more than one cortex process is writing to the same
        SQLite file (e.g. `cortex start` daemon + `cortex serve` from
        Cursor MCP + a manual reindex). `busy_timeout` covers normal
        contention; this loop covers the case where one of the other
        processes is mid-batch and holds the WAL writer for longer than
        the timeout. The lock is released eventually because every
        writer calls `commit()` within bounded work; this is a backoff,
        not a hold-forever.
        """
        last_err: sqlite3.OperationalError | None = None
        for attempt in range(_LOCK_RETRY_MAX):
            try:
                return fn()
            except sqlite3.OperationalError as e:
                if "locked" not in str(e).lower():
                    raise
                last_err = e
                # Exponential backoff with mild jitter via attempt count.
                wait = min(2.0, _LOCK_RETRY_BASE_S * (2**attempt))
                logger.debug(
                    "sqlite locked on write (attempt %d/%d), retry in %.2fs",
                    attempt + 1, _LOCK_RETRY_MAX, wait,
                )
                time.sleep(wait)
        # Exhausted — let the caller decide (cluster worker logs+drops,
        # indexer logs+drops; both are best-effort writes).
        assert last_err is not None
        raise last_err

    def close(self) -> None:
        with self._lock:
            if self._conn:
                self._conn.close()
                self._conn = None

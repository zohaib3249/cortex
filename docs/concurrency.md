# SQLite and multi-process concurrency

Cortex stores symbol metadata in **SQLite** at `.cortex/metadata.db` (configurable in `cortex.toml`).

## How locking works

- **WAL mode** (`PRAGMA journal_mode=WAL`) — readers do not block readers; one writer at a time.
- **Busy timeout** — 60 seconds; the adapter retries on `database is locked` during open.
- **Per-write retry layer** — `SqliteAdapter.execute / executemany / commit` wrap every write in a small exponential-backoff loop (6 attempts) so when several Cortex processes (e.g. `cortex start` daemon + Cursor's `cortex serve` + a manual reindex) contend for the writer, the user sees recoverable contention instead of watcher errors.
- **Passive mode** — `cortex serve` detects when another Cortex daemon already owns the repo (matching `repo_path` in `/api/status`) and skips its own writers (watcher + cluster engine) so the two processes don't fight for the write lock.
- **Batch writes** — reindex uses `begin_batch()` / `end_batch()` to reduce commit churn.

## Multiple processes

These each open the **same** database file:

| Process | When |
|---------|------|
| `cortex start` | Daemon + watcher + dashboard |
| `cortex serve` | Cursor/Claude MCP (may also start HTTP on the same port) |
| `cortex reindex` | Standalone CLI (separate process) |

**Rule of thumb**

- **Dashboard reindex** (`Operations → Reindex`) runs inside the daemon process — safe while `cortex start` is running; no second DB connection from CLI.
- **CLI `cortex reindex`** opens its own connection — stop other Cortex processes first if you see `Database locked`.

```bash
cortex stop
# Disable Cortex MCP in Cursor, wait a few seconds
.venv/bin/cortex reindex
```

Check who holds the file:

```bash
lsof .cortex/metadata.db
```

## API

- `GET /api/db/status` — writable probe + journal mode + hint text
- `GET /api/status` — includes `database` and `reindex` fields

## Live reindex logs

Reindex started from the dashboard publishes WebSocket events:

- `REINDEX_LOG` — `{ "line": "...", "level": "info"|"error" }`
- `REINDEX_DONE` — summary stats or error
- `GRAPH_UPDATED` / `SYMBOLS_UPDATED` — refresh graph and stats in the UI

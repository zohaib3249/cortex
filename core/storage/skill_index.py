"""Persist rich skill metadata in SQLite.

Replaces the legacy `.cortex/skill_index/<skill>.json` files. Each skill's
data is stored as one JSON blob row in `skill_blob` (cheap, schema-free,
matches the old JSON shape exactly), AND skills that want relational
queries can also write to their dedicated tables (django_models etc.)
defined in `v3_hierarchy_and_skills.sql`.

The public API is unchanged so existing skill code keeps working:
    store.save("django", data)
    store.load("django")              # dict or None
    store.load_all()                  # {skill: data}
    store.merge_file(skill, key, data)
    store.remove_file(skill, file)

A boot-time helper `purge_legacy_json(project_root)` deletes any stale
`.cortex/skill_index/*.json` files so we don't keep two sources of truth.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from pathlib import Path

logger = logging.getLogger(__name__)


def _j(value) -> str:
    """json.dumps with default=str so Path / dataclass leaks don't break
    the structured writers. Skills occasionally hand us payloads with
    PosixPath objects nested inside lists/dicts — we coerce to str."""
    return json.dumps(value, default=str)


def _ensure_blob_table(conn: sqlite3.Connection) -> None:
    """Idempotent — `skill_blob` is not defined in the migration script
    because skills create it lazily the first time anyone writes."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS skill_blob ("
        "  skill TEXT PRIMARY KEY,"
        "  updated_at REAL NOT NULL DEFAULT 0,"
        "  data TEXT NOT NULL DEFAULT '{}'"
        ")"
    )


class SkillIndexStore:
    """SQLite-backed replacement for the JSON files.

    Constructor signature is kept the same as before (takes `project_root`)
    so existing skill code passing a Path still works — we look up the
    project's metadata.db relative to that root.
    """

    def __init__(self, project_root: Path):
        self._root = Path(project_root).resolve()
        self._db_path = self._root / ".cortex" / "metadata.db"
        # We open our own connection here because skills construct the
        # store BEFORE the daemon's StorageManager is necessarily ready.
        # WAL mode means concurrent readers/writers are fine.
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None

    def _open(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=30000")
            _ensure_blob_table(self._conn)
        return self._conn

    def save(self, skill: str, data: dict) -> None:
        conn = self._open()
        payload = json.dumps(data, default=str)
        conn.execute(
            "INSERT INTO skill_blob (skill, updated_at, data) VALUES (?, ?, ?)"
            " ON CONFLICT(skill) DO UPDATE SET updated_at=excluded.updated_at,"
            " data=excluded.data",
            (skill, time.time(), payload),
        )
        # Skills with dedicated relational tables get a second write so SQL
        # queries (and the new hierarchical cluster engine) can read them
        # without parsing the blob. Falls back gracefully if anything fails.
        try:
            if skill == "django":
                _write_django_tables(conn, data)
            elif skill == "nextjs":
                _write_nextjs_tables(conn, data)
        except Exception as e:
            logger.warning("structured write for skill %s failed: %s", skill, e)
        conn.commit()

    def load(self, skill: str) -> dict | None:
        try:
            conn = self._open()
            row = conn.execute(
                "SELECT data FROM skill_blob WHERE skill = ?", (skill,)
            ).fetchone()
        except sqlite3.OperationalError as e:
            logger.debug("skill_blob unavailable for %s: %s", skill, e)
            return None
        if row is None:
            return None
        try:
            return json.loads(row[0])
        except Exception as e:
            logger.warning("skill index decode %s: %s", skill, e)
            return None

    def load_all(self) -> dict[str, dict]:
        try:
            conn = self._open()
            rows = conn.execute("SELECT skill, data FROM skill_blob").fetchall()
        except sqlite3.OperationalError:
            return {}
        out: dict[str, dict] = {}
        for skill, data in rows:
            try:
                out[skill] = json.loads(data)
            except Exception:
                continue
        return out

    def remove_file(self, skill: str, file_path: str | Path) -> bool:
        """Drop one file entry from a skill index (on delete).

        Compatible with the old JSON shape: only mutates the `files` dict
        inside the skill blob if present.
        """
        data = self.load(skill)
        if not data or "files" not in data:
            return False
        files = data["files"]
        resolved = str(Path(file_path).resolve())
        removed = False
        for key in list(files.keys()):
            if key == resolved or key.endswith(str(file_path)) or resolved in key:
                del files[key]
                removed = True
        if removed:
            self.save(skill, data)
        return removed

    def merge_file(self, skill: str, file_key: str, file_data: dict) -> None:
        current = self.load(skill) or {"files": {}, "summary": {}}
        files = current.setdefault("files", {})
        files[file_key] = file_data
        self.save(skill, current)


# ── per-skill structured writers ───────────────────────────────────────


def _write_django_tables(conn: sqlite3.Connection, data: dict) -> None:
    """Mirror the django.json payload into the relational tables defined
    by v3_hierarchy_and_skills.sql. Idempotent: wipes + repopulates each
    table from the blob payload, so a partial state is impossible.

    Expected `data` shape (matches what skills/django/skill.py persists):
        {
          "summary": {...},
          "api_chains": [...],
          "models":      {name: {file, line, docstring, fields, relationships, meta}, ...},
          "viewsets":    {name: {file, line, bases, queryset, ...}, ...},
          "serializers": {name: {file, model, fields_declaration, fields, ...}, ...},
          "url_configs": [ {file, patterns, routers, includes}, ... ],
        }
    Any missing top-level key is treated as empty.
    """
    conn.execute("DELETE FROM django_models")
    for name, m in (data.get("models") or {}).items():
        if not isinstance(m, dict):
            continue
        conn.execute(
            "INSERT OR REPLACE INTO django_models"
            " (name, file, line, docstring, fields, relationships, meta)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                m.get("name", name), str(m.get("file", "")), int(m.get("line", 0) or 0),
                m.get("docstring"),
                _j(m.get("fields", [])),
                _j(m.get("relationships", [])),
                _j(m.get("meta", {})),
            ),
        )

    conn.execute("DELETE FROM django_serializers")
    for name, s in (data.get("serializers") or {}).items():
        if not isinstance(s, dict):
            continue
        conn.execute(
            "INSERT OR REPLACE INTO django_serializers"
            " (name, file, model, fields_declaration, fields, nested, validators)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                s.get("name", name), str(s.get("file", "")),
                s.get("model"),
                _j(s.get("fields_declaration", {})),
                _j(s.get("fields", [])),
                _j(s.get("nested", [])),
                _j(s.get("validators", [])),
            ),
        )

    conn.execute("DELETE FROM django_viewsets")
    for name, vs in (data.get("viewsets") or {}).items():
        if not isinstance(vs, dict):
            continue
        conn.execute(
            "INSERT OR REPLACE INTO django_viewsets"
            " (name, file, line, bases, queryset, permissions, filter_backends,"
            "  serializer_class, actions, docstring)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                vs.get("name", name), str(vs.get("file", "")),
                int(vs.get("line", 0) or 0),
                _j(vs.get("bases", [])),
                vs.get("queryset"),
                _j(vs.get("permission_classes", vs.get("permissions", []))),
                _j(vs.get("filter_backends", [])),
                vs.get("serializer_class"),
                _j(vs.get("actions", [])),
                vs.get("docstring"),
            ),
        )

    conn.execute("DELETE FROM django_url_configs")
    for cfg in (data.get("url_configs") or []):
        if not isinstance(cfg, dict):
            continue
        conn.execute(
            "INSERT OR REPLACE INTO django_url_configs (file, patterns, routers, includes)"
            " VALUES (?, ?, ?, ?)",
            (
                str(cfg.get("file", "")),
                _j(cfg.get("patterns", [])),
                _j(cfg.get("routers", [])),
                _j(cfg.get("includes", [])),
            ),
        )

    conn.execute("DELETE FROM django_api_chains")
    for chain in (data.get("api_chains") or []):
        if not isinstance(chain, dict):
            continue
        conn.execute(
            "INSERT INTO django_api_chains"
            " (url, method, view, viewset, serializer, model, file, type, payload)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                chain.get("url"),
                chain.get("method"),
                chain.get("view"),
                chain.get("viewset"),
                chain.get("serializer"),
                chain.get("model"),
                chain.get("file"),
                chain.get("type", "urlpattern"),
                _j(chain),
            ),
        )


def _write_nextjs_tables(conn: sqlite3.Connection, data: dict) -> None:
    """Mirror nextjs.json into nextjs_routes / nextjs_api_routes /
    nextjs_server_actions / nextjs_files."""
    conn.execute("DELETE FROM nextjs_routes")
    for r in (data.get("routes") or []):
        if not isinstance(r, dict):
            continue
        path = r.get("path")
        if not path:
            continue
        conn.execute(
            "INSERT OR REPLACE INTO nextjs_routes (path, file, line, kind)"
            " VALUES (?, ?, ?, ?)",
            (path, str(r.get("file", "")), int(r.get("line", 0) or 0), r.get("kind")),
        )

    conn.execute("DELETE FROM nextjs_api_routes")
    for r in (data.get("api_routes") or []):
        if not isinstance(r, dict):
            continue
        conn.execute(
            "INSERT OR REPLACE INTO nextjs_api_routes (path, method, file, line)"
            " VALUES (?, ?, ?, ?)",
            (
                r.get("path", ""), r.get("method", "GET"),
                str(r.get("file", "")), int(r.get("line", 0) or 0),
            ),
        )

    conn.execute("DELETE FROM nextjs_server_actions")
    for sa in (data.get("server_actions") or []):
        if not isinstance(sa, dict):
            continue
        conn.execute(
            "INSERT OR REPLACE INTO nextjs_server_actions (name, file, line, args)"
            " VALUES (?, ?, ?, ?)",
            (
                sa.get("name", ""), str(sa.get("file", "")),
                int(sa.get("line", 0) or 0),
                _j(sa.get("args", [])),
            ),
        )

    conn.execute("DELETE FROM nextjs_files")
    for path, fd in (data.get("files") or {}).items():
        if not isinstance(fd, dict):
            continue
        conn.execute(
            "INSERT OR REPLACE INTO nextjs_files (file, data) VALUES (?, ?)",
            (str(path), _j(fd)),
        )


def purge_legacy_json(project_root: Path) -> int:
    """Delete any `.cortex/skill_index/*.json` files left over from the old
    JSON-based store. Called once at daemon start after the schema v3
    migration succeeds. Returns the number of files removed.

    We do NOT migrate the data — the user explicitly asked for a clean
    cut: the next reindex repopulates the SQLite tables from source.
    """
    legacy_dir = Path(project_root).resolve() / ".cortex" / "skill_index"
    if not legacy_dir.is_dir():
        return 0
    removed = 0
    for p in legacy_dir.glob("*.json"):
        try:
            p.unlink()
            removed += 1
        except OSError as e:
            logger.warning("could not remove legacy %s: %s", p, e)
    # Try to remove the directory itself (only if now empty).
    try:
        legacy_dir.rmdir()
    except OSError:
        pass  # not empty (user files?) — leave alone
    if removed:
        logger.info("removed %d legacy skill_index JSON files", removed)
    return removed

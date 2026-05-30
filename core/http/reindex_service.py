"""Background reindex for the HTTP daemon (WebSocket log stream)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from core.http.event_bus import get_bus
from core.indexing.reindex_runner import run_parallel_reindex
from core.metadata.metadata_engine import MetadataEngine
from core.parser.language_registry import language_for
from core.watcher.ignore_rules import IgnoreRules

logger = logging.getLogger(__name__)


class ReindexService:
    def __init__(
        self,
        storage,
        graph_engine,
        skill_loader,
        repo_path: Path,
        watcher_ignore: list[str] | None = None,
        active_skills: list[str] | None = None,
    ):
        self._storage = storage
        self._graph = graph_engine
        self._skill_loader = skill_loader
        self._repo_path = Path(repo_path).resolve()
        self._ignore = watcher_ignore or []
        self._active_skills = list(active_skills or [])
        self._lock = asyncio.Lock()
        self._running = False
        self._last_result: dict | None = None

    @property
    def running(self) -> bool:
        return self._running

    def status(self) -> dict:
        return {
            "running": self._running,
            "last": self._last_result,
        }

    def _emit(self, line: str, level: str = "info") -> None:
        get_bus().publish("REINDEX_LOG", {"line": line, "level": level})

    async def start(
        self,
        *,
        workers: int = 0,
        full: bool = False,
        with_skills: bool = False,
    ) -> dict:
        if self._running:
            return {"error": "reindex already running", "running": True}

        async with self._lock:
            if self._running:
                return {"error": "reindex already running", "running": True}
            self._running = True
            self._last_result = None

        asyncio.create_task(
            self._run(workers=workers, full=full, with_skills=with_skills),
            name="cortex-reindex",
        )
        return {"status": "started", "running": True}

    async def _run(self, *, workers: int, full: bool, with_skills: bool) -> None:
        try:
            self._emit("Starting reindex…")
            if full:
                self._emit("Full reindex — all indexable files", "info")

            if self._graph is None:
                raise RuntimeError("Graph engine not available")

            self._graph.reset_for_reindex()
            meta_engine = MetadataEngine(self._storage, self._graph)

            ignore = IgnoreRules(self._ignore, self._repo_path, active_skills=self._active_skills)
            # Same composition as `cortex reindex`: include files claimed
            # by an active skill even if the core parser doesn't know the
            # language (Dart, Go, C#).
            import fnmatch as _fnmatch
            import importlib as _importlib
            skill_patterns: list[str] = []
            for name in (self._active_skills or []):
                try:
                    mod = _importlib.import_module(f"skills.{name}.skill")
                    cls = getattr(mod, "SKILL_CLASS", None)
                    if cls is None:
                        continue
                    skill_patterns.extend(getattr(cls, "file_patterns", []) or [])
                except Exception:
                    continue

            def _claimed(p: Path) -> bool:
                if not skill_patterns:
                    return False
                pn = p.name
                return any(_fnmatch.fnmatch(pn, pat) for pat in skill_patterns)

            files = [
                p for p in ignore.iter_indexable_files()
                if language_for(p) is not None or _claimed(p)
            ]
            worker_count = workers if workers > 0 else None
            skills_note = (
                ", ".join(self._active_skills)
                if with_skills and self._active_skills
                else "core only"
            )
            self._emit(
                f"Indexing {len(files)} files "
                f"(workers: {worker_count or 'auto'}, skills: {skills_note})"
            )

            def emit_sync(msg: str) -> None:
                self._emit(msg)

            indexed, errors = await asyncio.to_thread(
                run_parallel_reindex,
                files,
                self._repo_path,
                meta_engine,
                workers=worker_count,
                emit=emit_sync,
            )

            if with_skills and self._active_skills and self._skill_loader:
                from core.watcher.change_event import ChangeEvent, ChangeType
                from core.watcher.dispatcher import get_registry

                self._emit(f"Skill pass ({', '.join(self._active_skills)})…")
                for i, f in enumerate(files, 1):
                    await get_registry().dispatch(
                        ChangeEvent(path=f.resolve(), type=ChangeType.MODIFIED)
                    )
                    if i % 25 == 0 or i == len(files):
                        self._emit(f"  skill pass {i}/{len(files)} files")

            stats = self._storage.stats()
            gstats = self._graph.stats() if self._graph else {}
            self._last_result = {
                "indexed": indexed,
                "errors": errors,
                "files": stats.get("files"),
                "symbols": stats.get("symbols"),
                "graph_nodes": gstats.get("nodes"),
                "graph_edges": gstats.get("edges"),
            }
            self._emit(
                f"Done — {indexed} files indexed ({errors} errors), "
                f"{stats.get('symbols', 0)} symbols, "
                f"{gstats.get('nodes', 0)} graph nodes"
            )
            get_bus().publish("REINDEX_DONE", self._last_result)
            get_bus().publish("GRAPH_UPDATED", gstats)
            get_bus().publish("SYMBOLS_UPDATED", stats)
        except Exception as e:
            logger.exception("reindex failed")
            self._emit(str(e), "error")
            self._last_result = {"error": str(e)}
            get_bus().publish("REINDEX_DONE", self._last_result)
        finally:
            self._running = False

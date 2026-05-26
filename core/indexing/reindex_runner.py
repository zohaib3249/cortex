"""Parallel repository reindex with folder-level progress logging."""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from core.indexing.progress_log import ReindexProgress, folder_groups
from core.metadata.metadata_engine import MetadataEngine
from core.parser.parser_engine import ParserEngine

logger = logging.getLogger(__name__)

_thread_local = threading.local()


def _parser() -> ParserEngine:
    if not hasattr(_thread_local, "parser"):
        _thread_local.parser = ParserEngine()
    return _thread_local.parser


def _parse_file(path: Path) -> tuple[Path, object | None, str | None]:
    try:
        return path, _parser().parse(path), None
    except Exception as e:
        return path, None, str(e)


def run_parallel_reindex(
    files: list[Path],
    repo_root: Path,
    meta_engine: MetadataEngine,
    *,
    workers: int | None = None,
    emit: Callable[[str], None] | None = None,
) -> tuple[int, int]:
    """
    Parse files in a thread pool (per folder group); apply metadata + graph on main thread.
    Returns (indexed_count, error_count).
    """
    if not files:
        return 0, 0

    workers = workers or min(32, (os.cpu_count() or 4) * 2)
    groups = folder_groups(files, repo_root)
    progress = ReindexProgress(repo_root, len(files), emit=emit)
    progress.log_plan(groups)
    progress.start_heartbeat()

    write_lock = threading.Lock()
    symbols = meta_engine._indexer._storage.symbols
    symbols.begin_batch()

    indexed = 0
    errors = 0
    t0 = time.monotonic()

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for (level1, level2), paths in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1])):
                progress.begin_group(level1, level2, len(paths))
                group_ok = 0
                group_err = 0

                futures = [pool.submit(_parse_file, fp) for fp in paths]
                for future in as_completed(futures):
                    path, result, err = future.result()
                    progress.tick_file()

                    if err or result is None:
                        group_err += 1
                        if err:
                            logger.debug("reindex parse error %s: %s", path, err)
                        continue

                    with write_lock:
                        meta_engine.process(result)
                        group_ok += 1

                indexed += group_ok
                errors += group_err
                progress.finish_group(level1, level2, group_ok, group_err)

    finally:
        symbols.end_batch()
        if meta_engine._graph is not None:
            progress._say("Saving graph snapshot…")
            meta_engine._graph._storage.maybe_persist_snapshot(force=True)

    progress.finish_all(indexed, errors, time.monotonic() - t0)
    return indexed, errors

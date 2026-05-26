"""Folder-scoped progress logging for reindex (top + second level)."""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Callable

logger = logging.getLogger(__name__)

Emit = Callable[[str], None]


def folder_groups(files: list[Path], repo_root: Path) -> dict[tuple[str, str], list[Path]]:
    """Group files by (level-1, level-2) project-relative path segments."""
    groups: dict[tuple[str, str], list[Path]] = defaultdict(list)
    root = repo_root.resolve()
    for fp in files:
        try:
            rel = fp.resolve().relative_to(root)
        except ValueError:
            rel = Path(fp.name)
        parts = rel.parts
        if not parts:
            key = (".", "")
        elif len(parts) == 1:
            key = (parts[0], "")
        elif len(parts) == 2:
            key = (parts[0], "")
        else:
            key = (parts[0], parts[1])
        groups[key].append(fp)
    return dict(groups)


class ReindexProgress:
    """Log start/done per top-level and second-level folder (not per file)."""

    def __init__(
        self,
        repo_root: Path,
        total_files: int,
        *,
        emit: Emit | None = None,
        heartbeat_s: float = 5.0,
    ) -> None:
        self._root = repo_root.resolve()
        self._total = total_files
        self._done = 0
        self._emit = emit or _default_emit
        self._heartbeat_s = heartbeat_s
        self._heartbeat_stop = threading.Event()
        self._heartbeat_thread: threading.Thread | None = None
        self._current_label = ""
        self._group_done = 0
        self._group_total = 0

    def _say(self, message: str) -> None:
        self._emit(message)
        logger.debug("%s", message)

    def start_heartbeat(self) -> None:
        if self._heartbeat_s <= 0 or self._total == 0:
            return
        self._heartbeat_stop.clear()
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop, name="reindex-heartbeat", daemon=True
        )
        self._heartbeat_thread.start()

    def stop_heartbeat(self) -> None:
        self._heartbeat_stop.set()
        if self._heartbeat_thread is not None:
            self._heartbeat_thread.join(timeout=1.0)
            self._heartbeat_thread = None

    def _heartbeat_loop(self) -> None:
        while not self._heartbeat_stop.wait(self._heartbeat_s):
            if self._current_label:
                self._say(
                    f"  … {self._current_label} ({self._group_done}/{self._group_total} in folder, "
                    f"{self._done}/{self._total} total)"
                )
            else:
                self._say(f"  … indexing ({self._done}/{self._total} files)")

    def log_plan(self, groups: dict[tuple[str, str], list[Path]]) -> None:
        tops: dict[str, int] = defaultdict(int)
        for (l1, _l2), paths in groups.items():
            tops[l1] += len(paths)
        top_summary = ", ".join(f"{k} ({v})" for k, v in sorted(tops.items(), key=lambda x: -x[1])[:12])
        if len(tops) > 12:
            top_summary += f", +{len(tops) - 12} more"
        self._say(
            f"Plan: {self._total} files in {len(groups)} folder groups — {top_summary or '(root)'}"
        )

    def begin_group(self, level1: str, level2: str, count: int) -> None:
        self._group_done = 0
        self._group_total = count
        if level2:
            self._current_label = f"{level1}/{level2}/"
            self._say(f"→ {self._current_label} ({count} files)")
        else:
            self._current_label = f"{level1}/"
            self._say(f"→ {self._current_label} ({count} files)")

    def tick_file(self) -> None:
        self._done += 1
        self._group_done += 1

    def finish_group(self, level1: str, level2: str, indexed: int, errors: int) -> None:
        label = f"{level1}/{level2}/" if level2 else f"{level1}/"
        if errors:
            self._say(f"✓ {label} — {indexed} indexed, {errors} errors")
        else:
            self._say(f"✓ {label} — {indexed} indexed")
        self._current_label = ""

    def finish_all(self, indexed: int, errors: int, elapsed_s: float) -> None:
        self.stop_heartbeat()
        rate = indexed / elapsed_s if elapsed_s > 0 else 0
        self._say(
            f"Done: {indexed}/{self._total} files in {elapsed_s:.1f}s "
            f"({rate:.1f} files/s), {errors} errors"
        )


def _default_emit(message: str) -> None:
    print(message, flush=True)

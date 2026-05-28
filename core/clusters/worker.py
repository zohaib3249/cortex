"""Cluster worker — single-consumer queue with per-file debounce.

Lifecycle:
  - daemon/bootstrap.py creates one ClusterWorker if `[clusters] enabled`.
  - worker.start() runs as an asyncio.Task on the main loop.
  - watcher emits SYMBOLS_UPDATED → bootstrap.py forwards (file, reason)
    to worker.submit(); never blocks the dispatcher path.
  - worker collapses duplicate (file, reason) tuples that arrive within
    `debounce_s` and dispatches the actual rebuild to a single-worker
    ThreadPoolExecutor so CPU stays off the asyncio loop.

Why a private queue (not the event bus): the bus is sized for fan-out to
many subscribers (dashboard, log viewers) with silent-drop on overflow.
The cluster worker needs an at-least-once contract from the dispatcher
to itself, so it owns its own bounded asyncio.Queue with a hard cap.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Awaitable

logger = logging.getLogger(__name__)

# Concrete-rebuild callback signature: takes (file_path, reason), runs the
# orchestrator's partial_updater. Returns nothing. Phase 1 plugs this in.
Rebuilder = Callable[[str, str], None]


class ClusterWorker:
    def __init__(
        self,
        *,
        rebuilder: Rebuilder | None = None,
        debounce_s: float = 2.0,
        queue_max: int = 500,
    ):
        self._rebuilder = rebuilder
        self._debounce_s = debounce_s
        self._queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=queue_max)
        # Map file_path → last-submitted timestamp, used to coalesce
        # repeated submissions inside the debounce window without
        # actually starving the queue.
        self._last_seen: dict[str, float] = {}
        # Dedicated single-worker pool keeps SQLite writes serialized AND
        # keeps cluster CPU off the asyncio loop.
        self._pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="cortex-clusters"
        )
        self._task: asyncio.Task | None = None
        self._stopped = False

    def set_rebuilder(self, rebuilder: Rebuilder) -> None:
        """Phase 1 wires the orchestrator in after construction (avoids
        circular imports between worker and clusterers)."""
        self._rebuilder = rebuilder

    async def submit(self, file_path: str | Path, reason: str = "symbols_updated") -> None:
        """Enqueue a cluster-rebuild request. Non-blocking: if the queue
        is full we drop and log — clusters are best-effort by design."""
        p = str(file_path)
        now = time.monotonic()
        last = self._last_seen.get(p)
        if last is not None and (now - last) < self._debounce_s:
            # Already queued recently — coalesce.
            return
        self._last_seen[p] = now
        try:
            self._queue.put_nowait((p, reason))
        except asyncio.QueueFull:
            logger.warning("cluster worker queue full — dropping %s", p)

    def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._run(), name="cortex-cluster-worker")
        logger.info("cluster worker started (debounce=%.1fs)", self._debounce_s)

    async def stop(self) -> None:
        self._stopped = True
        # Wake the consumer so it can notice _stopped and exit.
        try:
            self._queue.put_nowait(("", "__stop__"))
        except asyncio.QueueFull:
            pass
        if self._task is not None:
            with contextlib_suppress(asyncio.CancelledError):
                await asyncio.wait_for(self._task, timeout=5.0)
            self._task = None
        self._pool.shutdown(wait=False, cancel_futures=True)
        logger.info("cluster worker stopped")

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while not self._stopped:
            file_path, reason = await self._queue.get()
            if self._stopped or reason == "__stop__":
                self._queue.task_done()
                break
            if self._rebuilder is None:
                # No orchestrator wired yet (Phase 0 boot before Phase 1).
                self._queue.task_done()
                continue
            try:
                await loop.run_in_executor(
                    self._pool, self._rebuilder, file_path, reason
                )
            except Exception as e:
                logger.error(
                    "cluster rebuild for %s failed: %s", file_path, e, exc_info=True
                )
            finally:
                self._queue.task_done()


def contextlib_suppress(*exc_types):
    """Inline replacement for contextlib.suppress so this module has zero
    top-level imports of contextlib (keeps the import surface tight)."""
    import contextlib
    return contextlib.suppress(*exc_types)

"""Watch .cortex/cortex.toml and reload skills/ignore without restarting editors."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

logger = logging.getLogger(__name__)

ReloadCallback = Callable[[], Awaitable[None]]


def config_watch_paths(project_root: Path) -> list[Path]:
    from core.config_paths import cortexignore_path, resolve_config

    project_root = project_root.resolve()
    paths: list[Path] = []
    try:
        config_path, _ = resolve_config(cwd=project_root)
        paths.append(config_path)
    except FileNotFoundError:
        pass
    paths.append(cortexignore_path(project_root))
    legacy = project_root / ".cortexignore"
    if legacy not in paths:
        paths.append(legacy)
    return paths


async def watch_project_config(
    project_root: Path,
    on_reload: ReloadCallback,
    *,
    poll_interval: float = 1.0,
) -> None:
    """Poll config/ignore mtimes and call on_reload when they change."""
    paths = config_watch_paths(project_root)
    mtimes: dict[Path, float] = {}
    lock = asyncio.Lock()
    debounce_task: asyncio.Task | None = None

    async def _fire() -> None:
        await asyncio.sleep(0.35)
        async with lock:
            try:
                await on_reload()
            except Exception as e:
                logger.error("config reload failed: %s", e, exc_info=True)

    def _schedule() -> None:
        nonlocal debounce_task
        if debounce_task and not debounce_task.done():
            debounce_task.cancel()
        debounce_task = asyncio.create_task(_fire())

    while True:
        for path in paths:
            try:
                mtime = path.stat().st_mtime if path.is_file() else 0.0
            except OSError:
                mtime = 0.0
            prev = mtimes.get(path)
            if prev is None:
                mtimes[path] = mtime
            elif mtime != prev:
                mtimes[path] = mtime
                logger.info("config change detected: %s", path.name)
                _schedule()
        await asyncio.sleep(poll_interval)

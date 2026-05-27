"""Filesystem watcher for FastAPI/Flask Python files."""

import ast
import logging
from pathlib import Path

from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)

_FASTAPI_SIGNALS = frozenset({
    "fastapi", "flask", "APIRouter", "FastAPI", "Blueprint",
    "app.route", "router.get", "router.post",
})


class FastApiWatcher:
    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        if event.path.suffix != ".py":
            return
        if event.type == ChangeType.DELETED:
            self._skill.remove_file(event.path)
            return
        try:
            source = event.path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.debug("fastapi watcher read error: %s", e)
            return
        if not self._looks_like_fastapi(source, event.path.name):
            return
        self._skill.index_file(event.path, source)

    def _looks_like_fastapi(self, source: str, name: str) -> bool:
        if any(sig in source for sig in _FASTAPI_SIGNALS):
            return True
        if "BaseModel" in source and ("@" in source and ("route" in source or "get(" in source)):
            return True
        if name in ("main.py", "app.py", "routes.py", "views.py", "api.py"):
            return True
        return False

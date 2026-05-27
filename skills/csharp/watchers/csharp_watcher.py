"""Filesystem watcher for C# source files."""

import logging
from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)


class CSharpWatcher:
    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        if event.path.suffix != ".cs":
            return
        if event.type == ChangeType.DELETED:
            self._skill.remove_file(event.path)
            return
        try:
            source = event.path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.debug("csharp watcher read error: %s", e)
            return
        self._skill.index_file(event.path, source)

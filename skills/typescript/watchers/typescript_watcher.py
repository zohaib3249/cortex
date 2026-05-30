import logging
from pathlib import Path

from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)

TS_EXTS = {".ts", ".tsx"}


class TypeScriptWatcher:
    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        if event.path.suffix not in TS_EXTS:
            return
        path = Path(event.path)
        if event.type == ChangeType.DELETED:
            key = str(path.resolve())
            self._skill._by_file.pop(key, None)
            if self._skill._skill_store:
                self._skill._skill_store.remove_file("typescript", path)
            self._skill._rebuild()
            return
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        self._skill.index_file(path, source)
        logger.debug(f"[typescript] indexed {path.name}")

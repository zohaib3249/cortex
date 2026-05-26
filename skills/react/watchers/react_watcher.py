import logging
from pathlib import Path

from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)

REACT_EXTS = {".jsx", ".tsx"}


class ReactWatcher:
    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        if event.path.suffix not in REACT_EXTS:
            return
        if event.type == ChangeType.DELETED:
            await self._skill.on_file_deleted(event)
            return
        try:
            source = event.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        self._skill.index_file(Path(event.path), source)
        logger.debug(f"[react] indexed {event.path.name}")

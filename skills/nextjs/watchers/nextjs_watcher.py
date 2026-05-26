import logging
from pathlib import Path

from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)

NEXT_EXTS = {".tsx", ".ts", ".jsx", ".js"}


class NextjsWatcher:
    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        if event.path.suffix not in NEXT_EXTS:
            return
        if event.type == ChangeType.DELETED:
            store = getattr(self._skill, "_skill_store", None)
            key = str(event.path.resolve())
            self._skill._routes = [r for r in self._skill._routes if r.get("file") != key]
            self._skill._by_file.pop(key, None)
            if store:
                store.remove_file("nextjs", event.path)
                self._skill._persist()
            return
        path = Path(event.path)
        if "app" not in path.parts and "pages" not in path.parts:
            return
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        self._skill.index_file(path, source)
        logger.debug(f"[nextjs] indexed {path.name}")

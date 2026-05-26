import logging
from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)

REACT_EXTS = {".jsx", ".tsx"}


class ReactWatcher:
    async def on_file_change(self, event: ChangeEvent) -> None:
        if event.path.suffix not in REACT_EXTS:
            return
        if event.type == ChangeType.DELETED:
            logger.debug(f"[react] component deleted: {event.path.name}")

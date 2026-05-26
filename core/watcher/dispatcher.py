import asyncio
import logging
from .change_event import ChangeEvent, ChangeType
from core.http.event_bus import get_bus
from core.metadata.models import MetadataDiff
from .watcher_registry import WatcherRegistry

logger = logging.getLogger(__name__)

_registry = WatcherRegistry()


def get_registry() -> WatcherRegistry:
    return _registry


class Dispatcher:
    """Routes ChangeEvents through the core pipeline and to skill watchers."""

    def __init__(self, parser_engine, metadata_engine, skill_loader):
        self._parser = parser_engine
        self._metadata = metadata_engine
        self._skill_loader = skill_loader

    async def dispatch(self, event: ChangeEvent) -> None:
        logger.debug(f"dispatching {event}")
        get_bus().publish("FILE_CHANGED", {
            "file": str(event.path),
            "change_type": event.type.value,
        })

        if event.type == ChangeType.DELETED:
            await self._handle_deleted(event)
            return

        diff, _ = await asyncio.gather(
            self._core_pipeline(event),
            _registry.dispatch(event),
        )
        if diff is not None:
            get_bus().publish("SYMBOLS_UPDATED", {
                "file": str(event.path),
                "classes": len(diff.added_classes) + len(diff.changed_classes),
                "functions": len(diff.added_methods) + len(diff.changed_methods),
                "removed": len(diff.removed_classes) + len(diff.removed_methods),
            })
            if self._metadata._graph is not None:
                stats = self._metadata._graph.stats()
                get_bus().publish("GRAPH_UPDATED", stats)

    async def _core_pipeline(self, event: ChangeEvent) -> MetadataDiff | None:
        try:
            parse_result = await asyncio.get_event_loop().run_in_executor(
                None, self._parser.parse, event.path
            )
            if parse_result is None:
                return
            return await asyncio.get_event_loop().run_in_executor(
                None, self._metadata.process, parse_result
            )
        except Exception as e:
            logger.error(f"core pipeline error for {event.path}: {e}", exc_info=True)

    async def _handle_deleted(self, event: ChangeEvent) -> None:
        try:
            await asyncio.get_event_loop().run_in_executor(
                None, self._metadata.remove_file, event.path
            )
            await _registry.dispatch(event)
            get_bus().publish("FILE_DELETED", {"file": str(event.path)})
            if self._metadata._graph is not None:
                get_bus().publish("GRAPH_UPDATED", self._metadata._graph.stats())
        except Exception as e:
            logger.error(f"delete handling error for {event.path}: {e}", exc_info=True)

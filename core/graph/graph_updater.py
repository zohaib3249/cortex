import logging
from core.metadata.models import MetadataDiff, FileMetadata
from .symbol_graph import SymbolGraph
from .dependency_graph import DependencyGraph
from .execution_graph import ExecutionGraph

logger = logging.getLogger(__name__)


class GraphUpdater:
    """Applies a MetadataDiff to all graphs incrementally."""

    def __init__(self, symbol: SymbolGraph, dependency: DependencyGraph, execution: ExecutionGraph):
        self._symbol = symbol
        self._dependency = dependency
        self._execution = execution

    def apply(self, new_meta: FileMetadata, diff: MetadataDiff) -> None:
        if not diff.has_changes:
            return

        try:
            self._symbol.update(new_meta)
            self._dependency.update(new_meta)
            self._execution.update(new_meta)
            store = self._symbol._store
            store.maybe_persist_snapshot()
            logger.debug(f"graph updated: {new_meta.path.name}")
        except Exception as e:
            logger.error(f"graph update error for {new_meta.path}: {e}", exc_info=True)

    def remove_file(self, file_path: str) -> None:
        self._symbol.remove_file(file_path)
        self._dependency.remove_file(file_path)
        self._execution.remove_file(file_path)

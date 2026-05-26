import logging
from core.daemon.bootstrap import StorageConfig
from .graph_storage import GraphStorage
from .symbol_graph import SymbolGraph
from .dependency_graph import DependencyGraph
from .execution_graph import ExecutionGraph
from .api_graph import ApiGraph
from .graph_updater import GraphUpdater
from .circular_detector import CircularDetector
from .graph_models import GraphResult

logger = logging.getLogger(__name__)


class GraphEngine:
    """
    Owns all four graphs and exposes a unified interface.
    Initialized once by the daemon; skills call its public API.
    """

    def __init__(self, storage_config: StorageConfig):
        self._storage = GraphStorage(storage_config.graph_db)
        self.symbol = SymbolGraph(self._storage)
        self.dependency = DependencyGraph(self._storage)
        self.execution = ExecutionGraph(self._storage)
        self.api = ApiGraph(self._storage)
        self.updater = GraphUpdater(self.symbol, self.dependency, self.execution)
        self.cycles = CircularDetector(self._storage)

    def initialize(self) -> None:
        self._storage.initialize()
        logger.info("graph engine initialized")

    def reset_for_reindex(self) -> None:
        """Empty graph before a full reindex (much faster than updating a loaded snapshot)."""
        self._storage.reset_for_reindex()
        logger.info("graph engine ready for reindex")

    def get_neighbors(self, node_id: str, depth: int = 2, direction: str = "both") -> GraphResult:
        return self._storage.neighbors(node_id, depth=depth, direction=direction)

    def trace_calls(self, file_path: str, symbol: str, depth: int = 3) -> dict:
        return self.execution.trace_calls(file_path, symbol, depth)

    def trace_endpoint(self, url: str) -> dict:
        return self.api.trace_endpoint(url)

    def find_cycles(self) -> list[list[str]]:
        return self.cycles.find_cycles()

    def stats(self) -> dict:
        return self._storage.stats()

    def export_graph(self, limit: int = 1500) -> dict:
        all_nodes = self._storage.all_nodes()
        total_nodes = len(all_nodes)
        nodes = all_nodes[:limit]
        node_ids = {n.id for n in nodes}
        all_edges = self._storage.all_edges()
        edges = [
            e for e in all_edges
            if e.from_id in node_ids and e.to_id in node_ids
        ][: limit * 2]
        return {
            "nodes": [
                {
                    "id": n.id,
                    "type": n.type.value if hasattr(n.type, "value") else n.type,
                    "label": n.label,
                    "file": n.file,
                    "line": n.line,
                }
                for n in nodes
            ],
            "edges": [
                {
                    "from": e.from_id,
                    "to": e.to_id,
                    "type": e.type.value if hasattr(e.type, "value") else e.type,
                }
                for e in edges
            ],
            "stats": self.stats(),
            "total_nodes": total_nodes,
            "total_edges": len(all_edges),
            "limit": limit,
            "truncated": total_nodes > limit,
        }

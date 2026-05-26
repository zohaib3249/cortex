import json
from .query_models import ContextItem


class GraphRetriever:
    """Graph traversal queries — neighbors, call chains, dependency paths."""

    def __init__(self, graph_engine):
        self._graph = graph_engine

    def get_neighbors(self, node_id: str, depth: int = 2) -> ContextItem:
        result = self._graph.get_neighbors(node_id, depth=depth)
        data = result.to_dict()
        return ContextItem(
            type="graph",
            label=f"graph:neighbors:{node_id}",
            content=data,
            token_estimate=max(1, len(json.dumps(data)) // 4),
        )

    def trace_calls(self, file_path: str, symbol: str, depth: int = 3) -> ContextItem:
        data = self._graph.trace_calls(file_path, symbol, depth)
        return ContextItem(
            type="graph",
            label=f"graph:calls:{symbol}",
            content=data,
            token_estimate=max(1, len(json.dumps(data)) // 4),
        )

    def trace_endpoint(self, url: str) -> ContextItem:
        data = self._graph.trace_endpoint(url)
        return ContextItem(
            type="graph",
            label=f"graph:endpoint:{url}",
            content=data,
            token_estimate=max(1, len(json.dumps(data)) // 4),
        )

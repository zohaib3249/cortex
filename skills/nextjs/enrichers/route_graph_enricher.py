import logging

from core.graph.graph_models import Edge, EdgeType, Node, NodeType
from core.graph.graph_storage import GraphStorage

logger = logging.getLogger(__name__)


class RouteGraphEnricher:
    def __init__(self, storage: GraphStorage):
        self._store = storage

    def enrich_route(self, route) -> None:
        node_id = f"url:{route.path}"
        self._store.upsert_node(
            Node(
                id=node_id,
                type=NodeType.URL,
                label=route.path,
                file=str(route.file),
            )
        )
        file_id = f"file:{route.file}"
        self._store.upsert_edge(
            Edge(from_id=file_id, to_id=node_id, type=EdgeType.EXPOSES)
        )

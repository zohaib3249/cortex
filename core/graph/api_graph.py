from .graph_models import Node, Edge, NodeType, EdgeType
from .graph_storage import GraphStorage


class ApiGraph:
    """
    Nodes: URLs, ViewSets, Serializers, Models, frontend components.
    Edges: URL→ViewSet→Serializer→Model chain.
    Populated primarily by the Django and Next.js skills.
    Core just holds the graph — skills call register_* methods.
    """

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def register_endpoint(self, url: str, viewset: str, file: str) -> None:
        url_id = f"url:{url}"
        vs_id = f"viewset:{viewset}"
        self._store.upsert_node(Node(id=url_id, type=NodeType.URL, label=url, file=file))
        self._store.upsert_node(Node(id=vs_id, type=NodeType.CLASS, label=viewset, file=file))
        self._store.upsert_edge(Edge(from_id=url_id, to_id=vs_id, type=EdgeType.EXPOSES))

    def register_serializer(self, viewset: str, serializer: str, file: str) -> None:
        vs_id = f"viewset:{viewset}"
        ser_id = f"serializer:{serializer}"
        self._store.upsert_node(Node(id=ser_id, type=NodeType.CLASS, label=serializer, file=file))
        self._store.upsert_edge(Edge(from_id=vs_id, to_id=ser_id, type=EdgeType.EXPOSES))

    def register_model(self, serializer: str, model: str, file: str) -> None:
        ser_id = f"serializer:{serializer}"
        model_id = f"model:{model}"
        self._store.upsert_node(Node(id=model_id, type=NodeType.CLASS, label=model, file=file))
        self._store.upsert_edge(Edge(from_id=ser_id, to_id=model_id, type=EdgeType.EXPOSES))

    def register_component(self, component: str, endpoint: str, file: str) -> None:
        comp_id = f"component:{component}"
        url_id = f"url:{endpoint}"
        self._store.upsert_node(Node(id=comp_id, type=NodeType.COMPONENT, label=component, file=file))
        self._store.upsert_edge(Edge(from_id=comp_id, to_id=url_id, type=EdgeType.CALLS))

    def trace_endpoint(self, url: str) -> dict:
        url_id = f"url:{url}"
        result = self._store.neighbors(url_id, depth=4, direction="out")
        return result.to_dict()

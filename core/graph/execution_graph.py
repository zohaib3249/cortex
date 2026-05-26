from .graph_models import Node, Edge, NodeType, EdgeType
from .graph_storage import GraphStorage
from core.metadata.models import FileMetadata


class ExecutionGraph:
    """
    Nodes: functions and methods in call order.
    Edges: CALLS (with optional async annotation).
    Answers: what actually runs when this is triggered?
    """

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def update(self, meta: FileMetadata) -> None:
        self._store.remove_file_nodes(str(meta.path))
        for method in meta.all_methods():
            caller_id = self._method_id(str(meta.path), method.class_name, method.name)
            self._store.upsert_node(Node(
                id=caller_id,
                type=NodeType.METHOD if method.class_name else NodeType.FUNCTION,
                label=method.name,
                file=str(meta.path),
                line=method.line_start,
                meta={"is_async": method.is_async},
            ))

            for call in method.calls:
                callee_id = f"exec:{call.file}:{call.symbol}"
                self._store.upsert_node(Node(
                    id=callee_id,
                    type=NodeType.FUNCTION,
                    label=call.symbol,
                    file=str(call.file),
                    line=call.line,
                ))
                self._store.upsert_edge(Edge(
                    from_id=caller_id,
                    to_id=callee_id,
                    type=EdgeType.CALLS,
                    meta={"async": method.is_async},
                ))

    def remove_file(self, file_path: str) -> None:
        self._store.remove_file_nodes(file_path)

    def trace_calls(self, file_path: str, symbol_name: str, depth: int = 3) -> dict:
        node_id = f"exec:{file_path}:{symbol_name}"
        result = self._store.neighbors(node_id, depth=depth, direction="out")
        return result.to_dict()

    def _method_id(self, file: str, class_name: str | None, name: str) -> str:
        qualifier = f"{class_name}." if class_name else ""
        return f"exec:{file}:{qualifier}{name}"

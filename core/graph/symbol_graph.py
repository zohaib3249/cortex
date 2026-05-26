from .graph_models import Node, Edge, NodeType, EdgeType
from .graph_storage import GraphStorage
from core.metadata.models import FileMetadata


class SymbolGraph:
    """
    Nodes: every class, method, function.
    Edges: CALLS, INHERITS, CONTAINS.
    Answers: what is connected to this symbol?
    """

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def update(self, meta: FileMetadata) -> None:
        self._store.remove_file_nodes(str(meta.path))

        file_node = Node(
            id=f"file:{meta.path}",
            type=NodeType.FILE,
            label=meta.path.name,
            file=str(meta.path),
        )
        self._store.upsert_node(file_node)

        for cls in meta.classes:
            cls_id = f"class:{meta.path}:{cls.name}"
            self._store.upsert_node(Node(
                id=cls_id,
                type=NodeType.CLASS,
                label=cls.name,
                file=str(meta.path),
                line=cls.line_start,
            ))
            self._store.upsert_edge(Edge(from_id=file_node.id, to_id=cls_id, type=EdgeType.CONTAINS))

            for base in cls.bases:
                self._store.upsert_edge(Edge(from_id=cls_id, to_id=f"class::{base}", type=EdgeType.INHERITS))

            for method in cls.methods:
                m_id = f"method:{meta.path}:{cls.name}.{method.name}"
                self._store.upsert_node(Node(
                    id=m_id,
                    type=NodeType.METHOD,
                    label=f"{cls.name}.{method.name}",
                    file=str(meta.path),
                    line=method.line_start,
                ))
                self._store.upsert_edge(Edge(from_id=cls_id, to_id=m_id, type=EdgeType.CONTAINS))

                for call in method.calls:
                    target_id = f"method::{call.symbol}"
                    self._store.upsert_edge(Edge(from_id=m_id, to_id=target_id, type=EdgeType.CALLS))

        for func in meta.functions:
            fn_id = f"function:{meta.path}:{func.name}"
            self._store.upsert_node(Node(
                id=fn_id,
                type=NodeType.FUNCTION,
                label=func.name,
                file=str(meta.path),
                line=func.line_start,
            ))
            self._store.upsert_edge(Edge(from_id=file_node.id, to_id=fn_id, type=EdgeType.CONTAINS))

            for call in func.calls:
                target_id = f"function::{call.symbol}"
                self._store.upsert_edge(Edge(from_id=fn_id, to_id=target_id, type=EdgeType.CALLS))

    def remove_file(self, file_path: str) -> None:
        self._store.remove_file_nodes(file_path)

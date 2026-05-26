from .graph_models import Node, Edge, NodeType, EdgeType
from .graph_storage import GraphStorage
from core.metadata.models import FileMetadata


class DependencyGraph:
    """
    Nodes: files and packages.
    Edges: IMPORTS / DEPENDS_ON.
    Answers: what breaks if I change this module?
    """

    def __init__(self, storage: GraphStorage):
        self._store = storage

    def update(self, meta: FileMetadata) -> None:
        file_id = f"file:{meta.path}"
        self._store.upsert_node(Node(
            id=file_id,
            type=NodeType.FILE,
            label=meta.path.name,
            file=str(meta.path),
        ))

        # Remove old import edges from this file
        self._store._edges = [
            e for e in self._store._edges
            if not (e.from_id == file_id and e.type == EdgeType.IMPORTS)
        ]

        for imp in meta.imports:
            if not imp.source_module:
                continue
            module_id = f"module:{imp.source_module}"
            self._store.upsert_node(Node(
                id=module_id,
                type=NodeType.MODULE,
                label=imp.source_module,
            ))
            self._store.upsert_edge(Edge(
                from_id=file_id,
                to_id=module_id,
                type=EdgeType.IMPORTS,
            ))

    def get_dependents(self, file_path: str) -> list[str]:
        file_id = f"file:{file_path}"
        return [
            e.from_id for e in self._store._edges
            if e.to_id == file_id and e.type == EdgeType.DEPENDS_ON
        ]

    def remove_file(self, file_path: str) -> None:
        self._store.remove_file_nodes(file_path)

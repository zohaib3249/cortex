import logging
from pathlib import Path
from .graph_models import Node, Edge, NodeType, EdgeType, GraphResult

logger = logging.getLogger(__name__)


class GraphStorage:
    """
    In-memory graph store backed by Kuzu when available.
    Falls back to pure-Python dicts when Kuzu is not installed.
    """

    def __init__(self, graph_dir: str):
        self._dir = Path(graph_dir)
        self._nodes: dict[str, Node] = {}
        self._edges: list[Edge] = []
        self._kuzu_db = None
        self._use_kuzu = False

    def initialize(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            import kuzu
            self._kuzu_db = kuzu.Database(str(self._dir / "graph.db"))
            self._use_kuzu = True
            self._init_kuzu_schema()
            logger.info("graph storage: Kuzu initialized")
        except Exception:
            logger.info("graph storage: Kuzu not available, using in-memory store")

    def _init_kuzu_schema(self) -> None:
        try:
            import kuzu
            conn = kuzu.Connection(self._kuzu_db)
            conn.execute("CREATE NODE TABLE IF NOT EXISTS Node(id STRING, type STRING, label STRING, file STRING, line INT64, PRIMARY KEY(id))")
            conn.execute("CREATE REL TABLE IF NOT EXISTS Edge(FROM Node TO Node, type STRING)")
        except Exception as e:
            logger.warning(f"Kuzu schema init error: {e}")
            self._use_kuzu = False

    def upsert_node(self, node: Node) -> None:
        self._nodes[node.id] = node
        if self._use_kuzu:
            self._kuzu_upsert_node(node)

    def upsert_edge(self, edge: Edge) -> None:
        key = (edge.from_id, edge.to_id, edge.type)
        self._edges = [e for e in self._edges if (e.from_id, e.to_id, e.type) != key]
        self._edges.append(edge)
        if self._use_kuzu:
            self._kuzu_upsert_edge(edge)

    def remove_node(self, node_id: str) -> None:
        self._nodes.pop(node_id, None)
        self._edges = [e for e in self._edges if e.from_id != node_id and e.to_id != node_id]

    def remove_file_nodes(self, file_path: str) -> None:
        to_remove = [n.id for n in self._nodes.values() if n.file == file_path]
        for nid in to_remove:
            self.remove_node(nid)

    def neighbors(self, node_id: str, depth: int = 1, direction: str = "both") -> GraphResult:
        if self._use_kuzu:
            return self._kuzu_neighbors(node_id, depth, direction)
        return self._mem_neighbors(node_id, depth, direction)

    def _mem_neighbors(self, node_id: str, depth: int, direction: str) -> GraphResult:
        visited: set[str] = set()
        frontier = {node_id}
        result_edges: list[Edge] = []

        for _ in range(depth):
            next_frontier: set[str] = set()
            for nid in frontier:
                for edge in self._edges:
                    if direction in ("out", "both") and edge.from_id == nid:
                        result_edges.append(edge)
                        if edge.to_id not in visited:
                            next_frontier.add(edge.to_id)
                    if direction in ("in", "both") and edge.to_id == nid:
                        result_edges.append(edge)
                        if edge.from_id not in visited:
                            next_frontier.add(edge.from_id)
                visited.add(nid)
            frontier = next_frontier - visited

        all_ids = {e.from_id for e in result_edges} | {e.to_id for e in result_edges}
        nodes = [self._nodes[nid] for nid in all_ids if nid in self._nodes]
        return GraphResult(nodes=nodes, edges=result_edges, root_id=node_id)

    def _kuzu_upsert_node(self, node: Node) -> None:
        try:
            import kuzu
            conn = kuzu.Connection(self._kuzu_db)
            conn.execute(
                "MERGE (n:Node {id: $id}) SET n.type=$type, n.label=$label, n.file=$file, n.line=$line",
                {"id": node.id, "type": node.type, "label": node.label, "file": node.file, "line": node.line}
            )
        except Exception as e:
            logger.debug(f"kuzu upsert node: {e}")

    def _kuzu_upsert_edge(self, edge: Edge) -> None:
        try:
            import kuzu
            conn = kuzu.Connection(self._kuzu_db)
            conn.execute(
                "MATCH (a:Node {id:$from_id}), (b:Node {id:$to_id})"
                " MERGE (a)-[r:Edge]->(b) SET r.type=$type",
                {"from_id": edge.from_id, "to_id": edge.to_id, "type": edge.type}
            )
        except Exception as e:
            logger.debug(f"kuzu upsert edge: {e}")

    def _kuzu_neighbors(self, node_id: str, depth: int, direction: str) -> GraphResult:
        return self._mem_neighbors(node_id, depth, direction)

    def all_nodes(self) -> list[Node]:
        return list(self._nodes.values())

    def all_edges(self) -> list[Edge]:
        return list(self._edges)

    def stats(self) -> dict:
        return {"nodes": len(self._nodes), "edges": len(self._edges)}

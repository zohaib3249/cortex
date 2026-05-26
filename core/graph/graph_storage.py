import json
import logging
import time
from pathlib import Path

from .graph_models import Node, Edge, NodeType, EdgeType, GraphResult

logger = logging.getLogger(__name__)

_SNAPSHOT_FILE = "memory_snapshot.json"
_SNAPSHOT_DEBOUNCE_S = 15.0


class GraphStorage:
    """
    In-memory graph store backed by Kuzu when available.
    Falls back to pure-Python dicts when Kuzu is not installed.

    Kuzu persists nodes/edges on disk; in-memory caches are populated on
    initialize() via hydrate so new processes (e.g. cortex serve) see data.
    """

    def __init__(self, graph_dir: str):
        self._dir = Path(graph_dir)
        self._nodes: dict[str, Node] = {}
        self._edges: list[Edge] = []
        self._kuzu_db = None
        self._use_kuzu = False
        self._read_only = False
        self._snapshot_dirty = False
        self._last_snapshot_at = 0.0

    def initialize(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        db_path = self._dir / "graph.db"
        if not self._open_kuzu(db_path, read_only=False):
            if db_path.exists() and self._open_kuzu(db_path, read_only=True):
                logger.info("graph storage: Kuzu read-only (another cortex process holds the writer)")
            else:
                self._load_snapshot()
                if self._nodes:
                    logger.info(
                        "graph storage: loaded %d nodes from snapshot (Kuzu unavailable)",
                        len(self._nodes),
                    )
                else:
                    logger.info("graph storage: Kuzu not available, using in-memory store")
                return

        self._init_kuzu_schema()
        self._hydrate_from_kuzu()
        if not self._nodes:
            self._load_snapshot()
        logger.info(
            "graph storage: Kuzu initialized (%s) — %d nodes, %d edges in memory",
            "read-only" if self._read_only else "read-write",
            len(self._nodes),
            len(self._edges),
        )

    def _open_kuzu(self, db_path: Path, *, read_only: bool) -> bool:
        if not db_path.exists() and read_only:
            return False
        try:
            import kuzu

            self._kuzu_db = kuzu.Database(str(db_path), read_only=read_only)
            self._use_kuzu = True
            self._read_only = read_only
            return True
        except Exception as e:
            err = str(e).lower()
            if "lock" in err and not read_only:
                return False
            if read_only:
                logger.debug("Kuzu read-only open failed: %s", e)
            else:
                logger.debug("Kuzu open failed: %s", e)
            self._kuzu_db = None
            self._use_kuzu = False
            self._read_only = False
            return False

    def _init_kuzu_schema(self) -> None:
        if self._read_only:
            return
        try:
            import kuzu

            conn = kuzu.Connection(self._kuzu_db)
            conn.execute(
                "CREATE NODE TABLE IF NOT EXISTS Node("
                "id STRING, type STRING, label STRING, file STRING, line INT64, PRIMARY KEY(id))"
            )
            conn.execute("CREATE REL TABLE IF NOT EXISTS Edge(FROM Node TO Node, type STRING)")
        except Exception as e:
            logger.warning(f"Kuzu schema init error: {e}")
            self._use_kuzu = False

    def _kuzu_conn(self):
        import kuzu

        return kuzu.Connection(self._kuzu_db)

    def _hydrate_from_kuzu(self) -> None:
        if not self._use_kuzu or self._kuzu_db is None:
            return
        try:
            conn = self._kuzu_conn()
            result = conn.execute(
                "MATCH (n:Node) RETURN n.id, n.type, n.label, n.file, n.line"
            )
            while result.has_next():
                row = result.get_next()
                node_id, ntype, label, file_path, line = row[0], row[1], row[2], row[3], row[4]
                try:
                    node_type = NodeType(ntype)
                except ValueError:
                    node_type = NodeType.FILE
                self._nodes[node_id] = Node(
                    id=node_id,
                    type=node_type,
                    label=label or node_id,
                    file=file_path or "",
                    line=int(line or 0),
                )

            edge_result = conn.execute(
                "MATCH (a:Node)-[e:Edge]->(b:Node) RETURN a.id, b.id, e.type"
            )
            seen: set[tuple[str, str, str]] = set()
            edges: list[Edge] = []
            while edge_result.has_next():
                row = edge_result.get_next()
                from_id, to_id, etype = row[0], row[1], row[2]
                key = (from_id, to_id, etype)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    edge_type = EdgeType(etype)
                except ValueError:
                    edge_type = EdgeType.DEPENDS_ON
                edges.append(Edge(from_id=from_id, to_id=to_id, type=edge_type))
            self._edges = edges
        except Exception as e:
            logger.warning("graph hydrate from Kuzu failed: %s", e)

    def _snapshot_path(self) -> Path:
        return self._dir / _SNAPSHOT_FILE

    def _load_snapshot(self) -> None:
        path = self._snapshot_path()
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._nodes.clear()
            self._edges.clear()
            for raw in data.get("nodes", []):
                try:
                    ntype = NodeType(raw["type"])
                except ValueError:
                    ntype = NodeType.FILE
                node = Node(
                    id=raw["id"],
                    type=ntype,
                    label=raw.get("label", raw["id"]),
                    file=raw.get("file", ""),
                    line=int(raw.get("line", 0)),
                )
                self._nodes[node.id] = node
            for raw in data.get("edges", []):
                try:
                    etype = EdgeType(raw["type"])
                except ValueError:
                    etype = EdgeType.DEPENDS_ON
                self._edges.append(
                    Edge(from_id=raw["from"], to_id=raw["to"], type=etype)
                )
        except Exception as e:
            logger.warning("graph snapshot load failed: %s", e)

    def maybe_persist_snapshot(self, *, force: bool = False) -> None:
        if self._read_only or not self._nodes:
            return
        now = time.monotonic()
        if not force and not self._snapshot_dirty:
            return
        if not force and now - self._last_snapshot_at < _SNAPSHOT_DEBOUNCE_S:
            return
        try:
            payload = {
                "nodes": [
                    {
                        "id": n.id,
                        "type": n.type.value if hasattr(n.type, "value") else n.type,
                        "label": n.label,
                        "file": n.file,
                        "line": n.line,
                    }
                    for n in self._nodes.values()
                ],
                "edges": [
                    {
                        "from": e.from_id,
                        "to": e.to_id,
                        "type": e.type.value if hasattr(e.type, "value") else e.type,
                    }
                    for e in self._edges
                ],
            }
            self._snapshot_path().write_text(
                json.dumps(payload, separators=(",", ":")),
                encoding="utf-8",
            )
            self._last_snapshot_at = now
            self._snapshot_dirty = False
        except Exception as e:
            logger.debug("graph snapshot write failed: %s", e)

    def upsert_node(self, node: Node) -> None:
        self._nodes[node.id] = node
        self._snapshot_dirty = True
        if self._use_kuzu and not self._read_only:
            self._kuzu_upsert_node(node)

    def upsert_edge(self, edge: Edge) -> None:
        key = (edge.from_id, edge.to_id, edge.type)
        self._edges = [e for e in self._edges if (e.from_id, e.to_id, e.type) != key]
        self._edges.append(edge)
        self._snapshot_dirty = True
        if self._use_kuzu and not self._read_only:
            self._kuzu_upsert_edge(edge)

    def remove_node(self, node_id: str) -> None:
        self._nodes.pop(node_id, None)
        self._edges = [e for e in self._edges if e.from_id != node_id and e.to_id != node_id]
        self._snapshot_dirty = True

    def remove_file_nodes(self, file_path: str) -> None:
        to_remove = [n.id for n in self._nodes.values() if n.file == file_path]
        for nid in to_remove:
            self.remove_node(nid)

    def neighbors(self, node_id: str, depth: int = 1, direction: str = "both") -> GraphResult:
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
            conn = self._kuzu_conn()
            conn.execute(
                "MERGE (n:Node {id: $id}) SET n.type=$type, n.label=$label, n.file=$file, n.line=$line",
                {
                    "id": node.id,
                    "type": node.type.value if hasattr(node.type, "value") else node.type,
                    "label": node.label,
                    "file": node.file,
                    "line": node.line,
                },
            )
        except Exception as e:
            logger.debug(f"kuzu upsert node: {e}")

    def _kuzu_upsert_edge(self, edge: Edge) -> None:
        try:
            conn = self._kuzu_conn()
            conn.execute(
                "MATCH (a:Node {id:$from_id}), (b:Node {id:$to_id})"
                " MERGE (a)-[r:Edge]->(b) SET r.type=$type",
                {
                    "from_id": edge.from_id,
                    "to_id": edge.to_id,
                    "type": edge.type.value if hasattr(edge.type, "value") else edge.type,
                },
            )
        except Exception as e:
            logger.debug(f"kuzu upsert edge: {e}")

    def all_nodes(self) -> list[Node]:
        return list(self._nodes.values())

    def all_edges(self) -> list[Edge]:
        return list(self._edges)

    def stats(self) -> dict:
        return {"nodes": len(self._nodes), "edges": len(self._edges)}

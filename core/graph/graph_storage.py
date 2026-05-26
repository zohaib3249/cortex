import json
import logging
import os
import time
from pathlib import Path

from .graph_models import Node, Edge, NodeType, EdgeType, GraphResult

logger = logging.getLogger(__name__)

_SNAPSHOT_FILE = "memory_snapshot.json"
_SNAPSHOT_DEBOUNCE_S = 15.0


def _node_from_id(node_id: str) -> Node:
    """Build a Node from its canonical id (avoids reading corrupt Kuzu string columns)."""
    prefixes = (
        ("file:", NodeType.FILE),
        ("class:", NodeType.CLASS),
        ("method:", NodeType.METHOD),
        ("function:", NodeType.FUNCTION),
        ("module:", NodeType.MODULE),
        ("url:", NodeType.URL),
        ("component:", NodeType.COMPONENT),
    )
    for prefix, ntype in prefixes:
        if node_id.startswith(prefix):
            rest = node_id[len(prefix):]
            if ntype == NodeType.FILE:
                return Node(
                    id=node_id, type=ntype, label=Path(rest).name, file=rest, line=0
                )
            path, _, label = rest.rpartition(":")
            return Node(
                id=node_id,
                type=ntype,
                label=label or node_id,
                file=path,
                line=0,
            )
    return Node(id=node_id, type=NodeType.FILE, label=node_id, file="", line=0)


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

    def reset_for_reindex(self) -> None:
        """Start with an empty in-memory graph (avoids O(n) work per file on a huge snapshot)."""
        self._dir.mkdir(parents=True, exist_ok=True)
        self._nodes.clear()
        self._edges.clear()
        self._snapshot_dirty = False
        db_path = self._dir / "graph.db"
        if not self._open_kuzu(db_path, read_only=False):
            self._open_kuzu(db_path, read_only=True)
        if self._use_kuzu and not self._read_only:
            self._init_kuzu_schema()
        logger.info(
            "graph storage: cleared for reindex (%s)",
            "kuzu" if self._use_kuzu else "in-memory",
        )

    def initialize(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        snap_path = self._snapshot_path()
        if snap_path.exists():
            self._load_snapshot()

        if os.environ.get("CORTEX_DISABLE_KUZU", "").lower() in ("1", "true", "yes"):
            logger.info(
                "graph storage: snapshot/in-memory (%d nodes, %d edges, Kuzu disabled)",
                len(self._nodes),
                len(self._edges),
            )
            return

        db_path = self._dir / "graph.db"
        if not self._open_kuzu(db_path, read_only=False):
            if db_path.exists() and self._open_kuzu(db_path, read_only=True):
                logger.info("graph storage: Kuzu read-only (another process holds the writer)")
            else:
                if not self._nodes:
                    logger.info("graph storage: Kuzu unavailable, in-memory store")
                else:
                    logger.info(
                        "graph storage: %d nodes, %d edges from snapshot (Kuzu unavailable)",
                        len(self._nodes),
                        len(self._edges),
                    )
                return

        self._init_kuzu_schema()
        if not self._nodes:
            self._hydrate_nodes_from_kuzu_ids_only()
        # Never load edges from Kuzu — rel scans segfault when rel properties are corrupt.
        # Edges come from memory_snapshot.json (loaded above) or are rebuilt on reindex.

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

    def _hydrate_nodes_from_kuzu_ids_only(self) -> None:
        """Load node ids from Kuzu only (string properties on nodes/edges may be corrupt)."""
        if not self._use_kuzu or self._kuzu_db is None:
            return
        try:
            conn = self._kuzu_conn()
            result = conn.execute("MATCH (n:Node) RETURN n.id")
            count = 0
            while result.has_next():
                node_id = result.get_next()[0]
                if node_id:
                    self._nodes[node_id] = _node_from_id(node_id)
                    count += 1
            logger.info("graph storage: hydrated %d node ids from Kuzu", count)
        except Exception as e:
            logger.warning("graph hydrate nodes from Kuzu failed: %s", e)
            self._use_kuzu = False
            self._kuzu_db = None

    def _snapshot_path(self) -> Path:
        return self._dir / _SNAPSHOT_FILE

    def _apply_snapshot_edge_types(self) -> None:
        """Merge edge types from memory_snapshot.json (safe; avoids Kuzu rel property reads)."""
        path = self._snapshot_path()
        if not path.exists() or not self._edges:
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            type_map: dict[tuple[str, str], EdgeType] = {}
            for raw in data.get("edges", []):
                try:
                    etype = EdgeType(raw["type"])
                except ValueError:
                    etype = EdgeType.CONTAINS
                type_map[(raw["from"], raw["to"])] = etype
            if not type_map:
                return
            for edge in self._edges:
                key = (edge.from_id, edge.to_id)
                if key in type_map:
                    edge.type = type_map[key]
        except Exception as e:
            logger.debug("snapshot edge type overlay failed: %s", e)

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
                " MERGE (a)-[r:Edge]->(b)",
                {"from_id": edge.from_id, "to_id": edge.to_id},
            )
        except Exception as e:
            logger.debug(f"kuzu upsert edge: {e}")

    def all_nodes(self) -> list[Node]:
        return list(self._nodes.values())

    def all_edges(self) -> list[Edge]:
        return list(self._edges)

    def stats(self) -> dict:
        return {"nodes": len(self._nodes), "edges": len(self._edges)}

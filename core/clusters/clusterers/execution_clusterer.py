"""Execution clusterer — BFS from entry points over the in-memory graph.

Seed sources (broadest to narrowest so we work on any project type):
  1. URL / COMPONENT nodes (web apps — populated by Django/Next.js skills).
  2. Functions decorated with click.command / app.task / shared_task /
     pytest.fixture / signal handlers — discovered via SymbolRepository
     (works for CLIs, celery workers, scripts).
  3. Orphan exec: nodes — functions/methods with no incoming `calls`
     edges. These are roots of the call graph and almost always real
     entry points or top-level public APIs.

This means a Django repo, a CLI library, and a celery-only service all
get useful execution clusters without any extra config.

Hard caps to avoid pathological expansion:
  - members: 50
  - depth: 4
  - time budget per cluster: 200 ms (logged + truncated when exceeded)
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Iterable

from core.clusters.cluster_models import ClusterMember, ClusterType
from core.clusters.clusterers.base import Clusterer, Seed
from core.graph.graph_engine import GraphEngine

logger = logging.getLogger(__name__)

_MEMBER_CAP = 50
_DEPTH_CAP = 4
_TIME_BUDGET_S = 0.200

# Cap how many "orphan root" seeds we add. Even on a big repo we don't want
# thousands of trivial clusters; 200 covers the public surface of most
# codebases and is bounded enough that the full sweep stays fast.
_ORPHAN_SEED_CAP = 200

# Edge types we follow when expanding an execution flow. Anything else
# (e.g. INHERITS) is irrelevant for "what runs when this URL is hit".
_FOLLOW_EDGE_TYPES = {"calls", "exposes", "renders", "contains"}

# Node types that are NOT useful members of an execution cluster.
# (We keep CLASS / METHOD / FUNCTION / FILE / URL / COMPONENT.)
_SKIP_NODE_TYPES = {"module"}

# Decorators that mark something as an "entry point" regardless of framework.
# Lowercase substring match against the decorator strings stored by the
# Python parser (e.g. ["command", "option"], ["shared_task"], ["receiver"]).
_ENTRY_DECORATORS = {
    "command",       # click + typer + django management
    "shared_task",   # celery
    "task",          # celery .task
    "receiver",      # django signals
    "app.route",     # flask
    "router.get",    # fastapi shorthand if captured
    "router.post",
    "router.put",
    "router.delete",
    "hookimpl",      # pytest / pluggy
}


class ExecutionClusterer(Clusterer):
    cluster_type = ClusterType.EXECUTION.value

    def __init__(self, graph: GraphEngine, storage=None):
        self._graph = graph
        self._storage = storage  # optional — used for decorator-based seeds

    # ── seeds ──────────────────────────────────────────────────────────

    def seeds(self) -> Iterable[Seed]:
        """Yield seeds from three sources, deduped by entry_node_id.

        Order matters: URL/COMPONENT first (richest metadata), then
        decorator-driven (named entry points), then orphan roots
        (catch-all). Earlier seeds win when the same node would appear
        twice.
        """
        gs = self._graph._storage  # in-memory dict; read-only
        emitted: set[str] = set()

        # 1. URL / COMPONENT — the original strategy, still the highest signal.
        for node in gs.all_nodes():
            node_type = node.type.value if hasattr(node.type, "value") else node.type
            if node_type not in ("url", "component"):
                continue
            if node.id in emitted:
                continue
            emitted.add(node.id)
            framework = _guess_framework(node.file or "", node_type)
            yield Seed(name=_seed_name(node, node_type), entry_node_id=node.id, framework=framework)

        # 2. Decorator-driven entry points (CLI / tasks / signals / routes).
        if self._storage is not None and hasattr(self._storage, "_db"):
            yield from self._seeds_from_decorators(gs, emitted)

        # 3. Orphan roots — exec nodes with no incoming `calls` edge.
        yield from self._seeds_from_orphan_roots(gs, emitted)

    def _seeds_from_decorators(self, gs, emitted: set[str]):
        """Query the methods table for any row whose decorators include one
        of our entry-point markers, then map each row back to its exec node."""
        db = self._storage._db
        try:
            rows = db.execute(
                "SELECT m.name, m.class_name, m.decorators, f.path"
                " FROM methods m JOIN files f ON f.id = m.file_id"
                " WHERE m.decorators != '[]'"
            ).fetchall()
        except Exception as e:
            logger.debug("decorator seed query failed: %s", e)
            return

        for row in rows:
            decs = (row["decorators"] or "").lower()
            if not any(marker in decs for marker in _ENTRY_DECORATORS):
                continue
            name = row["name"]
            class_name = row["class_name"]
            path = row["path"]
            # Match the exec: node id pattern used by execution_graph.py
            symbol = f"{class_name}.{name}" if class_name else name
            node_id = f"exec:{path}:{symbol}"
            if node_id in emitted:
                continue
            # Confirm node actually exists in the graph (parser order skew).
            if gs._nodes.get(node_id) is None:
                continue
            emitted.add(node_id)
            framework = _framework_from_decorators(decs)
            yield Seed(
                name=f"{symbol} ({_decorator_label(decs)})",
                entry_node_id=node_id,
                framework=framework,
            )

    def _seeds_from_orphan_roots(self, gs, emitted: set[str]):
        """A function with zero incoming `calls` edges is almost certainly
        a root of execution: a public API, a script entry, a fixture, etc.
        We treat the first N of them as seeds. Bounded by _ORPHAN_SEED_CAP."""
        called_ids: set[str] = set()
        for edge in gs.all_edges():
            etype = edge.type.value if hasattr(edge.type, "value") else edge.type
            if etype == "calls":
                called_ids.add(edge.to_id)

        count = 0
        for node in gs.all_nodes():
            if count >= _ORPHAN_SEED_CAP:
                break
            node_type = node.type.value if hasattr(node.type, "value") else node.type
            if node_type not in ("function", "method"):
                continue
            if node.id in emitted or node.id in called_ids:
                continue
            # Skip dunder methods + obvious noise.
            label = node.label or ""
            if label.startswith("_") and not label.startswith("__"):
                continue  # private helpers — not entry points
            if label in ("__init__", "__repr__", "__str__", "__eq__", "__hash__"):
                continue
            emitted.add(node.id)
            count += 1
            framework = _guess_framework(node.file or "", node_type)
            yield Seed(
                name=label or node.id.split(":")[-1],
                entry_node_id=node.id,
                framework=framework,
            )

    # ── expand ─────────────────────────────────────────────────────────

    def expand(self, seed: Seed) -> list[ClusterMember]:
        """BFS from the seed node; collect symbol-bearing nodes as members."""
        storage = self._graph._storage
        deadline = time.monotonic() + _TIME_BUDGET_S
        seen: set[str] = {seed.entry_node_id}
        members: list[ClusterMember] = []
        truncated = False

        # Mark the entry node as a member if it carries a symbol/file.
        seed_node = storage._nodes.get(seed.entry_node_id)
        if seed_node is not None:
            mem = _node_to_member(seed_node, role="entry")
            if mem is not None:
                members.append(mem)

        # BFS frontier. We re-query neighbors per node so we honor the
        # in-memory graph snapshot at call time (graph_storage.neighbors
        # already iterates a copy).
        frontier: deque[tuple[str, int]] = deque([(seed.entry_node_id, 0)])
        while frontier:
            if time.monotonic() > deadline:
                truncated = True
                break
            if len(members) >= _MEMBER_CAP:
                truncated = True
                break

            current_id, depth = frontier.popleft()
            if depth >= _DEPTH_CAP:
                continue

            # neighbors() returns 1-hop nodes + edges in both directions; we
            # filter to outgoing-only by checking edge endpoint.
            result = storage.neighbors(current_id, depth=1, direction="out")
            for edge in result.edges:
                if edge.from_id != current_id:
                    continue
                edge_type = edge.type.value if hasattr(edge.type, "value") else edge.type
                if edge_type not in _FOLLOW_EDGE_TYPES:
                    continue
                tgt_id = edge.to_id
                if tgt_id in seen:
                    continue
                seen.add(tgt_id)
                tgt_node = storage._nodes.get(tgt_id)
                if tgt_node is None:
                    continue
                tgt_type = tgt_node.type.value if hasattr(tgt_node.type, "value") else tgt_node.type
                if tgt_type in _SKIP_NODE_TYPES:
                    continue
                mem = _node_to_member(tgt_node, role=_role_for(tgt_type, depth + 1))
                if mem is None:
                    continue
                members.append(mem)
                if len(members) >= _MEMBER_CAP:
                    truncated = True
                    break
                frontier.append((tgt_id, depth + 1))

        if truncated:
            logger.info(
                "execution cluster %s truncated (members=%d, depth_cap=%d, budget=%.0fms)",
                seed.name, len(members), _DEPTH_CAP, _TIME_BUDGET_S * 1000,
            )
        return members


# ── helpers ────────────────────────────────────────────────────────────


def _seed_name(node, node_type: str) -> str:
    """Human-readable seed name. URLs use the path label, components use the
    component name."""
    label = (node.label or "").strip() or node.id
    if node_type == "url":
        return label
    if node_type == "component":
        return f"<{label}>"
    return label


def _framework_from_decorators(decs_lower: str) -> str | None:
    """Pick a framework label from the raw decorator string (lowercased)."""
    if "shared_task" in decs_lower or "task" in decs_lower:
        return "celery"
    if "receiver" in decs_lower:
        return "django"
    if "command" in decs_lower:
        return "cli"
    if "app.route" in decs_lower:
        return "flask"
    if "router." in decs_lower:
        return "fastapi"
    if "hookimpl" in decs_lower:
        return "pytest"
    return None


def _decorator_label(decs_lower: str) -> str:
    """Short human-readable label for the dominant entry decorator."""
    for marker, label in (
        ("shared_task", "task"),
        ("task", "task"),
        ("command", "cli"),
        ("receiver", "signal"),
        ("app.route", "route"),
        ("router.", "route"),
        ("hookimpl", "hook"),
    ):
        if marker in decs_lower:
            return label
    return "entry"


def _guess_framework(file_path: str, node_type: str) -> str | None:
    """Cheap framework hint from the file path + node type. None when unknown."""
    p = file_path.lower()
    if "django" in p or "/views/" in p or "/serializers" in p or p.endswith("urls.py"):
        return "django"
    if "fastapi" in p or "/routers/" in p:
        return "fastapi"
    if "/app/" in p and (p.endswith(".tsx") or p.endswith(".ts") or p.endswith(".jsx")):
        return "nextjs"
    if "/tasks" in p or "celery" in p:
        return "celery"
    # URL nodes whose file is a Python module almost always come from
    # the Django api_graph_enricher (FastAPI uses different routing nodes).
    if node_type == "url" and p.endswith(".py"):
        return "django"
    # URL nodes from TS/JS files come from the Next.js route enricher.
    if node_type == "url" and (p.endswith(".ts") or p.endswith(".tsx")
                               or p.endswith(".js") or p.endswith(".jsx")):
        return "nextjs"
    if node_type == "component":
        # COMPONENT nodes come from React/Next skill — call them react when
        # we can't be more specific.
        return "react"
    return None


def _role_for(node_type: str, depth: int) -> str:
    """Map graph node type to a cluster-member role label. Best-effort."""
    if node_type == "class":
        return "class"
    if node_type == "method":
        return "method"
    if node_type == "function":
        return "function"
    if node_type == "file":
        return "file"
    if node_type == "url":
        return "endpoint"
    if node_type == "component":
        return "component"
    return f"depth-{depth}"


def _node_to_member(node, *, role: str | None) -> ClusterMember | None:
    """Build a ClusterMember from a graph Node, or None if the node has no
    usable symbol/file information."""
    file_path = node.file or ""
    # For URL / COMPONENT nodes the label IS the symbol-y identifier;
    # for code nodes prefer the label but fall back to the id tail.
    symbol = node.label or node.id.split(":")[-1]
    if not symbol:
        return None
    if not file_path:
        # We still keep URLs without files (label is the path) but require
        # at least *something* in `file` to satisfy the schema's NOT NULL.
        file_path = node.id
    return ClusterMember(symbol=symbol, role=role, file=file_path)

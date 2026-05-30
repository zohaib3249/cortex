"""Push Flutter classes, widgets, routes, and HTTP endpoints into the
core graph.

Without this, the watcher updates the skill's in-memory dicts but the
core graph stays empty for Flutter projects — which means the dashboard
graph panel renders nothing and cluster seeders (URL / COMPONENT-driven)
have nothing to expand from.

Node shape we produce:

    component:<file>:<ClassName>  — every widget (stateless/stateful/state)
                                     and every plain Dart class
    url:<path>                    — every GoRouter / named / AutoRoute path
    method:<file>:<Class>.<name>  — methods declared in a class

Edges:

    file <CONTAINS>     component  — file declares this class
    component <CONTAINS> method    — class owns this method
    component <INHERITS> component — extends / with / implements
    file <EXPOSES>      url        — route declared in this file
    url <RENDERS>       component  — route builder returns this widget
"""

from __future__ import annotations

import logging
from pathlib import Path

from core.graph.graph_models import Edge, EdgeType, Node, NodeType
from core.graph.graph_storage import GraphStorage

logger = logging.getLogger(__name__)


class FlutterGraphEnricher:
    def __init__(self, storage: GraphStorage):
        self._store = storage

    # ── per-file index ────────────────────────────────────────────────

    def enrich_file(self, file_data: dict, path: Path) -> None:
        """Called from index_file with the DartFileAnalysis-as-dict. Pushes
        classes, methods, routes, and HTTP endpoints into the graph."""
        file_str = str(path)
        file_id = f"file:{file_str}"
        # Make sure a `file` node exists so CONTAINS edges aren't
        # dangling. Re-upserting is cheap on Kuzu.
        try:
            self._store.upsert_node(Node(
                id=file_id, type=NodeType.FILE, label=path.name, file=file_str,
            ))
        except Exception as e:
            logger.debug("flutter: upsert file %s failed: %s", file_str, e)

        for cls in file_data.get("classes", []) or []:
            self._enrich_class(cls, file_str, file_id)

        for route in file_data.get("routes", []) or []:
            self._enrich_route(route, file_str, file_id)

    # ── class node + edges ────────────────────────────────────────────

    def _enrich_class(self, cls: dict, file_str: str, file_id: str) -> None:
        name = cls.get("name")
        if not name:
            return
        comp_id = f"component:{file_str}:{name}"
        try:
            self._store.upsert_node(Node(
                id=comp_id,
                type=NodeType.COMPONENT,
                label=name,
                file=file_str,
                line=int(cls.get("line") or 0),
                meta={
                    "kind": cls.get("kind"),
                    "is_widget": cls.get("kind") in (
                        "stateless", "stateful", "state", "widget",
                    ),
                    "is_freezed": bool(cls.get("is_freezed")),
                    "has_from_json": bool(cls.get("has_from_json")),
                    "framework": "flutter",
                },
            ))
        except Exception as e:
            logger.debug("flutter: upsert component %s failed: %s", name, e)
            return

        # file CONTAINS component
        try:
            self._store.upsert_edge(Edge(
                from_id=file_id, to_id=comp_id, type=EdgeType.CONTAINS,
            ))
        except Exception:
            pass

        # component INHERITS each base / mixin / implements (best-effort —
        # the base may live in another file we haven't seen yet; we emit
        # the edge by name + the resolver fills it in once that file
        # parses).
        for base in (cls.get("bases") or []) + (cls.get("mixins") or []) + (cls.get("implements") or []):
            if not base or not isinstance(base, str):
                continue
            # Strip generics.
            base_clean = base.split("<")[0].strip()
            if not base_clean:
                continue
            # Use a name-only id so the same parent across files
            # collapses. The resolver pass can later swap this to a
            # file-qualified id once the parent is found.
            parent_id = f"component:?:{base_clean}"
            try:
                self._store.upsert_edge(Edge(
                    from_id=comp_id, to_id=parent_id, type=EdgeType.INHERITS,
                ))
            except Exception:
                pass

        # component CONTAINS each method
        for meth in (cls.get("methods") or []):
            mname = meth.get("name") if isinstance(meth, dict) else None
            if not mname:
                continue
            meth_id = f"method:{file_str}:{name}.{mname}"
            try:
                self._store.upsert_node(Node(
                    id=meth_id,
                    type=NodeType.METHOD,
                    label=f"{name}.{mname}",
                    file=file_str,
                    line=int(meth.get("line") or 0),
                ))
                self._store.upsert_edge(Edge(
                    from_id=comp_id, to_id=meth_id, type=EdgeType.CONTAINS,
                ))
            except Exception:
                pass

        # widget RENDERS each child widget. The target id uses the
        # name-only form (`component:?:Name`) because we don't know
        # which file the child lives in yet; a future resolver pass
        # can rewrite these to file-qualified ids.
        for child_name in (cls.get("child_widgets") or []):
            if not child_name or not isinstance(child_name, str):
                continue
            child_id = f"component:?:{child_name}"
            try:
                self._store.upsert_edge(Edge(
                    from_id=comp_id, to_id=child_id, type=EdgeType.RENDERS,
                ))
            except Exception:
                pass

    # ── route node + edges ────────────────────────────────────────────

    def _enrich_route(self, route: dict, file_str: str, file_id: str) -> None:
        path = route.get("path") or route.get("name")
        if not path:
            return
        url_id = f"url:{path}"
        try:
            self._store.upsert_node(Node(
                id=url_id,
                type=NodeType.URL,
                label=path,
                file=file_str,
                line=int(route.get("line") or 0),
                meta={"framework": "flutter"},
            ))
            self._store.upsert_edge(Edge(
                from_id=file_id, to_id=url_id, type=EdgeType.EXPOSES,
            ))
        except Exception as e:
            logger.debug("flutter: upsert route %s failed: %s", path, e)
            return

        widget = route.get("widget")
        if widget:
            # We don't know which file the widget lives in yet; use the
            # name-only id, same scheme as INHERITS edges above. Cluster
            # seeders that walk RENDERS can still follow it.
            comp_id = f"component:?:{widget}"
            try:
                self._store.upsert_edge(Edge(
                    from_id=url_id, to_id=comp_id, type=EdgeType.RENDERS,
                ))
            except Exception:
                pass

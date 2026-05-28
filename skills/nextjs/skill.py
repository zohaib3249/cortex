import logging
import re
from dataclasses import asdict
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class NextjsSkill(Skill):
    name = "nextjs"
    version = "0.2.0"
    languages = ["typescript", "javascript"]
    file_patterns = ["*.tsx", "*.ts", "*.jsx", "*.js"]
    default_ignores = [
        ".next/",
        ".turbo/",
        ".vercel/",
        ".swc/",
        "out/",
        "**/*.tsbuildinfo",
        "**/.next/cache/",
    ]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._enricher = None
        self._skill_store: SkillIndexStore | None = None
        self._routes: list[dict] = []
        self._by_file: dict[str, dict] = {}
        self._server_actions: list[dict] = []
        self._api_routes: list[dict] = []

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        data = self._skill_store.load("nextjs")
        if data:
            self._routes = data.get("routes", [])
            self._by_file = data.get("files", {})
            self._server_actions = data.get("server_actions", [])
            self._api_routes = data.get("api_routes", [])

        from core.watcher.dispatcher import get_registry
        from skills.nextjs.watchers.nextjs_watcher import NextjsWatcher

        self._watcher = NextjsWatcher(self)
        get_registry().register(self._watcher.on_file_change)

        if hasattr(core, "_graph_engine") and core._graph_engine:
            from skills.nextjs.enrichers.route_graph_enricher import RouteGraphEnricher
            self._enricher = RouteGraphEnricher(core._graph_engine._storage)
            # Replay persisted routes into the graph so URL nodes are present
            # after a regular daemon restart (no full reindex needed). Without
            # this, RouteGraphEnricher.enrich_route only fires when the watcher
            # parses the file — once missed, the URL node is gone forever.
            self._replay_persisted_to_graph()

    def _replay_persisted_to_graph(self) -> None:
        """Upsert URL nodes + file→URL EXPOSES edges from `self._routes`."""
        if not self._enricher or not self._routes:
            return
        from core.graph.graph_models import Edge, EdgeType, Node, NodeType
        store = self._enricher._store
        for rd in self._routes:
            path = rd.get("path") if isinstance(rd, dict) else None
            file = rd.get("file") if isinstance(rd, dict) else None
            if not path:
                continue
            url_id = f"url:{path}"
            try:
                store.upsert_node(Node(
                    id=url_id, type=NodeType.URL, label=path, file=str(file or ""),
                ))
                if file:
                    store.upsert_edge(Edge(
                        from_id=f"file:{file}", to_id=url_id, type=EdgeType.EXPOSES,
                    ))
            except Exception as e:
                logger.debug("replay nextjs route %s failed: %s", path, e)
        logger.info("nextjs: replayed %d routes into graph", len(self._routes))

    def get_tools(self) -> list:
        from skills.nextjs.tools.nextjs_tools import make_nextjs_tools
        return make_nextjs_tools(self)

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)

    def index_file(self, path: Path, source: str) -> None:
        from skills._shared.js_analyzer import JavaScriptAnalyzer
        from skills.nextjs.parser.route_parser import RouteParser
        from skills.nextjs.parser.server_action_parser import ServerActionParser
        from skills.nextjs.parser.api_route_parser import ApiRouteParser
        from skills.nextjs.parser.boundary_parser import BoundaryParser

        js = JavaScriptAnalyzer().analyze(path, source)
        file_data = js.to_dict()

        for route in RouteParser().parse(path, source):
            rd = asdict(route)
            self._routes.append(rd)
            if self._enricher:
                self._enricher.enrich_route(route)

        for action in ServerActionParser().parse(path, source):
            self._server_actions.append(asdict(action))

        for api in ApiRouteParser().parse(path, source):
            self._api_routes.append(asdict(api))

        file_data["boundaries"] = [asdict(b) for b in BoundaryParser().parse(path, source)]
        file_data["next_routes"] = [asdict(r) for r in RouteParser().parse(path, source)]

        self._by_file[str(path.resolve())] = file_data
        self._persist()

    def _persist(self) -> None:
        if not self._skill_store:
            return
        self._skill_store.save(
            "nextjs",
            {
                "summary": {
                    "routes": len(self._routes),
                    "files": len(self._by_file),
                    "server_actions": len(self._server_actions),
                    "api_routes": len(self._api_routes),
                },
                "routes": self._routes,
                "server_actions": self._server_actions,
                "api_routes": self._api_routes,
                "files": self._by_file,
            },
        )

    def get_route_tree(self) -> list[dict]:
        return self._routes

    def find_server_actions(self, name: str | None = None) -> list[dict]:
        if name:
            return [a for a in self._server_actions if a.get("name") == name]
        return self._server_actions

    def list_api_routes(self) -> list[dict]:
        return self._api_routes

    def trace_data_fetching(self, route_path: str) -> dict:
        matches = [r for r in self._routes if route_path in r.get("path", "")]
        fetches = []
        actions = []
        for key, fd in self._by_file.items():
            if route_path.replace("/", "") not in key.replace("/", ""):
                continue
            fetches.extend(fd.get("api_calls", []))
            for c in fd.get("components", []):
                fetches.extend(c.get("api_calls", []))
            actions.extend(
                a for a in self._server_actions
                if route_path in str(a.get("file", ""))
            )
        return {
            "route": route_path,
            "matched_routes": matches,
            "server_actions": actions[:20],
            "fetch_and_api_calls": fetches[:40],
            "related_files": [k for k in self._by_file if route_path.strip("/") in k][:10],
        }


SKILL_CLASS = NextjsSkill

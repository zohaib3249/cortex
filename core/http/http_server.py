import asyncio
import json
import logging
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from .terminal_runner import run_terminal
from .db_status import metadata_db_path, probe_sqlite_status
from .event_bus import get_bus, Event
from .port_check import find_bindable_port
from .reindex_service import ReindexService
from .tool_bridge import (
    build_tool_registry,
    fetch_options,
    format_tool_result,
    invoke_tool,
    list_tools_ui,
)

logger = logging.getLogger(__name__)


def _dashboard_dir() -> Path:
    """Dashboard HTML shipped under core/dashboard/ in the wheel; legacy repo-root path for editable installs."""
    packaged = Path(__file__).resolve().parent.parent / "dashboard"
    if (packaged / "index.html").is_file():
        return packaged
    legacy = Path(__file__).resolve().parent.parent.parent / "dashboard"
    if (legacy / "index.html").is_file():
        return legacy
    return packaged


def _edge_description(edge_type: str) -> str:
    return {
        "contains": "Parent symbol owns this child (file → class → method).",
        "imports": "This file imports the target module.",
        "inherits": "Class inherits from a base class.",
        "calls": "This symbol invokes the target callable.",
        "depends_on": "Type or dependency relationship.",
    }.get(edge_type, f"Relationship: {edge_type}")


class _ReindexBody(BaseModel):
    workers: int = 0
    full: bool = False
    with_skills: bool = False


class _ToolCallBody(BaseModel):
    name: str
    arguments: dict = {}


class _CliBody(BaseModel):
    command: str
    cwd: str | None = None


class HttpServer:
    def __init__(
        self,
        port: int,
        storage,
        skill_loader,
        graph_engine=None,
        repo_path: Path | None = None,
        project_name: str = "unnamed",
        watcher_ignore: list[str] | None = None,
        active_skills: list[str] | None = None,
        config_path: Path | None = None,
        cluster_orchestrator=None,
    ):
        self._preferred_port = port
        self._port = port
        self._storage = storage
        self._skill_loader = skill_loader
        self._graph = graph_engine
        self._cluster_orchestrator = cluster_orchestrator
        self._repo_path = Path(repo_path).resolve() if repo_path else Path()
        self._project_name = project_name
        self._watcher_ignore = watcher_ignore or []
        self._active_skills = list(
            active_skills
            or (getattr(skill_loader, "_active", None) if skill_loader else None)
            or []
        )
        self._config_path = Path(config_path) if config_path else None
        self._reindex = ReindexService(
            storage,
            graph_engine,
            skill_loader,
            self._repo_path,
            watcher_ignore=self._watcher_ignore,
            active_skills=self._active_skills,
        )
        # Initialize HTTP plumbing now so `run()` / `stop()` work whether or
        # not `set_cluster_orchestrator` is ever called (cortex serve doesn't
        # call it; cortex start does).
        self._server: uvicorn.Server | None = None
        self._app = self._build_app()
        self._start_time = time.time()
        # Optional readiness dict set by `cortex serve` so /api/status can
        # tell the user we're warming up vs. fully ready. None means the
        # caller didn't set it — older daemon path treats us as ready.
        self._readiness: dict | None = None

    def set_cluster_orchestrator(self, orchestrator) -> None:
        """Daemon calls this after _init_clusters() runs, since clusters
        start AFTER http in the boot sequence."""
        self._cluster_orchestrator = orchestrator

    def set_readiness(self, readiness: dict) -> None:
        """`cortex serve` calls this with a mutable dict it keeps updating
        as warmup progresses. /api/status reads from this dict so the user
        can see `stage=skills_loading 3/10` instead of "not running"."""
        self._readiness = readiness

    def _tool_registry(self):
        return build_tool_registry(
            self._storage,
            self._graph,
            self._skill_loader,
            self._repo_path,
            self._project_name,
        )

    def _resolve_path(self, path: str) -> str:
        p = Path(path)
        if p.is_absolute():
            return str(p.resolve())
        return str((self._repo_path / p).resolve())

    def _relative_path(self, path: str) -> str:
        try:
            return str(Path(path).resolve().relative_to(self._repo_path))
        except ValueError:
            return path

    def _skill_overlay_for_file(self, resolved_path: str) -> dict:
        """Framework-specific indexed data for this file path."""
        overlay = {}
        if not self._skill_loader:
            return overlay
        from core.storage.skill_index import SkillIndexStore

        store = SkillIndexStore(self._repo_path)
        for skill_name in self._skill_loader.registry.names():
            data = store.load(skill_name)
            if not data:
                continue
            files = data.get("files", {})
            for fpath, fdata in files.items():
                if resolved_path in fpath or fpath.endswith(resolved_path):
                    overlay[skill_name] = fdata
                    break
        for skill in self._skill_loader.registry.all():
            if hasattr(skill, "get_project_slice") and skill.name not in overlay:
                if skill.name == "django" and resolved_path.endswith(".py"):
                    overlay.setdefault("django_global", skill.get_project_slice())
        return overlay

    def _build_app(self) -> FastAPI:
        app = FastAPI(title="Cortex", docs_url=None, redoc_url=None)
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["*"],
            allow_headers=["*"],
        )

        dash_dir = _dashboard_dir()
        if dash_dir.is_dir():
            app.mount(
                "/dashboard",
                StaticFiles(directory=str(dash_dir)),
                name="dashboard-static",
            )

        @app.get("/")
        async def dashboard():
            index = dash_dir / "index.html"
            if index.exists():
                return HTMLResponse(index.read_text(encoding="utf-8"))
            return HTMLResponse("<h1>Cortex</h1><p>Dashboard not found.</p>")

        @app.get("/api/status")
        async def status():
            stats = self._storage.stats()
            graph_stats = self._graph.stats() if self._graph else {"nodes": 0, "edges": 0}
            db = probe_sqlite_status(metadata_db_path(self._storage))
            # Readiness reflects in-process warmup state for `cortex serve`
            # (the daemon path doesn't set readiness — treat as ready).
            if self._readiness is not None:
                r = self._readiness
                readiness = {
                    "stage": r.get("stage", "ready"),
                    "message": r.get("message", ""),
                    "skills_loaded": r.get("skills_loaded", 0),
                    "skills_total": r.get("skills_total", 0),
                    "ready": r.get("stage") == "ready",
                }
            else:
                readiness = {"stage": "ready", "message": "", "ready": True}
            return {
                "status": "running",
                "uptime_s": round(time.time() - self._start_time, 1),
                "port": self._port,
                "configured_port": self._preferred_port,
                "project_name": self._project_name,
                "repo_path": str(self._repo_path),
                "skills": (
                    self._skill_loader.get_skill_status()
                    if self._skill_loader
                    else []
                ),
                "database": db,
                "reindex": self._reindex.status(),
                "readiness": readiness,
                **stats,
                "graph_nodes": graph_stats.get("nodes", 0),
                "graph_edges": graph_stats.get("edges", 0),
            }

        @app.get("/api/db/status")
        async def db_status():
            return probe_sqlite_status(metadata_db_path(self._storage))

        @app.get("/api/reindex/status")
        async def reindex_status():
            return self._reindex.status()

        @app.post("/api/reindex")
        async def reindex_start(body: _ReindexBody):
            if self._reindex.running:
                raise HTTPException(409, "Reindex already running")
            return await self._reindex.start(
                workers=body.workers,
                full=body.full,
                with_skills=body.with_skills,
            )

        @app.get("/api/tools")
        async def tools_list():
            reg = self._tool_registry()
            return {"tools": list_tools_ui(reg)}

        @app.get("/api/tools/options")
        async def tools_options(kind: str, q: str = "", limit: int = 500):
            if kind not in ("file", "node", "symbol"):
                raise HTTPException(400, "kind must be file, node, or symbol")
            return {
                "kind": kind,
                "options": fetch_options(
                    kind,
                    self._storage,
                    self._graph,
                    self._repo_path,
                    q=q,
                    limit=limit,
                ),
            }

        @app.post("/api/tools/call")
        async def tools_call(body: _ToolCallBody):
            reg = self._tool_registry()
            try:
                result = await invoke_tool(reg, body.name, body.arguments)
                return format_tool_result(result)
            except Exception as e:
                raise HTTPException(400, str(e)) from e

        @app.post("/api/cli")
        async def cli_run(body: _CliBody):
            cmd = (body.command or "").strip()
            if not cmd:
                raise HTTPException(400, "Empty command")
            parts = cmd.split()
            if parts and parts[0] == "reindex" and self._reindex.running:
                raise HTTPException(409, "Reindex already running — use Operations panel")
            try:
                return await asyncio.to_thread(
                    run_terminal,
                    cmd,
                    body.cwd,
                    repo_root=self._repo_path,
                    config_path=self._config_path,
                    storage=self._storage,
                )
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            except Exception as e:
                raise HTTPException(500, str(e)) from e

        @app.get("/api/symbols")
        async def symbols(name: str | None = None, file: str | None = None):
            if name:
                return self._storage.symbols.find_symbol(name, file)
            return {"files": self._storage.symbols.count_files(), "symbols": self._storage.symbols.count_symbols()}

        @app.get("/api/files")
        async def files():
            paths = self._storage.symbols.all_file_paths()
            return {
                "project_name": self._project_name,
                "repo_path": str(self._repo_path),
                "files": [
                    {"path": p, "relative": self._relative_path(p)}
                    for p in sorted(paths)
                ],
            }

        @app.get("/api/skills")
        async def skills():
            return self._skill_loader.get_skill_status()

        # ── clusters ─────────────────────────────────────────────────
        @app.get("/api/clusters")
        async def list_clusters(
            type: str | None = None,
            framework: str | None = None,
            member_contains: str | None = None,
            limit: int = 200,
        ):
            """List clusters (headers only). Empty list when the cluster
            engine is disabled or hasn't built anything yet."""
            repo = getattr(self._storage, "clusters", None)
            if repo is None:
                return {"clusters": []}
            cap = min(max(limit, 1), 500)
            clusters = repo.list(
                type=type,
                framework=framework,
                member_contains=member_contains,
                limit=cap,
            )
            return {
                "clusters": [
                    {
                        "id": c.id,
                        "name": c.name,
                        "type": c.type,
                        "framework": c.framework,
                        "cohesion_score": c.cohesion_score,
                        "entry_point": c.entry_point,
                        "last_updated": c.last_updated,
                        "member_count": c.member_count,
                    }
                    for c in clusters
                ],
            }

        @app.get("/api/clusters/tree")
        async def clusters_tree():
            """Hierarchical tree (project → app → feature). One SQL pull
            via `all_for_tree()`, assembled into nested children arrays
            on the server. The dashboard renders this as a collapsible
            tree without further joins.

            NOTE: registered BEFORE `/api/clusters/{cluster_id}` because
            FastAPI matches routes in definition order; otherwise `tree`
            is parsed as an int id and 422s.
            """
            repo = getattr(self._storage, "clusters", None)
            if repo is None:
                return {"tree": None, "orphans": []}
            clusters = repo.all_for_tree()
            if not clusters:
                return {"tree": None, "orphans": []}

            def to_node(c) -> dict:
                return {
                    "id": c.id,
                    "name": c.name,
                    "type": c.type,
                    "level": c.level,
                    "kind": c.kind,
                    "framework": c.framework,
                    "cohesion_score": c.cohesion_score,
                    "entry_point": c.entry_point,
                    "member_count": c.member_count,
                    "last_updated": c.last_updated,
                    "children": [],
                }

            by_id: dict[int, dict] = {c.id: to_node(c) for c in clusters}
            root: dict | None = None
            orphans: list[dict] = []
            for c in clusters:
                node = by_id[c.id]
                if c.level == "project" or c.parent_id is None:
                    if root is None and c.level == "project":
                        root = node
                    elif c.level != "project":
                        orphans.append(node)
                else:
                    parent = by_id.get(c.parent_id)
                    if parent is None:
                        orphans.append(node)
                    else:
                        parent["children"].append(node)
            return {"tree": root, "orphans": orphans}

        @app.get("/api/clusters/{cluster_id}")
        async def get_cluster_route(cluster_id: int):
            """Header + full member list for one cluster."""
            repo = getattr(self._storage, "clusters", None)
            if repo is None:
                return {"error": "cluster engine disabled"}
            cluster = repo.get(cluster_id, with_members=True)
            if cluster is None:
                return {"error": f"cluster {cluster_id} not found"}
            return {
                "id": cluster.id,
                "name": cluster.name,
                "type": cluster.type,
                "framework": cluster.framework,
                "cohesion_score": cluster.cohesion_score,
                "entry_point": cluster.entry_point,
                "last_updated": cluster.last_updated,
                "member_count": cluster.member_count,
                "members": [
                    {"symbol": m.symbol, "file": m.file, "role": m.role}
                    for m in cluster.members
                ],
            }

        @app.get("/api/clusters/{cluster_id}/graph")
        async def cluster_graph(cluster_id: int):
            """Mini-graph for a cluster: nodes are its members, edges are
            pulled from the in-memory graph restricted to those members.
            Used by the dashboard Clusters tab right pane."""
            repo = getattr(self._storage, "clusters", None)
            if repo is None or self._graph is None:
                return {"nodes": [], "edges": []}
            cluster = repo.get(cluster_id, with_members=True)
            if cluster is None:
                return {"nodes": [], "edges": []}

            # Build a map from (symbol, file) → graph node id so we can
            # match edges. Members carry symbol+file; we use that to find
            # nodes in graph storage by label/file match.
            gs = self._graph._storage
            wanted_keys = {(m.symbol, m.file) for m in cluster.members}
            node_ids: dict[str, dict] = {}
            for node in gs.all_nodes():
                ntype = node.type.value if hasattr(node.type, "value") else node.type
                if (node.label, node.file) in wanted_keys or node.id == cluster.entry_point:
                    node_ids[node.id] = {
                        "id": node.id, "type": ntype, "label": node.label,
                        "file": node.file, "line": node.line,
                    }
            edges = []
            for edge in gs.all_edges():
                if edge.from_id in node_ids and edge.to_id in node_ids:
                    etype = edge.type.value if hasattr(edge.type, "value") else edge.type
                    edges.append({"from": edge.from_id, "to": edge.to_id, "type": etype})
            return {"nodes": list(node_ids.values()), "edges": edges}

        @app.post("/api/clusters/rebuild")
        async def rebuild_clusters():
            """One-shot full rebuild. Surfaced by the dashboard empty
            state button. Returns immediately; events stream over /ws."""
            # The daemon owns the orchestrator. We look it up via a thin
            # accessor on `self` so tests / serve mode can opt out cleanly.
            orch = getattr(self, "_cluster_orchestrator", None)
            if orch is None:
                return {"error": "cluster engine not running"}
            import asyncio
            loop = asyncio.get_running_loop()
            loop.run_in_executor(None, orch.rebuild_all)
            return {"status": "rebuild dispatched"}


        @app.get("/api/logs")
        async def logs(limit: int = 200):
            """Recent server logs (cortex start / cortex serve)."""
            from .event_bus import get_bus

            cap = min(max(limit, 1), 500)
            events = get_bus().recent_logs(limit=cap)
            return {
                "logs": [
                    {"type": e.type, "data": e.data, "ts": e.timestamp}
                    for e in events
                ],
            }

        @app.get("/api/graph")
        async def graph(limit: int = 1500):
            if self._graph is None:
                return {"nodes": [], "edges": [], "stats": {"nodes": 0, "edges": 0}}
            cap = min(max(limit, 50), 10_000)
            return self._graph.export_graph(limit=cap)

        @app.get("/api/graph/node")
        async def graph_node_detail(node_id: str):
            graph_storage = self._graph._storage if self._graph else None
            return self._storage.symbols.describe_graph_node(
                node_id, graph_storage, self._repo_path
            )

        @app.get("/api/graph/edge")
        async def graph_edge_detail(from_id: str, to_id: str, edge_type: str):
            graph_storage = self._graph._storage if self._graph else None
            symbols = self._storage.symbols
            src = symbols.describe_graph_node(from_id, graph_storage, self._repo_path)
            dst = symbols.describe_graph_node(to_id, graph_storage, self._repo_path)
            return {
                "edge_type": edge_type,
                "from": {"id": from_id, "name": src.get("name"), "kind": src.get("kind")},
                "to": {"id": to_id, "name": dst.get("name"), "kind": dst.get("kind")},
                "description": _edge_description(edge_type),
            }

        @app.get("/api/metadata")
        async def metadata(path: str):
            path = self._resolve_path(path)
            data = self._storage.symbols.get_file_metadata(path)
            if data is None:
                return {"error": "not found", "path": path}
            return data

        @app.get("/api/issues")
        async def code_issues(path: str | None = None, limit: int = 500):
            from core.diagnostics import DiagnosticsEngine

            engine = DiagnosticsEngine(self._repo_path, self._storage.symbols)
            if path:
                return engine.get_file_issues(path)
            cap = min(max(limit, 50), 5000)
            return engine.get_project_issues(limit=cap)

        @app.get("/api/project-context")
        async def project_context(
            budget: int = 8000,
            sections: str = "summary,symbols_compact,graph,skills",
        ):
            from core.retrieval.project_context import ProjectContextBuilder
            from core.retrieval.token_optimizer import TokenOptimizer

            builder = ProjectContextBuilder(
                self._storage,
                self._graph,
                self._repo_path,
                self._project_name,
                self._skill_loader,
                token_budget=budget,
            )
            sec_list = [s.strip() for s in sections.split(",") if s.strip()]
            data = builder.build(sections=sec_list, budget=budget)
            return TokenOptimizer().optimize_dict(data, budget)

        @app.get("/api/agent-context")
        async def agent_context(
            path: str | None = None,
            symbol: str | None = None,
            depth: int = 2,
            format: str = "tree",
            budget: int = 8000,
        ):
            from core.retrieval.token_optimizer import TokenOptimizer

            graph_storage = self._graph._storage if self._graph else None
            symbols = self._storage.symbols
            resolved = self._resolve_path(path) if path else None

            if resolved and not symbol and format != "payload":
                view = symbols.build_agent_file_view(
                    resolved, graph_storage, self._repo_path, depth=depth
                )
                view["framework"] = self._skill_overlay_for_file(resolved)
                return TokenOptimizer().optimize_dict(view, budget)

            from core.retrieval.symbol_retriever import SymbolRetriever
            from core.retrieval.graph_retriever import GraphRetriever
            from core.retrieval.context_builder import ContextBuilder

            items = []
            sym_ret = SymbolRetriever(self._storage)
            if resolved:
                file_item = sym_ret.get_file(resolved)
                if file_item:
                    items.append(file_item)
                if self._graph:
                    items.append(GraphRetriever(self._graph).get_neighbors(f"file:{resolved}", depth=depth))
            if symbol:
                items.extend(sym_ret.find(symbol, resolved))
                if resolved and self._graph:
                    items.append(GraphRetriever(self._graph).trace_calls(resolved, symbol, depth=depth))
            payload = ContextBuilder(token_budget=budget).build(
                query=symbol or path or "", items=items, strategy="agent_view"
            )
            out = payload.to_dict()
            if resolved:
                out["framework"] = self._skill_overlay_for_file(resolved)
            return TokenOptimizer().optimize_dict(out, budget)

        @app.get("/api/usages")
        async def usages(name: str):
            return self._storage.symbols.find_usages(name)

        @app.get("/api/dependencies")
        async def dependencies(path: str):
            from core.graph.graph_models import EdgeType
            path = self._resolve_path(path)
            if self._graph is None:
                return {"file": path, "imports": [], "dependents": []}
            file_id = f"file:{path}"
            imports = [
                {"module": e.to_id.replace("module:", ""), "type": e.type.value}
                for e in self._graph._storage.all_edges()
                if e.from_id == file_id and e.type == EdgeType.IMPORTS
            ]
            dependents = [
                d.replace("file:", "") for d in self._graph.dependency.get_dependents(path)
            ]
            return {"file": path, "imports": imports, "dependents": dependents}

        @app.websocket("/ws")
        async def websocket_endpoint(ws: WebSocket):
            await ws.accept()
            bus = get_bus()
            queue = bus.subscribe()
            try:
                while True:
                    try:
                        event: Event = await asyncio.wait_for(queue.get(), timeout=30.0)
                        await ws.send_text(json.dumps({
                            "type": event.type,
                            "data": event.data,
                            "ts": event.timestamp,
                        }, default=str))
                    except asyncio.TimeoutError:
                        await ws.send_text('{"type":"ping"}')
            except WebSocketDisconnect:
                pass
            finally:
                bus.unsubscribe(queue)

        return app

    async def run(self) -> None:
        port, status = find_bindable_port(self._preferred_port)
        self._port = port
        if status == "fallback":
            logger.warning(
                "Configured port %s was busy; dashboard listening on http://127.0.0.1:%s",
                self._preferred_port,
                port,
            )

        config = uvicorn.Config(
            self._app,
            host="127.0.0.1",
            port=self._port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        logger.info("dashboard: http://127.0.0.1:%s", self._port)
        await self._server.serve()

    def stop(self) -> None:
        if self._server:
            self._server.should_exit = True

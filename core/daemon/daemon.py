import asyncio
import logging
from pathlib import Path

from .bootstrap import CortexConfig
from .pid import PidFile
from .shutdown import ShutdownHandler
from .supervisor import Supervisor

logger = logging.getLogger(__name__)


class CortexDaemon:
    def __init__(self, config: CortexConfig):
        self.config = config
        self.pid_file = PidFile(config.daemon.pid_file)
        self.shutdown = ShutdownHandler()
        self.supervisor = Supervisor()

        self._storage_manager = None
        self._graph_engine = None
        self._skill_loader = None
        self._watcher = None
        self._mcp_server = None
        self._http_server = None

    async def start(self) -> None:
        if self.pid_file.is_running():
            raise RuntimeError(
                f"cortexd is already running (PID {self.pid_file.read()}). "
                "Run 'cortex stop' first."
            )

        self.pid_file.write()

        from core.watcher.cortexignore_setup import ensure_cortexignore

        if ensure_cortexignore(
            self.config.project_root,
            toml_patterns=self.config.watcher.ignore,
            active_skills=self.config.skills,
            overwrite=False,
        ):
            logger.info(
                "created .cortex/cortexignore — edit it to exclude paths from indexing"
            )

        logger.info(f"cortexd starting — repo: {self.config.repo_path}")

        loop = asyncio.get_running_loop()
        self.shutdown.install_signal_handlers(loop)

        try:
            await self._init_storage()
            await self._init_graph()
            await self._init_skills()
            await self._init_watcher()
            await self._init_http()
            await self._init_mcp()
            await self._init_clusters()

            http_port = getattr(self, "_http_port", self.config.daemon.port)
            logger.info("─" * 60)
            logger.info(
                "cortexd READY — dashboard: http://localhost:%s  (indexing continues in background)",
                http_port,
            )
            logger.info("─" * 60)
            asyncio.create_task(
                self._config_watch_loop(),
                name="cortex-config-watch",
            )
            await self.shutdown.run()
        finally:
            self.supervisor.stop()
            await self.supervisor.wait()
            self.pid_file.remove()
            logger.info("cortexd stopped")

    async def _init_storage(self) -> None:
        from core.storage.storage_manager import StorageManager
        from core.storage.skill_index import purge_legacy_json
        self._storage_manager = StorageManager(self.config.storage)
        await self._storage_manager.initialize()
        self.shutdown.register("storage", self._storage_manager)
        # Schema v3 stores skill data in SQLite. If the project was indexed
        # under the old JSON-based store, those files are now stale —
        # delete them so we don't keep two sources of truth.
        try:
            purge_legacy_json(self.config.project_root)
        except Exception as e:
            logger.warning("legacy skill_index cleanup failed: %s", e)
        logger.info("storage initialized")

    async def _init_graph(self) -> None:
        from core.graph.graph_engine import GraphEngine
        self._graph_engine = GraphEngine(self.config.storage)
        self._graph_engine.initialize()
        logger.info(f"graph initialized: {self._graph_engine.stats()}")

    async def _init_skills(self) -> None:
        from core.skill_loader.skill_loader import SkillLoader
        from core.skill_loader.loader_core import LoaderCore
        self._loader_core = LoaderCore(self.config, self._storage_manager, self._graph_engine)
        self._skill_loader = SkillLoader(self.config.skills, self._loader_core)
        await self._skill_loader.load_all()
        self.shutdown.register("skill-loader", self._skill_loader)
        logger.info(f"skills loaded: {self.config.skills}")

    async def _init_watcher(self) -> None:
        from core.watcher.watcher import FileWatcher
        from core.watcher.dispatcher import Dispatcher
        from core.metadata.metadata_engine import MetadataEngine
        from core.parser.parser_engine import ParserEngine

        parser_engine = ParserEngine()
        metadata_engine = MetadataEngine(self._storage_manager, self._graph_engine)
        dispatcher = Dispatcher(parser_engine, metadata_engine, self._skill_loader)

        self._watcher = FileWatcher(
            repo_path=self.config.repo_path,
            debounce_ms=self.config.watcher.debounce_ms,
            ignore_patterns=self.config.watcher.ignore,
            dispatcher=dispatcher,
            storage=self._storage_manager,
            active_skills=self.config.skills,
        )
        self.supervisor.add("watcher", self._watcher.run)
        self.shutdown.register("watcher", self._watcher)
        logger.info("watcher ready")

    async def _init_http(self) -> None:
        from core.http.http_server import HttpServer
        from core.http.port_check import find_bindable_port
        from core.daemon.pid_port import update_toml_port
        from pathlib import Path

        port, status = find_bindable_port(self.config.daemon.port)
        self._http_port = port
        if status == "fallback":
            logger.warning(
                "Configured port %s in use; HTTP server will use %s",
                self.config.daemon.port,
                port,
            )
            # Persist the actual bound port to THIS project's cortex.toml.
            # Each project owns its own toml, so the rewrite is scoped —
            # subsequent `cortex status` reads the toml and gets the right
            # answer without probing or PID lookups.
            if self.config.config_path:
                try:
                    if update_toml_port(Path(self.config.config_path), port):
                        logger.info(
                            "wrote actual port %s back to %s",
                            port, self.config.config_path,
                        )
                        # Keep the live config in sync too — anything that
                        # reads self.config.daemon.port after this point
                        # (e.g. dashboard URL log line) sees the real port.
                        self.config.daemon.port = port
                except Exception as e:
                    logger.warning(
                        "could not persist port to %s: %s",
                        self.config.config_path, e,
                    )

        self._http_server = HttpServer(
            port=port,
            storage=self._storage_manager,
            skill_loader=self._skill_loader,
            graph_engine=self._graph_engine,
            repo_path=self.config.repo_path,
            project_name=self.config.project_name,
            watcher_ignore=self.config.watcher.ignore,
            active_skills=self.config.skills,
            config_path=self.config.config_path,
        )
        self.supervisor.add("http", self._http_server.run)
        self.shutdown.register("http", self._http_server)
        await self.supervisor.start_all()
        logger.info("http server starting on port %s", self._http_port)

    async def _reload_runtime_config(self) -> None:
        import tomllib
        from core.config_paths import resolve_config

        config_path, _ = resolve_config(cwd=self.config.project_root)
        with open(config_path, "rb") as f:
            raw = tomllib.load(f)
        active = list(raw.get("skills", {}).get("active", []))
        self.config.skills = active
        await self._skill_loader.reload(active)
        if self._mcp_server:
            await self._mcp_server.reload_skills(active)
        if self._watcher:
            new_patterns = raw.get("watcher", {}).get("ignore", self.config.watcher.ignore)
            # reload_with_diff also re-reads cortexignore from disk, so a single
            # call handles both cortex.toml and cortexignore edits.
            await self._watcher.reload_with_diff(new_patterns)
        logger.info("config hot-reload — skills: %s", ", ".join(active) or "(none)")

    async def _config_watch_loop(self) -> None:
        from core.config_reload import watch_project_config

        await watch_project_config(self.config.project_root, self._reload_runtime_config)

    async def _init_mcp(self) -> None:
        from core.mcp.mcp_server import McpServer
        self._mcp_server = McpServer(
            storage=self._storage_manager,
            skill_loader=self._skill_loader,
            transport=self.config.mcp.transport,
            graph_engine=self._graph_engine,
            repo_path=self.config.repo_path,
            project_name=self.config.project_name,
            config=self.config,
        )
        self.shutdown.register("mcp", self._mcp_server)
        logger.info("mcp server ready")

    async def _init_clusters(self) -> None:
        """Start the cluster worker if `[clusters] enabled = true`.

        Kicks off a one-time full sweep in the background, then subscribes
        the worker to SYMBOLS_UPDATED events for incremental rebuilds.
        """
        if not self.config.clusters.enabled:
            logger.info("clusters disabled (cortex.toml) — worker not started")
            return

        from core.clusters.orchestrator import ClusterOrchestrator
        from core.clusters.worker import ClusterWorker
        from core.http.event_bus import get_bus

        self._cluster_orchestrator = ClusterOrchestrator(
            storage=self._storage_manager,
            graph=self._graph_engine,
            config=self.config,
            skill_loader=self._skill_loader,
        )
        # Let the HTTP server expose POST /api/clusters/rebuild for the dashboard.
        if self._http_server is not None:
            self._http_server.set_cluster_orchestrator(self._cluster_orchestrator)
        self._cluster_worker = ClusterWorker()
        self._cluster_worker.set_rebuilder(
            lambda path, reason: self._cluster_orchestrator.rebuild_for_file(path)
        )
        self._cluster_worker.start()

        # Subscribe to SYMBOLS_UPDATED. We use the bus queue here, not
        # FILE_CHANGED — diff already happened, no point firing for typos.
        bus = get_bus()
        queue = bus.subscribe()

        async def _consume():
            try:
                while True:
                    event = await queue.get()
                    if event.type == "SYMBOLS_UPDATED":
                        file_path = (event.data or {}).get("file")
                        if file_path:
                            await self._cluster_worker.submit(file_path)
                    elif event.type == "REINDEX_DONE":
                        # Full reindex completed → do a full cluster sweep.
                        # Offload to the cluster worker pool so the bus
                        # consumer doesn't block on it.
                        self._cluster_worker._pool.submit(
                            self._cluster_orchestrator.rebuild_all
                        )
            except asyncio.CancelledError:
                pass
            finally:
                bus.unsubscribe(queue)

        self._cluster_consumer_task = asyncio.create_task(
            _consume(), name="cortex-clusters-consume"
        )

        # First-boot full sweep. Runs in the worker pool so the daemon's
        # startup chain doesn't wait on it.
        loop = asyncio.get_running_loop()

        def _do_initial_sweep():
            try:
                self._cluster_orchestrator.rebuild_all()
            except Exception as e:
                logger.error("initial cluster sweep failed: %s", e, exc_info=True)

        # Use the worker's pool so the sweep is serialized with partial updates.
        self._cluster_worker._pool.submit(_do_initial_sweep)
        logger.info("cluster engine started (initial sweep dispatched)")

    def get_mcp_server(self):
        return self._mcp_server

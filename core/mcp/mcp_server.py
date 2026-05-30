import asyncio
import json
import logging
import sys
from .compact import mcp_encode
from .tool_registry import ToolRegistry
from .core_tools import register_core_tools
from .cluster_tools import register_cluster_tools
from .redundancy_tools import register_redundancy_tools

logger = logging.getLogger(__name__)


class McpServer:
    """
    Minimal MCP stdio server.
    Handles JSON-RPC 2.0 messages from Claude Code over stdin/stdout.
    """

    def __init__(
        self,
        storage,
        skill_loader,
        transport: str = "stdio",
        graph_engine=None,
        repo_path=None,
        project_name: str = "project",
        config=None,
    ):
        self._storage = storage
        self._skill_loader = skill_loader
        self._graph_engine = graph_engine
        self._repo_path = repo_path
        self._project_name = project_name
        self._transport = transport
        self._config = config
        self._registry = ToolRegistry()
        self._running = False
        # Set in serve_stdio() so background tasks can push
        # `notifications/tools/list_changed` over the live stdio pipe.
        self._stdout_lock: asyncio.Lock | None = None

        register_core_tools(
            self._registry,
            storage,
            graph_engine,
            skill_loader,
            repo_path,
            project_name,
        )
        register_cluster_tools(self._registry, storage)
        register_redundancy_tools(self._registry, storage, graph_engine, config)

        # Skill tools are attached lazily by callers that want the MCP
        # `initialize` handshake to return BEFORE skills finish loading
        # (so MCP clients don't time out on large repos). If the caller
        # has skills loaded already, register them now.
        if skill_loader is not None:
            try:
                tools = skill_loader.get_all_tools()
            except Exception:
                tools = []
            for tool in tools:
                self._registry.register(tool)

    def attach_skill_tools(self) -> int:
        """Pull the latest tool list from the bound skill_loader and add
        any new entries to the registry. Returns count of tools attached
        this call.

        Used by `cortex serve` after the background skill-load finishes,
        so MCP clients that connected during startup can see the skill
        tools as soon as they're ready (followed by a list_changed push).
        """
        if self._skill_loader is None:
            return 0
        added = 0
        existing = {t.name for t in self._registry.all()}
        for tool in self._skill_loader.get_all_tools():
            if tool.name in existing:
                continue
            self._registry.register(tool)
            added += 1
        return added

    async def notify_tools_changed(self) -> None:
        """Push `notifications/tools/list_changed` to the client over the
        same stdio pipe `serve_stdio()` is reading. No-op if stdio isn't
        running yet (the next `tools/list` call will pick up the new
        registry contents anyway)."""
        if not self._running or self._stdout_lock is None:
            return
        msg = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
        async with self._stdout_lock:
            try:
                sys.stdout.write(json.dumps(msg) + "\n")
                sys.stdout.flush()
            except Exception as e:
                logger.debug("tools/list_changed push failed: %s", e)

    def _rebuild_tool_registry(self) -> None:
        self._registry.clear()
        register_core_tools(
            self._registry,
            self._storage,
            self._graph_engine,
            self._skill_loader,
            self._repo_path,
            self._project_name,
        )
        register_cluster_tools(self._registry, self._storage)
        register_redundancy_tools(
            self._registry, self._storage, self._graph_engine, self._config
        )
        for tool in self._skill_loader.get_all_tools():
            self._registry.register(tool)

    async def reload_skills(self, active_skills: list[str]) -> None:
        await self._skill_loader.reload(active_skills)
        self._rebuild_tool_registry()
        logger.info("MCP tools reloaded — skills: %s", ", ".join(active_skills) or "(none)")

    async def serve_stdio(self) -> None:
        self._running = True
        self._stdout_lock = asyncio.Lock()
        loop = asyncio.get_event_loop()

        # Cross-platform stdin reader. `loop.connect_read_pipe(sys.stdin)`
        # works on Unix but fails on Windows's default ProactorEventLoop
        # ("NotImplementedError"); a worker thread doing blocking
        # `sys.stdin.readline()` works on both. The buffer is unbounded
        # because MCP clients send one short message per JSON-RPC call,
        # not high-throughput streams.
        logger.info("MCP stdio server ready")

        while self._running:
            try:
                line = await loop.run_in_executor(None, sys.stdin.readline)
                if not line:
                    break
                msg = json.loads(line.strip())
                response = await self._handle(msg)
                if response is not None:
                    out = json.dumps(response) + "\n"
                    # Serialize all stdout writes through one asyncio lock
                    # so background `notify_tools_changed` can never
                    # interleave a frame between a response's header and
                    # body. JSON-RPC over stdio is line-delimited; partial
                    # writes corrupt the stream.
                    async with self._stdout_lock:
                        sys.stdout.write(out)
                        sys.stdout.flush()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"MCP error: {e}", exc_info=True)

    async def _handle(self, msg: dict) -> dict | None:
        method = msg.get("method", "")
        msg_id = msg.get("id")

        if method == "initialize":
            try:
                _ver = __import__("cortex").__version__
            except Exception:
                _ver = "0.0.0"
            return self._ok(msg_id, {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "cortex", "version": _ver},
            })

        if method == "tools/list":
            return self._ok(msg_id, {"tools": self._registry.as_mcp_list()})

        if method == "tools/call":
            params = msg.get("params", {})
            tool_name = params.get("name")
            args = params.get("arguments", {})
            tool = self._registry.get(tool_name)
            if tool is None:
                return self._error(msg_id, -32601, f"Unknown tool: {tool_name}")
            try:
                result = tool.handler(**args)
                if asyncio.iscoroutine(result):
                    result = await result
                return self._ok(msg_id, {
                    "content": [{"type": "text", "text": mcp_encode(result)}]
                })
            except Exception as e:
                return self._error(msg_id, -32603, str(e))

        if method == "notifications/initialized":
            return None

        return self._error(msg_id, -32601, f"Method not found: {method}")

    def _ok(self, msg_id, result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _error(self, msg_id, code: int, message: str) -> dict:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    def stop(self) -> None:
        self._running = False

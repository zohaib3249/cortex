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

        for tool in skill_loader.get_all_tools():
            self._registry.register(tool)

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
        loop = asyncio.get_event_loop()
        reader = asyncio.StreamReader()
        protocol = asyncio.StreamReaderProtocol(reader)
        await loop.connect_read_pipe(lambda: protocol, sys.stdin)

        logger.info("MCP stdio server ready")

        while self._running:
            try:
                line = await reader.readline()
                if not line:
                    break
                msg = json.loads(line.decode("utf-8").strip())
                response = await self._handle(msg)
                if response is not None:
                    out = json.dumps(response) + "\n"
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
            return self._ok(msg_id, {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "cortex", "version": __import__("cortex").__version__},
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

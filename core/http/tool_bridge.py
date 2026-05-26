"""Expose MCP tools to the HTTP dashboard (list, options, invoke)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from core.mcp.compact import mcp_encode
from core.mcp.core_tools import register_core_tools
from core.mcp.tool_registry import ToolDefinition, ToolRegistry

# Maps JSON-schema property names to option sources for the UI.
_PARAM_OPTION_KIND = {
    "path": "file",
    "file": "file",
    "node_id": "node",
    "from_id": "node",
    "to_id": "node",
    "name": "symbol",
    "symbol": "symbol",
}


def build_tool_registry(
    storage,
    graph_engine,
    skill_loader,
    repo_path: Path,
    project_name: str,
) -> ToolRegistry:
    registry = ToolRegistry()
    register_core_tools(
        registry,
        storage,
        graph_engine,
        skill_loader,
        repo_path,
        project_name,
    )
    if skill_loader:
        for tool in skill_loader.get_all_tools():
            registry.register(tool)
    return registry


def list_tools_ui(registry: ToolRegistry) -> list[dict]:
    tools: list[dict] = []
    for t in sorted(registry.all(), key=lambda x: x.name):
        props = t.input_schema.get("properties") or {}
        required = set(t.input_schema.get("required") or [])
        fields = []
        for key, spec in props.items():
            if not isinstance(spec, dict):
                spec = {}
            fields.append(
                {
                    "name": key,
                    "type": spec.get("type", "string"),
                    "description": spec.get("description", ""),
                    "required": key in required,
                    "default": spec.get("default"),
                    "options": _PARAM_OPTION_KIND.get(key, "text"),
                }
            )
        tools.append(
            {
                "name": t.name,
                "description": t.description,
                "skill": t.skill,
                "fields": fields,
            }
        )
    return tools


async def invoke_tool(registry: ToolRegistry, name: str, arguments: dict) -> Any:
    tool = registry.get(name)
    if tool is None:
        raise ValueError(f"Unknown tool: {name}")
    args = _coerce_arguments(tool, arguments or {})
    result = tool.handler(**args)
    if asyncio.iscoroutine(result):
        result = await result
    return result


def format_tool_result(result: Any) -> dict:
    if isinstance(result, (dict, list)):
        text = mcp_encode(result)
    else:
        text = str(result)
    return {"text": text, "parsed": result if isinstance(result, (dict, list)) else None}


def _coerce_arguments(tool: ToolDefinition, raw: dict) -> dict:
    props = tool.input_schema.get("properties") or {}
    out: dict = {}
    for key, spec in props.items():
        if key not in raw or raw[key] in (None, ""):
            continue
        val = raw[key]
        if isinstance(spec, dict) and spec.get("type") == "integer":
            out[key] = int(val)
        elif isinstance(spec, dict) and spec.get("type") == "boolean":
            out[key] = val in (True, "true", "1", 1)
        else:
            out[key] = val
    return out


def fetch_options(
    kind: str,
    storage,
    graph_engine,
    repo_path: Path,
    *,
    q: str = "",
    limit: int = 500,
) -> list[dict]:
    cap = min(max(limit, 10), 5000)
    query = (q or "").strip().lower()
    root = repo_path.resolve()

    if kind == "file":
        items = []
        for p in storage.symbols.all_file_paths():
            try:
                rel = str(Path(p).resolve().relative_to(root))
            except ValueError:
                rel = p
            label = rel
            if query and query not in label.lower():
                continue
            items.append({"value": rel, "label": rel})
            if len(items) >= cap:
                break
        return items

    if kind == "node":
        if graph_engine is None:
            return []
        export = graph_engine.export_graph(limit=min(cap, 10_000))
        items = []
        for n in export.get("nodes", []):
            nid = n.get("id", "")
            label = n.get("label") or n.get("name") or nid
            hay = f"{nid} {label}".lower()
            if query and query not in hay:
                continue
            items.append({"value": nid, "label": label, "type": n.get("type")})
            if len(items) >= cap:
                break
        return items

    if kind == "symbol":
        return _symbol_options(storage, root, query, cap)

    return []


def _symbol_options(storage, root: Path, query: str, cap: int) -> list[dict]:
    db = storage._db
    sql = """
        SELECT name, 'class' AS kind FROM classes
        UNION SELECT name, 'method' FROM methods
        UNION SELECT name, 'function' FROM methods WHERE class_id IS NULL
        ORDER BY name
    """
    seen: set[str] = set()
    items: list[dict] = []
    try:
        for row in db.execute(sql):
            name = row["name"]
            if name in seen:
                continue
            seen.add(name)
            if query and query not in name.lower():
                continue
            items.append({"value": name, "label": name, "kind": row["kind"]})
            if len(items) >= cap:
                break
    except Exception:
        for sym in storage.symbols.find_symbol(query or "a", None)[:cap]:
            name = sym.get("name", "")
            if not name or name in seen:
                continue
            seen.add(name)
            items.append({"value": name, "label": name, "kind": sym.get("kind", "symbol")})
    return items

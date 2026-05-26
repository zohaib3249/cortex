from pathlib import Path

from core.mcp.code_reader import read_code_range
from core.mcp.compact import compact_dict, compact_file_metadata

from .tool_registry import ToolDefinition, ToolRegistry


def register_core_tools(registry: ToolRegistry, storage, graph_engine=None, skill_loader=None, repo_path=None, project_name: str = "project") -> None:
    root = Path(repo_path).resolve() if repo_path else Path(".").resolve()
    registry.register_many([
        ToolDefinition(
            name="find_symbol",
            description="Return full metadata for a named symbol (class, function, method).",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Symbol name"},
                    "file": {"type": "string", "description": "Optional file path filter"},
                },
                "required": ["name"],
            },
            handler=lambda name, file=None: _compact_list(storage.symbols.find_symbol(name, file)),
        ),
        ToolDefinition(
            name="find_symbol_usages",
            description="Return every location where a symbol is referenced.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                },
                "required": ["name"],
            },
            handler=lambda name: _compact_list(storage.symbols.find_usages(name)),
        ),
        ToolDefinition(
            name="get_file_metadata",
            description=(
                "File skeleton only (no source): classes, methods, imports, line_start/line_end. "
                "Use before get_code. Response is compact (no extra whitespace)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or absolute file path"},
                },
                "required": ["path"],
            },
            handler=lambda path: compact_file_metadata(storage.symbols.get_file_metadata(path)),
        ),
        ToolDefinition(
            name="get_code",
            description=(
                "Return source for a line range. Pass symbol= (from get_file_metadata) "
                "or line_start + line_end. Includes path, line_start, line_end, compact code text."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "symbol": {"type": "string", "description": "Class, method, or function name"},
                    "line_start": {"type": "integer"},
                    "line_end": {"type": "integer"},
                    "include_code": {"type": "boolean", "default": True},
                    "context_lines": {"type": "integer", "default": 0},
                },
                "required": ["path"],
            },
            handler=lambda path, symbol=None, line_start=None, line_end=None, include_code=True, context_lines=0: read_code_range(
                storage,
                root,
                path=path,
                symbol=symbol,
                line_start=line_start,
                line_end=line_end,
                include_code=include_code,
                context_lines=context_lines,
            ),
        ),
        ToolDefinition(
            name="get_repo_overview",
            description=(
                "Start here on a new task: project stats, folder tree, graph sample, skills. "
                "No source code — token-minimized."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "budget": {"type": "integer", "default": 5000},
                },
            },
            handler=lambda budget=5000: _repo_overview(
                storage, graph_engine, skill_loader, root, project_name, budget
            ),
        ),
        ToolDefinition(
            name="get_architecture_summary",
            description="Return high-level summary of the indexed repository.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: compact_dict(_architecture_summary(storage, graph_engine, skill_loader, root)),
        ),
        ToolDefinition(
            name="list_indexed_files",
            description="Return relative file paths currently indexed (compact list).",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: _relative_paths(storage, root),
        ),
        ToolDefinition(
            name="trace_symbol_calls",
            description="Trace call graph from a symbol outward (callers/callees).",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "file": {"type": "string", "description": "File containing the symbol"},
                    "depth": {"type": "integer", "default": 3},
                },
                "required": ["name"],
            },
            handler=lambda name, file=None, depth=3: compact_dict(
                _trace_calls(storage, graph_engine, name, file, depth)
            ),
        ),
        ToolDefinition(
            name="find_dependencies",
            description="List modules imported by a file and files that depend on it.",
            input_schema={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=lambda path: compact_dict(_find_dependencies(storage, graph_engine, path)),
        ),
        ToolDefinition(
            name="get_graph_neighbors",
            description="Return graph neighbors for a node id (e.g. file:/abs/path.py).",
            input_schema={
                "type": "object",
                "properties": {
                    "node_id": {"type": "string"},
                    "depth": {"type": "integer", "default": 2},
                },
                "required": ["node_id"],
            },
            handler=lambda node_id, depth=2: compact_dict(_graph_neighbors(graph_engine, node_id, depth)),
        ),
        ToolDefinition(
            name="search_codebase",
            description="Search symbol names and file paths (structured, not embeddings).",
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": 25},
                },
                "required": ["query"],
            },
            handler=lambda query, limit=25: _search_codebase(storage, query, limit, root),
        ),
        ToolDefinition(
            name="get_code_issues",
            description=(
                "Return lint, type, import, and syntax issues for a file or the project. "
                "Each issue includes file path, line, severity, code (e.g. E0602, F821), category "
                "(undefined, import, type, syntax), and Cortex context: where the symbol is defined "
                "in the project, references/usages, and hints. Uses pyright/ruff/pylint/tsc when installed, "
                "plus builtin Python checks."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path. Omit to scan project (capped).",
                    },
                    "limit": {"type": "integer", "default": 200},
                },
            },
            handler=lambda path=None, limit=200: _get_code_issues(storage, repo_path, path, limit),
        ),
        ToolDefinition(
            name="get_project_context",
            description=(
                "Full project context (custom sections). For new tasks prefer get_repo_overview first. "
                "Sections: summary, files, graph, skills, symbols_compact."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "budget": {"type": "integer", "default": 8000, "description": "Max token budget"},
                    "sections": {
                        "type": "string",
                        "default": "summary,symbols_compact,graph,skills",
                        "description": "Comma-separated: summary, symbols_compact, graph, skills, files",
                    },
                },
            },
            handler=lambda budget=8000, sections="summary,symbols_compact,graph,skills": _project_context(
                storage, graph_engine, skill_loader, repo_path, project_name, budget, sections
            ),
        ),
    ])


def _architecture_summary(storage, graph_engine, skill_loader, root: Path) -> dict:
    stats = storage.stats()
    graph_stats = graph_engine.stats() if graph_engine else {"nodes": 0, "edges": 0}

    # Top directories by file count
    dir_counts: dict[str, int] = {}
    for p in storage.symbols.all_file_paths():
        try:
            rel = Path(p).resolve().relative_to(root)
            top = str(rel.parts[0]) if rel.parts else "."
        except ValueError:
            top = Path(p).parent.name or "."
        dir_counts[top] = dir_counts.get(top, 0) + 1
    top_dirs = sorted(dir_counts.items(), key=lambda x: -x[1])[:10]

    # Skill summary
    skills_status = []
    if skill_loader:
        try:
            skills_status = skill_loader.get_skill_status()
        except Exception:
            pass

    return {
        "files": stats.get("files", 0),
        "symbols": stats.get("symbols", 0),
        "graph_nodes": graph_stats.get("nodes", 0),
        "graph_edges": graph_stats.get("edges", 0),
        "top_directories": [{"dir": d, "files": c} for d, c in top_dirs],
        "skills": skills_status,
    }


def _compact_list(items: list) -> list:
    return [compact_dict(x) if isinstance(x, dict) else x for x in (items or [])]


def _relative_paths(storage, root: Path) -> list[str]:
    out = []
    for p in storage.symbols.all_file_paths():
        try:
            out.append(str(Path(p).resolve().relative_to(root)))
        except ValueError:
            out.append(p)
    return sorted(out)[:500]


def _repo_overview(storage, graph_engine, skill_loader, root, project_name, budget):
    data = _project_context(
        storage,
        graph_engine,
        skill_loader,
        str(root),
        project_name,
        budget,
        "summary,files,graph,skills",
    )
    return compact_dict(data)


def _get_code_issues(storage, repo_path, path: str | None, limit: int) -> dict:
    from pathlib import Path
    from core.diagnostics import DiagnosticsEngine

    root = Path(repo_path) if repo_path else Path(".")
    engine = DiagnosticsEngine(root, storage.symbols if storage else None)
    if path:
        result = engine.get_file_issues(path)
        # Cap issues per file to avoid response bloat
        if len(result.get("issues", [])) > limit:
            result["issues"] = result["issues"][:limit]
            result["truncated"] = True
        return compact_dict(result)
    cap = min(limit, 100)  # Hard cap for project-wide scans via MCP
    return compact_dict(engine.get_project_issues(limit=cap))


def _project_context(storage, graph_engine, skill_loader, repo_path, project_name, budget, sections):
    from pathlib import Path
    from core.retrieval.project_context import ProjectContextBuilder
    from core.retrieval.token_optimizer import TokenOptimizer

    builder = ProjectContextBuilder(
        storage,
        graph_engine,
        Path(repo_path) if repo_path else Path("."),
        project_name,
        skill_loader,
        token_budget=budget,
    )
    sec = [s.strip() for s in sections.split(",") if s.strip()]
    data = builder.build(sections=sec, budget=budget)
    return compact_dict(TokenOptimizer().optimize_dict(data, budget))


def _resolve_file_path(storage, path: str) -> str:
    p = Path(path)
    if p.is_absolute():
        return str(p.resolve())
    meta = storage.symbols.get_file_metadata(path)
    if meta:
        return path
    for fp in storage.symbols.all_file_paths():
        if fp.endswith(path) or path in fp:
            return fp
    return str(p.resolve())


def _trace_calls(storage, graph_engine, name: str, file: str | None, depth: int) -> dict:
    symbols = storage.symbols.find_symbol(name, file)
    if not symbols and not graph_engine:
        return {"symbol": name, "matches": [], "graph": None}
    result = {"symbol": name, "matches": symbols, "graph": None}
    if graph_engine and file:
        resolved = _resolve_file_path(storage, file)
        result["graph"] = graph_engine.trace_calls(resolved, name, depth)
    elif graph_engine and symbols:
        f = symbols[0].get("file")
        if f:
            result["graph"] = graph_engine.trace_calls(f, name, depth)
    return result


def _find_dependencies(storage, graph_engine, path: str) -> dict:
    resolved = _resolve_file_path(storage, path)
    out = {"file": resolved, "imports": [], "dependents": []}
    meta = storage.symbols.get_file_metadata(resolved)
    if meta:
        out["imports"] = [
            (i.get("source_module") or i.get("name")) if isinstance(i, dict) else i
            for i in meta.get("imports", [])
        ]
    if graph_engine:
        from core.graph.graph_models import EdgeType
        file_id = f"file:{resolved}"
        out["imports_graph"] = [
            {"module": e.to_id.replace("module:", ""), "type": e.type.value}
            for e in graph_engine._storage.all_edges()
            if e.from_id == file_id and e.type == EdgeType.IMPORTS
        ]
        out["dependents"] = [
            d.replace("file:", "")
            for d in graph_engine.dependency.get_dependents(resolved)
        ]
    return out


def _graph_neighbors(graph_engine, node_id: str, depth: int) -> dict:
    if graph_engine is None:
        return {"error": "graph engine not available"}
    result = graph_engine.get_neighbors(node_id, depth=depth)
    data = result.to_dict()
    # If file: node has no edges, bridge to exec: nodes for the same file path
    if node_id.startswith("file:") and not data.get("edges"):
        file_path = node_id[5:]
        exec_results = _exec_neighbors_for_file(graph_engine, file_path, depth)
        if exec_results.get("edges"):
            return exec_results
    return data


def _exec_neighbors_for_file(graph_engine, file_path: str, depth: int) -> dict:
    """Return execution graph neighbors for all exec: nodes belonging to a file."""
    storage = graph_engine._storage
    prefix = f"exec:{file_path}:"
    exec_nodes = [n for n in storage.all_nodes() if n.id.startswith(prefix)]
    if not exec_nodes:
        return {"root": f"file:{file_path}", "nodes": [], "edges": []}
    all_nodes: dict[str, dict] = {}
    all_edges: list[dict] = []
    seen_edges: set[tuple] = set()
    for exec_node in exec_nodes[:20]:
        sub = graph_engine.get_neighbors(exec_node.id, depth=depth)
        sub_data = sub.to_dict()
        for n in sub_data.get("nodes", []):
            all_nodes[n["id"]] = n
        for e in sub_data.get("edges", []):
            key = (e["from"], e["to"], e.get("type", ""))
            if key not in seen_edges:
                seen_edges.add(key)
                all_edges.append(e)
    return {
        "root": f"file:{file_path}",
        "nodes": list(all_nodes.values()),
        "edges": all_edges,
    }


def _search_codebase(storage, query: str, limit: int, root: Path) -> list[dict]:
    q = query.lower()
    results = []
    for sym in storage.symbols.find_symbol(query):
        row = {"kind": "symbol", **sym}
        if row.get("file"):
            try:
                row["file"] = str(Path(row["file"]).resolve().relative_to(root))
            except ValueError:
                pass
        results.append(compact_dict(row))
    seen = {r.get("file") for r in results}
    for path in storage.symbols.all_file_paths():
        if q in path.lower() and path not in seen:
            try:
                rel = str(Path(path).resolve().relative_to(root))
            except ValueError:
                rel = path
            results.append({"kind": "file", "path": rel})
        if len(results) >= limit:
            break
    return results[:limit]

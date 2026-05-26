import json
from pathlib import Path

from .tool_registry import ToolDefinition, ToolRegistry


def register_core_tools(registry: ToolRegistry, storage, graph_engine=None, skill_loader=None, repo_path=None, project_name: str = "project") -> None:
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
            handler=lambda name, file=None: storage.symbols.find_symbol(name, file),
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
            handler=lambda name: storage.symbols.find_usages(name),
        ),
        ToolDefinition(
            name="get_file_metadata",
            description="Return structured metadata for a file: classes, methods, imports.",
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or absolute file path"},
                },
                "required": ["path"],
            },
            handler=lambda path: storage.symbols.get_file_metadata(path),
        ),
        ToolDefinition(
            name="get_architecture_summary",
            description="Return high-level summary of the indexed repository.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: storage.stats(),
        ),
        ToolDefinition(
            name="list_indexed_files",
            description="Return all file paths currently indexed by Cortex.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: storage.symbols.all_file_paths(),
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
            handler=lambda name, file=None, depth=3: _trace_calls(storage, graph_engine, name, file, depth),
        ),
        ToolDefinition(
            name="find_dependencies",
            description="List modules imported by a file and files that depend on it.",
            input_schema={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=lambda path: _find_dependencies(storage, graph_engine, path),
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
            handler=lambda node_id, depth=2: _graph_neighbors(graph_engine, node_id, depth),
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
            handler=lambda query, limit=25: _search_codebase(storage, query, limit),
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
                "Return token-optimized overview of the whole indexed project: "
                "stats, compact symbols, graph sample, and active skill summaries (Django routes, React components, etc.)."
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


def _get_code_issues(storage, repo_path, path: str | None, limit: int) -> dict:
    from pathlib import Path
    from core.diagnostics import DiagnosticsEngine

    root = Path(repo_path) if repo_path else Path(".")
    engine = DiagnosticsEngine(root, storage.symbols if storage else None)
    if path:
        return engine.get_file_issues(path)
    return engine.get_project_issues(limit=limit)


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
    return TokenOptimizer().optimize_dict(data, budget)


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
            i.get("source_module") or i.get("name")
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
    return graph_engine.get_neighbors(node_id, depth=depth).to_dict()


def _search_codebase(storage, query: str, limit: int) -> list[dict]:
    q = query.lower()
    results = []
    for sym in storage.symbols.find_symbol(query):
        results.append({"kind": "symbol", **sym})
    seen = {r.get("file") for r in results}
    for path in storage.symbols.all_file_paths():
        if q in path.lower() and path not in seen:
            results.append({"kind": "file", "path": path})
        if len(results) >= limit:
            break
    return results[:limit]

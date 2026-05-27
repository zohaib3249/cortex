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
            name="search",
            description=(
                "Deep search across all indexed symbols: classes, methods, functions, constants, "
                "imports, and files. Supports full-text query, kind filter, path scope, language, "
                "base class, decorator, argument name, return type, async flag, sort, and pagination. "
                "Use instead of search_codebase when you need precision filters or paginated results."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Free-text query matched against name, docstring, file path, "
                            "bases, decorators, argument names. All tokens must match (AND). "
                            "Empty string returns everything (filtered by other params)."
                        ),
                    },
                    "kind": {
                        "type": "string",
                        "description": "Restrict result type: class | method | function | constant | import | file",
                    },
                    "path_filter": {
                        "type": "string",
                        "description": (
                            "Substring matched against file path. "
                            "e.g. 'orders/' restricts to the orders directory. "
                            "e.g. 'views.py' restricts to files named views.py."
                        ),
                    },
                    "language": {
                        "type": "string",
                        "description": "Restrict to a language: python | javascript | typescript | dart | go | ...",
                    },
                    "base_class": {
                        "type": "string",
                        "description": "Return only classes that extend/inherit this base (substring match). e.g. 'ModelViewSet'",
                    },
                    "decorator": {
                        "type": "string",
                        "description": "Return only symbols decorated with this decorator (substring match). e.g. 'shared_task' or 'login_required'",
                    },
                    "has_arg": {
                        "type": "string",
                        "description": "Return only methods/functions that have a parameter with this name (substring match). e.g. 'request' or 'user_id'",
                    },
                    "returns": {
                        "type": "string",
                        "description": "Return only methods/functions whose return type annotation contains this string. e.g. 'QuerySet' or 'Response'",
                    },
                    "is_async": {
                        "type": "boolean",
                        "description": "true = async only, false = sync only. Omit for both.",
                    },
                    "sort_by": {
                        "type": "string",
                        "description": "Sort field: name (default) | file | line | kind",
                        "default": "name",
                    },
                    "sort_dir": {
                        "type": "string",
                        "description": "asc (default) | desc",
                        "default": "asc",
                    },
                    "page": {
                        "type": "integer",
                        "description": "Page number (1-based, default 1)",
                        "default": 1,
                    },
                    "per_page": {
                        "type": "integer",
                        "description": "Results per page (default 30, max 100)",
                        "default": 30,
                    },
                },
            },
            handler=lambda query="", kind=None, path_filter=None, language=None,
                           base_class=None, decorator=None, has_arg=None, returns=None,
                           is_async=None, sort_by="name", sort_dir="asc",
                           page=1, per_page=30: _deep_search(
                storage, root,
                query=query, kind=kind, path_filter=path_filter, language=language,
                base_class=base_class, decorator=decorator, has_arg=has_arg, returns=returns,
                is_async=is_async, sort_by=sort_by, sort_dir=sort_dir,
                page=page, per_page=min(per_page, 100),
            ),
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
        ToolDefinition(
            name="get_folder_summary",
            description=(
                "Return a structured summary for a specific folder: file list, "
                "language breakdown, top classes/functions, imports used, "
                "and graph connections. Pass a relative or absolute folder path."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative or absolute folder path to summarize",
                    },
                    "depth": {
                        "type": "integer",
                        "default": 1,
                        "description": "How many subfolder levels to include (1=direct children only)",
                    },
                    "limit": {
                        "type": "integer",
                        "default": 50,
                        "description": "Max symbols to return per folder",
                    },
                },
                "required": ["path"],
            },
            handler=lambda path, depth=1, limit=50: compact_dict(
                _folder_summary(storage, graph_engine, root, path, depth, limit)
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
    out: dict = {"file": resolved, "imports": [], "dependents": []}

    # ── imports from metadata DB (always available) ──────────────────────────
    meta = storage.symbols.get_file_metadata(resolved)
    if meta:
        seen_mods: set[str] = set()
        imports_list = []
        for i in meta.get("imports", []):
            mod = (i.get("source_module") or i.get("name")) if isinstance(i, dict) else i
            name = i.get("name") if isinstance(i, dict) else i
            alias = i.get("alias") if isinstance(i, dict) else None
            line = i.get("line") if isinstance(i, dict) else None
            if mod and mod not in seen_mods:
                seen_mods.add(mod)
                entry: dict = {"module": mod}
                if name and name != mod:
                    entry["name"] = name
                if alias:
                    entry["alias"] = alias
                if line:
                    entry["line"] = line
                imports_list.append(entry)
        out["imports"] = imports_list

    # ── dependents: graph engine if available, else DB-based fallback ────────
    if graph_engine:
        from core.graph.graph_models import EdgeType
        file_id = f"file:{resolved}"
        out["dependents"] = [
            d.replace("file:", "")
            for d in graph_engine.dependency.get_dependents(resolved)
        ]
    else:
        # Fallback: scan imports table for other files that import from this module.
        # Derive the module name from the file path (e.g. core/integrations/installer.py
        # → core.integrations.installer).
        try:
            mod_name = resolved.replace("/", ".").replace("\\", ".").removesuffix(".py")
            # strip leading path segments until we hit a known package root
            parts = mod_name.split(".")
            dependents: list[str] = []
            rows = storage.symbols._db.execute(
                "SELECT DISTINCT f.path FROM imports i"
                " JOIN files f ON f.id = i.file_id"
                " WHERE i.source_module LIKE ?",
                (f"%{parts[-1]}%",),
            ).fetchall()
            for row in rows:
                dep_path = row["path"] if hasattr(row, "__getitem__") else row[0]
                if dep_path != resolved:
                    dependents.append(dep_path)
            out["dependents"] = sorted(dependents)
        except Exception:
            pass  # graph not available and DB fallback failed — return empty list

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


def _folder_summary(storage, graph_engine, root: Path, folder_path: str, depth: int, limit: int) -> dict:
    """Return structured summary of all indexed files under a folder path."""
    # Resolve folder
    p = Path(folder_path)
    if not p.is_absolute():
        p = (root / p).resolve()
    else:
        p = p.resolve()

    folder_str = str(p)

    # Find all indexed files under this folder
    all_paths = storage.symbols.all_file_paths()
    matching: list[str] = []
    for fp in all_paths:
        try:
            Path(fp).resolve().relative_to(p)
            matching.append(fp)
        except ValueError:
            pass

    if not matching:
        return {
            "folder": folder_str,
            "error": "No indexed files found under this path. Try get_repo_overview for available folders.",
        }

    # Language breakdown
    lang_counts: dict[str, int] = {}
    subfolders: dict[str, int] = {}
    for fp in matching:
        try:
            rel = Path(fp).resolve().relative_to(p)
            parts = rel.parts
            if len(parts) > 1:
                sub = parts[0]
                subfolders[sub] = subfolders.get(sub, 0) + 1
        except ValueError:
            pass
        ext = Path(fp).suffix.lower()
        lang_counts[ext] = lang_counts.get(ext, 0) + 1

    # Gather symbols from all matching files
    all_classes: list[dict] = []
    all_functions: list[dict] = []
    all_imports: dict[str, int] = {}

    for fp in matching[:200]:  # cap to avoid huge loops
        meta = storage.symbols.get_file_metadata(fp)
        if not meta:
            continue
        for cls in meta.get("classes", []):
            all_classes.append({
                "name": cls["name"],
                "file": fp,
                "line_start": cls.get("line_start"),
                "method_count": len(cls.get("methods", [])),
                "docstring": (cls.get("docstring") or "")[:80] or None,
            })
        for fn in meta.get("functions", []):
            all_functions.append({
                "name": fn["name"],
                "file": fp,
                "line_start": fn.get("line_start"),
                "returns": fn.get("returns"),
                "docstring": (fn.get("docstring") or "")[:80] or None,
            })
        for imp in meta.get("imports", []):
            mod = imp.get("source_module") or imp.get("module") or imp.get("name") or ""
            if mod:
                top = mod.split(".")[0]
                all_imports[top] = all_imports.get(top, 0) + 1

    # Graph edges involving this folder
    graph_connections: list[dict] = []
    if graph_engine:
        from core.graph.graph_models import EdgeType
        folder_files = {f"file:{fp}" for fp in matching}
        for edge in graph_engine._storage.all_edges():
            if edge.type == EdgeType.IMPORTS:
                if edge.from_id in folder_files:
                    graph_connections.append({
                        "from": edge.from_id.replace("file:", ""),
                        "to": edge.to_id.replace("module:", ""),
                        "type": "imports",
                    })
        graph_connections = graph_connections[:30]

    # Relative file paths
    rel_files = []
    for fp in sorted(matching):
        try:
            rel_files.append(str(Path(fp).resolve().relative_to(root)))
        except ValueError:
            rel_files.append(fp)

    return {
        "folder": folder_str,
        "folder_relative": str(p.relative_to(root)) if root in p.parents or p == root else folder_str,
        "files": len(matching),
        "file_list": rel_files[:100],
        "language_breakdown": dict(sorted(lang_counts.items(), key=lambda x: -x[1])),
        "subfolders": dict(sorted(subfolders.items(), key=lambda x: -x[1])[:20]),
        "classes": all_classes[:limit],
        "functions": all_functions[:limit],
        "top_imports": dict(sorted(all_imports.items(), key=lambda x: -x[1])[:20]),
        "graph_imports": graph_connections,
    }


def _search_codebase(storage, query: str, limit: int, root: Path) -> list[dict]:
    """Multi-token search: exact name match, then token-split across symbols, files, docstrings."""
    tokens = [t for t in query.lower().split() if len(t) > 1]
    q = query.lower()
    results: list[dict] = []
    seen_syms: set[str] = set()
    seen_files: set[str] = set()

    def _rel(path: str) -> str:
        try:
            return str(Path(path).resolve().relative_to(root))
        except ValueError:
            return path

    def _add_sym(sym: dict) -> None:
        key = f"{sym.get('file')}:{sym.get('name')}:{sym.get('line_start')}"
        if key in seen_syms:
            return
        seen_syms.add(key)
        row = {"kind": "symbol", **sym}
        if row.get("file"):
            row["file"] = _rel(row["file"])
            seen_files.add(row["file"])
        results.append(compact_dict(row))

    # 1. Exact symbol name match (single token)
    for sym in storage.symbols.find_symbol(query):
        _add_sym(sym)

    # 2. Multi-token substring match via deep_search (name, docstring, file path)
    if len(results) < limit:
        ds = storage.symbols.deep_search(
            query,
            per_page=limit - len(results),
            sort_by="name",
        )
        for sym in ds.get("results", []):
            _add_sym({
                "name": sym.get("name"),
                "type": sym.get("kind"),
                "file": sym.get("file"),
                "line_start": sym.get("line"),
                "line_end": sym.get("line_end"),
                "returns": sym.get("returns"),
                "docstring": sym.get("docstring"),
                "is_async": sym.get("is_async"),
            })

    # 3. File path match
    for path in storage.symbols.all_file_paths():
        if len(results) >= limit:
            break
        rel = _rel(path)
        if rel in seen_files:
            continue
        path_lower = rel.lower()
        if all(t in path_lower for t in tokens) or q in path_lower:
            seen_files.add(rel)
            results.append({"kind": "file", "path": rel})

    return results[:limit]


def _deep_search(
    storage,
    root: Path,
    *,
    query: str = "",
    kind: str | None = None,
    path_filter: str | None = None,
    language: str | None = None,
    base_class: str | None = None,
    decorator: str | None = None,
    has_arg: str | None = None,
    returns: str | None = None,
    is_async: bool | None = None,
    sort_by: str = "name",
    sort_dir: str = "asc",
    page: int = 1,
    per_page: int = 30,
) -> dict:
    """MCP handler: delegate to SymbolRepository.deep_search, relativize paths."""
    raw = storage.symbols.deep_search(
        query,
        kind=kind,
        path_filter=path_filter,
        language=language,
        base_class=base_class,
        decorator=decorator,
        has_arg=has_arg,
        returns=returns,
        is_async=is_async,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=per_page,
    )

    # Relativize file paths for readability
    def _rel(p: str | None) -> str | None:
        if not p:
            return p
        try:
            return str(Path(p).resolve().relative_to(root))
        except ValueError:
            return p

    for r in raw.get("results", []):
        if "file" in r and r["file"]:
            r["file"] = _rel(r["file"])

    return raw

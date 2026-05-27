from core.mcp.tool_registry import ToolDefinition


def make_python_tools(storage, repo_path=None) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="get_function_signature",
            description="Return the full signature of a Python function or method: arguments, types, return type, decorators.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Function or method name"},
                    "file": {"type": "string", "description": "Optional file path filter"},
                },
                "required": ["name"],
            },
            handler=lambda name, file=None: _get_signature(storage, name, file),
            skill="python",
        ),
        ToolDefinition(
            name="find_type_usages",
            description="Find all places in the codebase where a specific type or class is used in annotations.",
            input_schema={
                "type": "object",
                "properties": {
                    "type_name": {"type": "string", "description": "Class or type name to search for"},
                },
                "required": ["type_name"],
            },
            handler=lambda type_name: _find_type_usages(storage, type_name),
            skill="python",
        ),
        ToolDefinition(
            name="get_module_exports",
            description="Return all public names exported by a Python module (from __all__ or top-level definitions).",
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "File path of the module"},
                },
                "required": ["path"],
            },
            handler=lambda path: _get_module_exports(storage, path),
            skill="python",
        ),
        ToolDefinition(
            name="get_python_issues",
            description=(
                "Python lint/type/import errors for a file: pylint E0602, ruff F821, pyright types, "
                "syntax errors. Enriched with Cortex definitions, usages, and constants for each symbol."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Python file path"},
                },
                "required": ["path"],
            },
            handler=lambda path: _get_python_issues(storage, repo_path, path),
            skill="python",
        ),
        ToolDefinition(
            name="find_decorated_symbols",
            description="Find all functions or classes that use a specific decorator.",
            input_schema={
                "type": "object",
                "properties": {
                    "decorator": {"type": "string", "description": "Decorator name (e.g. 'property', 'login_required')"},
                },
                "required": ["decorator"],
            },
            handler=lambda decorator: _find_decorated(storage, decorator),
            skill="python",
        ),
    ]


def _get_python_issues(storage, repo_path, path: str) -> dict:
    from pathlib import Path
    from core.diagnostics import DiagnosticsEngine

    root = Path(repo_path) if repo_path else Path(".")
    engine = DiagnosticsEngine(root, storage.symbols)
    result = engine.get_file_issues(path)
    result["language"] = "python"
    return result


def _get_signature(storage, name: str, file: str | None) -> dict:
    results = storage.symbols.find_symbol(name, file)
    for r in results:
        if r.get("type") in ("function", "method"):
            return {
                "name": r["name"],
                "class": r.get("class_name"),
                "file": r.get("file"),
                "line": r.get("line_start"),
                "arguments": r.get("arguments", []),
                "returns": r.get("returns"),
                "decorators": r.get("decorators", []),
                "is_async": r.get("is_async", False),
                "docstring": r.get("docstring"),
            }
    return {"error": f"Function '{name}' not found"}


def _find_type_usages(storage, type_name: str) -> list:
    return storage.symbols.find_symbol(type_name)


def _get_module_exports(storage, path: str) -> dict:
    meta = storage.symbols.get_file_metadata(path)
    if not meta:
        return {"error": f"File not indexed: {path}"}

    public_classes = [c["name"] for c in meta.get("classes", [])]
    public_funcs = [f["name"] for f in meta.get("functions", []) if not f["name"].startswith("_")]
    return {
        "path": path,
        "classes": public_classes,
        "functions": public_funcs,
    }


def _find_decorated(storage, decorator: str) -> list:
    import json
    dec_lower = decorator.lower()
    results = []
    try:
        # --- methods and functions ---
        rows = storage._db.execute(
            "SELECT m.name, m.class_name, m.decorators, f.path FROM methods m"
            " JOIN files f ON f.id = m.file_id",
        ).fetchall()
        for row in rows:
            decs = json.loads(row["decorators"] or "[]")
            if any(dec_lower in d.lower() for d in decs):
                results.append({
                    "kind": "method" if row["class_name"] else "function",
                    "name": row["name"],
                    "class": row["class_name"] or None,
                    "file": row["path"],
                    "decorators": decs,
                })

        # --- classes (e.g. @dataclass, @router.get, @pytest.mark.*) ---
        rows = storage._db.execute(
            "SELECT c.name, c.decorators, f.path FROM classes c"
            " JOIN files f ON f.id = c.file_id",
        ).fetchall()
        for row in rows:
            decs = json.loads(row["decorators"] or "[]")
            if any(dec_lower in d.lower() for d in decs):
                results.append({
                    "kind": "class",
                    "name": row["name"],
                    "class": None,
                    "file": row["path"],
                    "decorators": decs,
                })

        return results
    except Exception as e:
        return {"error": str(e)}

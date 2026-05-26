from pathlib import Path

from core.mcp.tool_registry import ToolDefinition


def _get_ts_issues(skill, path: str) -> dict:
    from core.diagnostics import DiagnosticsEngine

    repo = getattr(skill, "_repo_path", Path("."))
    storage = getattr(skill, "_storage", None)
    symbols = storage.symbols if storage else None
    engine = DiagnosticsEngine(Path(repo), symbols)
    result = engine.get_file_issues(path)
    result["language"] = "typescript"
    return result


def make_typescript_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="get_typescript_interface",
            description="Return fields and extends clause for a TypeScript interface.",
            input_schema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
            handler=lambda name: skill.get_interface(name),
            skill="typescript",
        ),
        ToolDefinition(
            name="find_type_references",
            description="Find files/lines referencing a TypeScript type or interface name.",
            input_schema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
            handler=lambda name: skill.find_type_references(name),
            skill="typescript",
        ),
        ToolDefinition(
            name="get_typescript_issues",
            description=(
                "TypeScript/JavaScript errors: types, undefined names, bad imports. "
                "Uses pyright or tsc when installed; enriched with indexed symbol definitions and references."
            ),
            input_schema={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=lambda path: _get_ts_issues(skill, path),
            skill="typescript",
        ),
        ToolDefinition(
            name="list_typescript_exports",
            description="List exported types, interfaces, and symbols from a TypeScript file.",
            input_schema={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=lambda path: skill.list_exports(path),
            skill="typescript",
        ),
    ]

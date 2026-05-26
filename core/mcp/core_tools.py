import json
from .tool_registry import ToolDefinition, ToolRegistry


def register_core_tools(registry: ToolRegistry, storage) -> None:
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
    ])

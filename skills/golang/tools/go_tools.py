"""Advanced MCP tools for the Go skill."""

from core.mcp.tool_registry import ToolDefinition


def make_go_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="list_go_structs",
            description=(
                "List Go structs with field count, embedded types, and docstring. "
                "Filter by name substring. Use get_go_struct for full field details."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filter by name substring (case-insensitive)"},
                    "limit": {"type": "integer", "default": 80},
                },
            },
            handler=lambda query=None, limit=80: skill.list_structs(query=query, limit=limit),
            skill="golang",
        ),
        ToolDefinition(
            name="get_go_struct",
            description=(
                "Return full struct definition: all fields with types and struct tags "
                "(json, db, bson, validate, binding), embedded types, all methods "
                "(with receiver, params, return types), and docstring."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Struct name (fuzzy matched)"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.get_struct(name),
            skill="golang",
        ),
        ToolDefinition(
            name="list_go_routes",
            description=(
                "List all HTTP routes registered via gin / echo / fiber / chi / gorilla-mux / net-http. "
                "Each entry: method, path, handler function, middleware chain, router var, file, line. "
                "Filter by HTTP method or path prefix."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "method": {
                        "type": "string",
                        "description": "Filter by HTTP method: GET|POST|PUT|PATCH|DELETE",
                    },
                    "prefix": {
                        "type": "string",
                        "description": "Filter routes whose path starts with this prefix",
                    },
                },
            },
            handler=lambda method=None, prefix=None: skill.list_routes(method=method, prefix=prefix),
            skill="golang",
        ),
        ToolDefinition(
            name="list_go_interfaces",
            description=(
                "List all exported Go interfaces with their method signatures. "
                "Filter by name substring to find Repository / Service / Handler interfaces."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filter by name substring"},
                    "limit": {"type": "integer", "default": 60},
                },
            },
            handler=lambda query=None, limit=60: skill.list_interfaces(query=query, limit=limit),
            skill="golang",
        ),
        ToolDefinition(
            name="list_go_handlers",
            description=(
                "List all HTTP handler functions detected by signature pattern: "
                "gin.Context, echo.Context, fiber.Ctx, http.ResponseWriter+http.Request. "
                "Shows receiver struct (for grouped handlers), params, and returns."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Filter by handler name or receiver struct name",
                    },
                    "limit": {"type": "integer", "default": 80},
                },
            },
            handler=lambda query=None, limit=80: skill.list_handlers(query=query, limit=limit),
            skill="golang",
        ),
        ToolDefinition(
            name="get_go_project_map",
            description=(
                "Compact Go project overview: detected framework, package list, "
                "struct count, interface count, route count, handler count, "
                "sample routes, and top structs."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_project_slice(),
            skill="golang",
        ),
    ]

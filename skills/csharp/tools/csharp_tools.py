"""Advanced MCP tools for the C# skill."""

from core.mcp.tool_registry import ToolDefinition


def make_csharp_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="list_csharp_classes",
            description=(
                "List C# classes, interfaces, records, enums, and controllers. "
                "Filter by kind (class|interface|enum|record|controller) or name substring. "
                "Includes attributes, base types, method count, and namespace."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "description": "class | interface | enum | record | controller",
                    },
                    "query": {"type": "string", "description": "Name substring filter (case-insensitive)"},
                    "limit": {"type": "integer", "default": 80},
                },
            },
            handler=lambda kind=None, query=None, limit=80: skill.list_classes(
                kind=kind, query=query, limit=limit
            ),
            skill="csharp",
        ),
        ToolDefinition(
            name="get_csharp_class",
            description=(
                "Return full class / interface / record details: "
                "all properties (with types, accessors, attributes), "
                "all methods (with params, return type, [HttpGet]/[Authorize] attributes), "
                "all fields, base class chain, implemented interfaces, XML doc comment."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Class or interface name (fuzzy matched)"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.get_class(name),
            skill="csharp",
        ),
        ToolDefinition(
            name="list_aspnet_routes",
            description=(
                "List all ASP.NET Core routes: "
                "controller-based attribute routes ([HttpGet(\"{id}\")], [HttpPost], etc.) "
                "and minimal API endpoints (app.MapGet, app.MapPost). "
                "Each entry: method, path, controller, action, return type, authorize flag, file, line. "
                "Filter by HTTP method or controller name."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "method": {
                        "type": "string",
                        "description": "Filter by HTTP method: GET|POST|PUT|PATCH|DELETE",
                    },
                    "controller": {
                        "type": "string",
                        "description": "Filter by controller name substring",
                    },
                },
            },
            handler=lambda method=None, controller=None: skill.list_routes(
                method=method, controller=controller
            ),
            skill="csharp",
        ),
        ToolDefinition(
            name="list_di_registrations",
            description=(
                "List all dependency injection registrations in Program.cs / Startup.cs / extension methods. "
                "Captures AddSingleton, AddScoped, AddTransient, AddDbContext, AddHttpClient, custom extensions. "
                "Filter by lifetime or service name query."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "lifetime": {
                        "type": "string",
                        "description": "Filter by lifetime: Singleton | Scoped | Transient",
                    },
                    "query": {
                        "type": "string",
                        "description": "Filter by service or implementation type name",
                    },
                },
            },
            handler=lambda lifetime=None, query=None: skill.list_di(
                lifetime=lifetime, query=query
            ),
            skill="csharp",
        ),
        ToolDefinition(
            name="get_csharp_project_map",
            description=(
                "Compact C# project overview: class/interface/record/enum counts, "
                "controller list with route prefix, DI registrations by lifetime, "
                "total routes, namespace list, and sample routes."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_project_slice(),
            skill="csharp",
        ),
    ]

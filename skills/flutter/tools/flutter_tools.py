"""Advanced MCP tools exposed by the Flutter skill."""

from core.mcp.tool_registry import ToolDefinition


def make_flutter_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="list_flutter_widgets",
            description=(
                "List all Flutter widgets and classes indexed in the project. "
                "Kinds: widget | stateful | stateless | bloc | notifier | provider | "
                "service | repository | model. "
                "Includes Freezed/json_serializable flags, method/field counts."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "description": (
                            "Filter by kind: widget|stateful|stateless|bloc|notifier|"
                            "provider|service|repository|model. Omit for all."
                        ),
                    },
                    "limit": {"type": "integer", "default": 100, "description": "Max results"},
                },
            },
            handler=lambda kind=None, limit=100: skill.list_widgets(kind=kind, limit=limit),
            skill="flutter",
        ),
        ToolDefinition(
            name="get_widget_details",
            description=(
                "Return full details for a Flutter widget or class: "
                "all fields (with types, static/const flags), all methods "
                "(with params and return types), bases, mixins, annotations, "
                "is_freezed, is_json_serializable, file, line."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Widget or class name (fuzzy matched)"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.get_widget_details(name),
            skill="flutter",
        ),
        ToolDefinition(
            name="list_flutter_routes",
            description=(
                "Return all named routes and GoRouter / AutoRoute / onGenerateRoute entries. "
                "Includes route name, widget target, path, router type, file, line."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_routes(),
            skill="flutter",
        ),
        ToolDefinition(
            name="list_flutter_providers",
            description=(
                "List all BLoC / Cubit / Provider / Riverpod Notifier state management classes. "
                "Shows exposed state fields, available methods, file, line."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "description": "Filter: bloc | provider | notifier. Omit for all.",
                    },
                    "limit": {"type": "integer", "default": 50},
                },
            },
            handler=lambda kind=None, limit=50: skill.list_providers(kind=kind, limit=limit),
            skill="flutter",
        ),
        ToolDefinition(
            name="list_flutter_api_calls",
            description=(
                "List all HTTP API calls in the Flutter project (Dio, dart:http, Retrofit @GET/@POST, etc.). "
                "Each entry has: method, path, class context, file, line. "
                "Filter by HTTP method (GET/POST/PUT/DELETE) or widget/service class name."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "method": {
                        "type": "string",
                        "description": "Filter by HTTP method: GET | POST | PUT | DELETE | PATCH",
                    },
                    "widget": {
                        "type": "string",
                        "description": "Filter by class/widget name containing this string",
                    },
                    "limit": {"type": "integer", "default": 100},
                },
            },
            handler=lambda method=None, widget=None, limit=100: skill.list_api_calls(
                method=method, widget=widget, limit=limit
            ),
            skill="flutter",
        ),
        ToolDefinition(
            name="get_flutter_api_summary",
            description=(
                "Aggregated view of all API calls: total count, unique endpoints, "
                "breakdown by HTTP method, calls-per-class/service, all base URLs, "
                "and full deduplicated endpoint list."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_api_summary(),
            skill="flutter",
        ),
        ToolDefinition(
            name="list_flutter_base_urls",
            description=(
                "Return all base URLs configured in the project: "
                "Dio BaseOptions.baseUrl, Retrofit @RestApi(baseUrl=...), "
                "and hardcoded URL string constants. Includes file and line."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_base_urls(),
            skill="flutter",
        ),
        ToolDefinition(
            name="list_flutter_constants",
            description=(
                "List all constants in the Flutter project: top-level const/final variables "
                "and static const class members. "
                "Categories: url | color | string | number | bool | other. "
                "Filter by category or name substring."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "description": "Filter: url | color | string | number | bool | other",
                    },
                    "query": {
                        "type": "string",
                        "description": "Name substring filter (case-insensitive)",
                    },
                    "limit": {"type": "integer", "default": 100},
                },
            },
            handler=lambda category=None, query=None, limit=100: skill.list_constants(
                category=category, query=query, limit=limit
            ),
            skill="flutter",
        ),
        ToolDefinition(
            name="list_flutter_env_vars",
            description=(
                "List all environment variables read via String.fromEnvironment / "
                "bool.fromEnvironment / int.fromEnvironment (dart-define pattern). "
                "Shows key, default value, type, file, line."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_env_vars(),
            skill="flutter",
        ),
        ToolDefinition(
            name="get_flutter_pubspec",
            description=(
                "Return parsed pubspec.yaml: project name, version, Flutter SDK constraint, "
                "all dependencies and versions, dev_dependencies, flutter assets, fonts, "
                "and code generation flags (build_runner, freezed, etc.)."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_pubspec_info(),
            skill="flutter",
        ),
        ToolDefinition(
            name="get_flutter_project_map",
            description=(
                "Compact map of the entire Flutter project: widget count, BLoC/Provider count, "
                "route count, service/repo count, total API calls, unique endpoints, "
                "base URLs, constants count, env vars, architecture patterns detected, "
                "key dependencies, and samples of widgets/routes/API calls."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_project_slice(),
            skill="flutter",
        ),
    ]

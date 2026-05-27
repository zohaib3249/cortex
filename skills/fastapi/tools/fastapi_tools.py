"""Advanced MCP tools for the FastAPI/Flask skill."""

from core.mcp.tool_registry import ToolDefinition


def make_fastapi_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="list_api_routes",
            description=(
                "List all FastAPI/Flask API routes with: method, full path, handler function, "
                "router variable, response_model, status_code, OpenAPI tags, and file/line. "
                "Filter by HTTP method or tag."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "method": {
                        "type": "string",
                        "description": "Filter by HTTP method: GET|POST|PUT|PATCH|DELETE",
                    },
                    "tag": {"type": "string", "description": "Filter by OpenAPI tag name"},
                    "limit": {"type": "integer", "default": 100},
                },
            },
            handler=lambda method=None, tag=None, limit=100: skill.list_routes(
                method=method, tag=tag, limit=limit
            ),
            skill="fastapi",
        ),
        ToolDefinition(
            name="get_route_handler",
            description=(
                "Return full details for a specific route handler: all parameters "
                "(path/query/body/header/cookie/dependency), response model, "
                "status code, Depends() list, tags, summary, and docstring."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "handler": {
                        "type": "string",
                        "description": "Handler function name",
                    },
                    "path": {
                        "type": "string",
                        "description": "Route path, e.g. /users/{id}",
                    },
                },
            },
            handler=lambda handler=None, path=None: skill.get_route_handler(
                handler=handler, path=path
            ),
            skill="fastapi",
        ),
        ToolDefinition(
            name="list_pydantic_models",
            description=(
                "List all Pydantic BaseModel / BaseSettings / SQLModel classes. "
                "Includes field count, validator count, and docstring. "
                "Use query to filter by name. BaseSettings models contain env var config."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Name substring filter"},
                    "base": {
                        "type": "string",
                        "description": "Filter by base class: BaseModel | BaseSettings | SQLModel",
                    },
                    "limit": {"type": "integer", "default": 60},
                },
            },
            handler=lambda query=None, base=None, limit=60: skill.list_pydantic_models(
                query=query, base=base, limit=limit
            ),
            skill="fastapi",
        ),
        ToolDefinition(
            name="get_pydantic_model",
            description=(
                "Return full details for a Pydantic model: all fields with types, defaults, "
                "required/optional, all validators, Config class settings (orm_mode, env_prefix, etc.). "
                "For BaseSettings models, fields map to environment variables."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Model class name (fuzzy matched)"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.get_pydantic_model(name),
            skill="fastapi",
        ),
        ToolDefinition(
            name="list_api_routers",
            description=(
                "List all FastAPI APIRouter / Flask Blueprint instances "
                "with prefix, tags, global dependencies, and file/line. "
                "Shows the routing structure of the application."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_routers(),
            skill="fastapi",
        ),
        ToolDefinition(
            name="get_app_settings",
            description=(
                "Return all application settings / configuration from Pydantic BaseSettings models. "
                "These models define env vars consumed by the application. "
                "Returns field names, types, defaults, and env_prefix if set."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_settings_models(),
            skill="fastapi",
        ),
        ToolDefinition(
            name="list_api_middleware",
            description=(
                "List all middleware registered via app.add_middleware() or similar. "
                "Returns middleware class, constructor args (e.g. CORS allowed_origins), "
                "and registration order."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_middlewares(),
            skill="fastapi",
        ),
        ToolDefinition(
            name="get_fastapi_project_map",
            description=(
                "Compact map of the entire FastAPI/Flask project: "
                "framework name, total routes by HTTP method, pydantic model count, "
                "router/blueprint list, middleware list, settings model fields, "
                "and sample routes."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_project_slice(),
            skill="fastapi",
        ),
    ]

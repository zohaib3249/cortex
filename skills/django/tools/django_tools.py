from core.mcp.tool_registry import ToolDefinition


def make_django_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="get_endpoint_payload",
            description=(
                "Return the full chain for a Django REST API endpoint: "
                "URL pattern → ViewSet → permission classes → serializer → model fields."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL path, e.g. /api/users/"},
                },
                "required": ["url"],
            },
            handler=lambda url: skill.get_endpoint_payload(url),
            skill="django",
        ),
        ToolDefinition(
            name="trace_request_flow",
            description=(
                "Trace the full request→response chain for a URL: "
                "URL conf → ViewSet → permissions → serializer → queryset → model."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                },
                "required": ["url"],
            },
            handler=lambda url: skill.trace_request_flow(url),
            skill="django",
        ),
        ToolDefinition(
            name="find_model_exposure",
            description="Find every API endpoint that exposes a given Django model.",
            input_schema={
                "type": "object",
                "properties": {
                    "model": {"type": "string", "description": "Model class name"},
                },
                "required": ["model"],
            },
            handler=lambda model: skill.find_model_exposure(model),
            skill="django",
        ),
        ToolDefinition(
            name="get_serializer_fields",
            description="Return all fields defined on a serializer, including nested serializers and Meta.fields.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Serializer class name"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.get_serializer_fields(name),
            skill="django",
        ),
        ToolDefinition(
            name="get_model_fields",
            description="Return all fields and relationships on a Django model.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Model class name"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.get_model_fields(name),
            skill="django",
        ),
        ToolDefinition(
            name="list_django_urls",
            description="Return all resolved API routes with method, viewset, serializer, model, permissions.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_urls(),
            skill="django",
        ),
        ToolDefinition(
            name="get_django_project_map",
            description="Compact map of all Django models, viewsets, and API route chains in the project.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_project_slice(),
            skill="django",
        ),
        ToolDefinition(
            name="find_signal_receivers",
            description="Find all receivers connected to a Django signal.",
            input_schema={
                "type": "object",
                "properties": {
                    "signal": {"type": "string", "description": "Signal name, e.g. post_save"},
                },
                "required": ["signal"],
            },
            handler=lambda signal: skill.find_signal_receivers(signal),
            skill="django",
        ),
    ]

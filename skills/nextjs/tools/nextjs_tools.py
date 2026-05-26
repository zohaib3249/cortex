from core.mcp.tool_registry import ToolDefinition


def make_nextjs_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="get_route_tree",
            description="Return the Next.js App Router route tree inferred from app/ file paths.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.get_route_tree(),
            skill="nextjs",
        ),
        ToolDefinition(
            name="find_server_actions",
            description="List server actions ('use server') in the codebase.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Optional action name filter"},
                },
            },
            handler=lambda name=None: skill.find_server_actions(name),
            skill="nextjs",
        ),
        ToolDefinition(
            name="list_next_api_routes",
            description="List Next.js API route handlers under app/api or pages/api.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_api_routes(),
            skill="nextjs",
        ),
        ToolDefinition(
            name="trace_data_fetching",
            description="Trace fetch URLs and server actions related to a route path.",
            input_schema={
                "type": "object",
                "properties": {"route_path": {"type": "string"}},
                "required": ["route_path"],
            },
            handler=lambda route_path: skill.trace_data_fetching(route_path),
            skill="nextjs",
        ),
    ]

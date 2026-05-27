from core.mcp.tool_registry import ToolDefinition


def make_react_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="get_component_props",
            description="Return props, hooks, and state for a React component.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Component name"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.get_component_props(name),
            skill="react",
        ),
        ToolDefinition(
            name="trace_component_tree",
            description="Return the parent→child render tree for a component.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Root component name"},
                    "depth": {"type": "integer", "default": 3},
                },
                "required": ["name"],
            },
            handler=lambda name, depth=3: skill.trace_component_tree(name, depth),
            skill="react",
        ),
        ToolDefinition(
            name="find_api_calls",
            description=(
                "Find all fetch/axios/react-query API calls made from a React component or hook. "
                "Returns URL, method, library, and line number."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Component or hook name. Omit to list all API calls.",
                    },
                },
            },
            handler=lambda name=None: skill.find_api_calls(name) if name else skill.all_api_calls(),
            skill="react",
        ),
        ToolDefinition(
            name="list_react_components",
            description=(
                "List indexed React components with file, hooks used, and api_call count. "
                "Use limit to cap results (default 100)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "default": 100},
                    "with_api_calls": {
                        "type": "boolean",
                        "default": False,
                        "description": "Include api_calls list per component",
                    },
                },
            },
            handler=lambda limit=100, with_api_calls=False: skill.list_components(
                limit=limit, with_api_calls=with_api_calls
            ),
            skill="react",
        ),
    ]

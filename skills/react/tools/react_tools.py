from core.mcp.tool_registry import ToolDefinition


def make_react_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="get_component_props",
            description="Return the props interface for a React component.",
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
            description="Find all fetch/axios/API calls made from a React component or hook.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Component or hook name"},
                },
                "required": ["name"],
            },
            handler=lambda name: skill.find_api_calls(name),
            skill="react",
        ),
        ToolDefinition(
            name="list_react_components",
            description="Return all indexed React components.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_components(),
            skill="react",
        ),
    ]

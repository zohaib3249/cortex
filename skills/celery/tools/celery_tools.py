from core.mcp.tool_registry import ToolDefinition


def make_celery_tools(skill) -> list[ToolDefinition]:
    return [
        ToolDefinition(
            name="list_celery_tasks",
            description="List all indexed Celery tasks with queue and file location.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_tasks(),
            skill="celery",
        ),
        ToolDefinition(
            name="get_celery_task",
            description="Return metadata for a Celery task by function name.",
            input_schema={
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
            handler=lambda name: skill.get_task(name),
            skill="celery",
        ),
        ToolDefinition(
            name="find_tasks_by_queue",
            description="Find Celery tasks registered on a specific queue.",
            input_schema={
                "type": "object",
                "properties": {"queue": {"type": "string"}},
                "required": ["queue"],
            },
            handler=lambda queue: skill.find_tasks_by_queue(queue),
            skill="celery",
        ),
        ToolDefinition(
            name="list_celery_apps",
            description="List Celery app instances found in the codebase.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda: skill.list_celery_apps(),
            skill="celery",
        ),
    ]

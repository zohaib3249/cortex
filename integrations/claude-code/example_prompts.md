# Example prompts for Claude Code + Cortex

Add to your project `CLAUDE.md` or system instructions:

```
Before editing code, use Cortex MCP tools:
- find_symbol / get_file_metadata for exact definitions
- trace_symbol_calls or trace_request_flow (Django) for cross-file bugs
- find_dependencies before refactoring shared modules
Do not read entire files when Cortex returns structured metadata.
```

## Debugging an API error

```
Use trace_request_flow for "/api/users/activate/" and identify permission or serializer issues.
```

## Refactoring

```
find_symbol_usages for "UserService" and find_dependencies on services/user_service.py before changing it.
```

## Frontend + backend

```
find_api_calls from ComponentName, then trace_request_flow for each URL found.
```

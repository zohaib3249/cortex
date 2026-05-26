# Claude Code Integration

## Setup

1. Install Cortex: `pip install -e /path/to/cortex`
2. In your repo: `cortex init && cortex start`
3. Add to `~/.claude/mcp_config.json`:

```json
{
  "mcpServers": {
    "cortex": {
      "command": "cortex",
      "args": ["serve"],
      "transport": "stdio"
    }
  }
}
```

## Available Tools

### Core

| Tool | Description |
|------|-------------|
| `find_symbol` | Full metadata for a named symbol |
| `find_symbol_usages` | Every reference to a symbol |
| `get_file_metadata` | All classes, methods, imports in a file |
| `get_architecture_summary` | Repo-wide stats |
| `list_indexed_files` | All indexed file paths |
| `trace_symbol_calls` | Call graph from a symbol |
| `find_dependencies` | Imports and dependents for a file |
| `get_graph_neighbors` | Graph neighborhood for a node id |
| `search_codebase` | Search symbols and paths |

### Python (`cortex skills add python`)

`get_function_signature`, `find_type_usages`, `get_module_exports`, `find_decorated_symbols`

### Django (`cortex skills add django`)

`trace_request_flow`, `get_endpoint_payload`, `find_model_exposure`, `get_serializer_fields`, `get_model_fields`, `list_django_urls`, `find_signal_receivers`

### Celery / React / Next.js / TypeScript

Activate with `cortex skills add <name>` — see each skill’s `tools/` folder.

See [example_prompts.md](./example_prompts.md).

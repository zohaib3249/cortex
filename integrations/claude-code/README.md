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

| Tool | Description |
|------|-------------|
| `find_symbol` | Full metadata for a named symbol |
| `find_symbol_usages` | Every reference to a symbol |
| `get_file_metadata` | All classes, methods, imports in a file |
| `get_architecture_summary` | Repo-wide stats |
| `list_indexed_files` | All indexed file paths |
| `get_function_signature` | Python function/method signature |
| `find_type_usages` | Where a type is used |

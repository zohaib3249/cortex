# Cursor Integration

## Setup

1. Install Cortex in your environment: `pip install -e /path/to/cortex`
2. In your project: `cortex init && cortex start`
3. Open **Cursor Settings → MCP** and add a server:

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

Or copy from [mcp_config.json](./mcp_config.json).

4. Enable the Cortex MCP server for Agent mode in Cursor.

## Tips

- Run `cortex start` in the project you are editing so the index stays live.
- Use `cortex skills add django` (etc.) then `cortex restart` for framework tools.
- Dashboard: `cortex dashboard` → http://localhost:7070

# Cline Integration

## Setup

1. `pip install -e /path/to/cortex`
2. In your repo: `cortex init && cortex start`
3. In Cline MCP settings, add the server from [mcp_config.json](./mcp_config.json):

```json
{
  "mcpServers": {
    "cortex": {
      "command": "cortex",
      "args": ["serve"]
    }
  }
}
```

4. Ask Cline to use Cortex tools (`find_symbol`, `trace_request_flow`, etc.) before reading whole files.

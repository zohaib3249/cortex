# Cursor Integration

## Quick setup

```bash
pip install agentcortex
cd your-project
cortex init
cortex start          # in another terminal
cortex add cursor
```

This writes:

- `.cursor/mcp.json` — Cortex MCP (`cortex serve`)
- `.cursor/rules/cortex.mdc` — always-on rules (docstrings, when to use tools)

Reload MCP in **Cursor Settings → MCP**, then use **Agent** mode with Cortex enabled.

## Manual setup

See [mcp_config.json](./mcp_config.json) if you prefer to paste MCP config yourself.

## Commands

| Command | Description |
|---------|-------------|
| `cortex agents list` | Show installed agents in this repo |
| `cortex remove cursor` | Remove generated files |

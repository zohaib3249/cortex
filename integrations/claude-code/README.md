# Claude Code Integration

## Quick setup

```bash
pip install agentcortex
cd your-project
cortex init
cortex start
cortex add claude
```

This writes:

- `.mcp.json` — project-scoped MCP (team can commit)
- `.claude/rules/cortex.md` — coding + Cortex tool workflow
- `CLAUDE.md` — short pointer block (created or appended)

Restart Claude Code in this repo after install.

## Claude Code plugins (official path)

Anthropic also distributes extensions via **plugin marketplaces**:

```text
/plugin marketplace add owner/repo
/plugin install plugin-name@marketplace --scope project
```

A future Cortex **plugin** can bundle the same MCP + `skills/` as `/cortex:…` commands. Today `cortex add claude` uses the **standalone** layout (`.mcp.json` + rules), which matches [Claude Code memory docs](https://code.claude.com/docs/en/memory).

## MCP only (manual)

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

Or: `claude mcp add --transport stdio cortex -- cortex serve --scope project`

See [example_prompts.md](./example_prompts.md).

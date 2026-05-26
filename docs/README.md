# Cortex documentation

Start with the [project README](../README.md) (license, contributing, overview).

| Doc | Purpose |
|-----|---------|
| [getting-started.md](getting-started.md) | Install, init, start, connect Cursor / Claude |

**Where things live in the repo**

- Runtime data: `.cortex/` in your project (SQLite, graph, skill indexes) — not the old top-level `storage/` folder.
- Code: `core/`, `skills/`, `cortex/`
- Agent wiring: `cortex add cursor` / `cortex add claude` → `.cursor/` or `.claude/`

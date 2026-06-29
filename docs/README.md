# Cortex documentation

Start with the [project README](../README.md) (overview, install, license).

| Doc | Purpose |
|-----|---------|
| [getting-started.md](getting-started.md) | Install, init, connect Cursor / Claude, skills, clusters |
| [concurrency.md](concurrency.md) | SQLite + multi-process locking notes |
| [pypi-release.md](pypi-release.md) | Maintainer release flow |

**Where things live in the repo**

- Runtime data: `.cortex/` in each project (SQLite DB, Kùzu graph, skill blobs)
- Code: `core/`, `skills/`, `cortex/`
- Agent wiring: `cortex add cursor` / `cortex add claude` → `.cursor/` or `.claude/`

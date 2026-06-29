# Cortex

Semantic infrastructure for AI coding agents. Index a project once, serve it to Cursor / Claude Code over MCP, stop letting your agent re-grep the repo every turn.

**License:** [Personal use only — not for commercial use](LICENSE).

---

## Install

```bash
pip install agentcortex
```

Then in any project:

```bash
cortex init                  # write .cortex/cortex.toml + ignore
cortex add cursor            # or: cortex add claude
```

Open your editor. The MCP integration auto-spawns `cortex serve`, which brings up the live dashboard at **http://localhost:7070**. No background daemon required.

For headless / terminal-only use you can still run `cortex start` to keep the indexer alive without an editor.

---

## What's in the box

- **10 framework skills** — Django, Next.js, FastAPI, Flutter, React, TypeScript, Celery, Go, C#, Python
- **74 MCP tools** — find_symbol, find_symbol_usages, trace_symbol_calls, find_dependencies, search_codebase, get_code_issues, get_repo_overview, find_clusters, check_impact, get_pattern, plus every skill's framework-specific tools
- **Code graph** — calls, imports, contains, exposes, renders, inherits — across files and frameworks (URL → view → serializer → model for Django; route → page → component for Next.js; widget → state → API call for Flutter)
- **Hierarchical cluster engine** — project → app → feature, auto-seeded from execution roots (URLs, routes, tasks, server actions). Folder-style collapsible tree in the dashboard.
- **Redundancy engine** — `check_impact` + `get_pattern` MCP tools + a sharpened dedupe gate in the agent rules so the agent reuses your code instead of writing a second `*Service` next door.
- **Live dashboard** — file tree, graph explorer, Clusters tab (project → app → feature tree with framework filter chips), Feed (live indexing events), Logs, MCP tool runner.
- **Cross-platform** — macOS, Linux, Windows (native; `windows-curses` pulled in automatically).

All data is local under `.cortex/` in each repo (SQLite + Kùzu graph + skill blobs). Nothing leaves your machine.

---

## Common commands

| Command | Purpose |
|---|---|
| `cortex init` | Create `.cortex/cortex.toml` + `cortexignore` |
| `cortex add cursor` | Wire `.cursor/mcp.json` + agent rules |
| `cortex add claude` | Wire `.mcp.json` + `.claude/rules/` |
| `cortex status` | Daemon health, indexing progress, live counts |
| `cortex dashboard` | Open the web UI |
| `cortex skills add <name>` | Enable a skill (auto-syncs agent rules) |
| `cortex reindex` | Force a full rebuild |
| `cortex clusters rebuild` | Rebuild the project → app → feature tree |
| `cortex start` / `cortex stop` | Optional headless daemon (not needed when an editor's MCP is connected) |

---

## How it works (one paragraph)

`cortex init` writes a per-project config under `.cortex/`. `cortex add cursor` writes the MCP config to `.cursor/mcp.json` and per-skill agent rules to `.cursor/rules/`. When your editor connects, it spawns `cortex serve`. That process answers the MCP `initialize` handshake in under a second with the core tool set, then warms up in the background: skills load (each gets its own SQLite tables + graph enricher), the file watcher starts, and the cluster engine builds the project → app → feature tree off the populated graph. As you edit files, the watcher pushes incremental updates; the agent calls precise MCP tools (`find_symbol`, `trace_request_flow`, `find_clusters`, …) instead of grepping.

---

## Configuration

| Path | Purpose |
|---|---|
| `.cortex/cortex.toml` | Project name, port, active skills, ignore patterns, cluster options |
| `.cortex/cortexignore` | Extra ignore patterns (like `.gitignore`) |
| `.cortex/metadata.db` | SQLite — files, symbols, skill blobs, clusters |
| `.cortex/graph/` | Kùzu graph DB + snapshot |
| `.cursor/mcp.json` | Cursor's MCP entry — points at `cortex serve` |

---

## Develop from source

```bash
git clone https://github.com/zohaib3249/cortex.git
cd cortex
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
```

Then `cd` into any project and run `cortex init` / `cortex add cursor`. PRs welcome under the Personal Use License (see below).

---

## Contributing

By contributing you agree your work can be distributed under the [Personal Use License](LICENSE). Keep PRs small and focused. Manual sanity check before opening one:

```bash
pip install -e .
cortex init --force -y --name test --skills python
cortex skills add django
cortex agents sync
```

Good first areas: new or improved **skills** (`skills/<name>/`), **diagnostics** providers, **dashboard** UX, docs.

For commercial use (company, client work, SaaS, resale) contact the maintainers — not covered by the default license.

---

## License

Personal use only. See [LICENSE](LICENSE).

| Allowed | Not allowed without a commercial agreement |
|---|---|
| Personal projects and learning | Company / client products |
| Hobby apps you do not sell | SaaS or paid tools built on Cortex |
| Contributing to this repo | Redistributing as a commercial SDK |

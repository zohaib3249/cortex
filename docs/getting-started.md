# Getting started

## Install

```bash
pip install agentcortex
```

For development, install editable from source:

```bash
pip install -e /path/to/cortex
```

## In your project

```bash
cd your-repo
cortex init           # interactive: name, repo path, port, skills
cortex add cursor     # or: cortex add claude
```

Open your editor. The MCP integration auto-spawns `cortex serve`, which brings up the **live dashboard** at `http://localhost:7070` (or your configured port). No background daemon required.

For headless / terminal-only use you can still run a background indexer:

```bash
cortex start
```

Multi-process locking on the shared SQLite DB is documented in [concurrency.md](concurrency.md).

Non-interactive init:

```bash
cortex init -y --name my-app --port 7070 --repo-path . --skills python,django
```

All config + index data lives under `.cortex/` in each project (SQLite + Kùzu graph + skill blobs). Nothing leaves your machine.

## Connect your agent

```bash
cortex add cursor     # Cursor IDE
cortex add claude     # Claude Code
cortex agents list
```

Reload MCP in the agent (Cursor: Settings → MCP). Use **Agent mode** with Cortex enabled.

Agent rules in `.cursor/rules/cortex.mdc` (or `.claude/rules/cortex.md`) define a **discovery ladder** that's cheap on tokens:

| Step | MCP tool | Purpose |
|------|----------|---------|
| L0 | `get_repo_overview` | Stats, folder tree, graph sample — no code |
| L1 | `search_codebase` / `find_symbol` | Find files and symbols |
| L2 | `get_file_metadata` | Classes, methods, line ranges — no code |
| L3 | `get_code` | Source for one symbol or line range only |
| L4 | `find_symbol_usages` / `trace_symbol_calls` / `get_graph_neighbors` | Impact before cross-file edits |
| L5 | edit | Smallest correct diff |
| L6 | `get_code_issues` | Lint after changes |

Run `cortex agents sync` after upgrading Cortex to refresh the rules.

## Framework skills

10 skills ship by default — enable any subset:

```bash
cortex skills add python django react typescript nextjs flutter celery fastapi golang csharp
cortex restart       # if a daemon is running; not needed for MCP-only setups
```

Each skill adds **framework-specific MCP tools** (e.g. `list_django_urls`, `trace_request_flow`, `list_flutter_widgets`, `list_celery_tasks`) plus prompt rules. Once you've already run `cortex add cursor` (or `claude`), `cortex skills add` / `remove` automatically writes one rule file per skill under `.cursor/rules/` (or `.claude/rules/`).

## Skills vs agent rules

|   | **Agent rules** (`cortex add`) | **Skills** (`cortex skills add`) |
|---|--------------------------------|-----------------------------------|
| What | Markdown in `.cursor/rules/` or `.claude/rules/` | Python modules + MCP tools |
| When updated | `cortex add`, or auto on `cortex skills add/remove` if agent installed | Edit `.cortex/cortex.toml` + skills commands |
| Skill prompts | Copied as `.mdc`/`.md` rule files on sync | Not loaded by the daemon |
| Live tools | Listed in rules; invoked via MCP | Active after `cortex restart` |

## Clusters

Cortex automatically builds a **project → app → feature** cluster tree from execution roots (URLs, routes, tasks, widgets). View it in the **Clusters** tab of the dashboard, or query it via MCP:

```bash
cortex clusters rebuild     # force a full rebuild
cortex clusters list
```

## Interactive shell

Run `cortex` with no arguments to open a terminal session:

```text
cortex /absolute/path/to/current/dir>
```

- **Filesystem:** `ls`, `cd`, `pwd`, `cat`, `mkdir`, `rm`, `mv`, `cp`, `clear`, `!command`
- **Cortex:** `status`, `start`, `stop`, `reindex`, `find`, `usages`, `metadata`, `issues`, `dashboard`, …

## Useful commands

| Command | What |
|---------|------|
| `cortex` | Interactive shell |
| `cortex status` | Daemon health + indexing progress + live counts |
| `cortex dashboard` | Open http://localhost:7070 in the browser |
| `cortex reindex` | Full re-scan of the repo |
| `cortex clusters rebuild` | Rebuild the project → app → feature tree |
| `cortex project-context` | Token-sized project overview |
| `cortex remove cursor` | Undo `cortex add cursor` |

**Database locked?** Stop other Cortex processes first: `cortex stop`, disable Cortex MCP in Cursor, then reindex.

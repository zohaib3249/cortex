# Getting started

## Install

```bash
pip install -e /path/to/cortex   # or: pip install agentcortex  when published
```

## In your project

```bash
cd your-repo
cortex init           # interactive: name, repo path, port, skills
cortex add cursor     # or: cortex add claude
```

When Cursor or Claude **connects MCP**, Cortex runs `cortex serve`, which starts the **web dashboard** at `http://127.0.0.1:7070` (or your port in `.cortex/cortex.toml`) automatically.

Use **Operations** in the dashboard for live reindex logs (WebSocket), MCP tool forms with searchable file/node/symbol picks, and a whitelisted CLI runner. See [concurrency.md](concurrency.md) for SQLite locking when multiple processes run.

Optional — background file indexer (watches repo on save):

```bash
cortex start
```

Non-interactive init:

```bash
cortex init -y --name my-app --port 7070 --repo-path . --skills python,django
```

Config and index data live under **`.cortex/`** in each project (not a global file in the Cortex package).

## Connect your agent (pick one or both)

```bash
cortex add cursor     # Cursor IDE
cortex add claude     # Claude Code
cortex agents list
```

Then reload MCP in the agent (Cursor: Settings → MCP). Use **Agent** mode with Cortex enabled.

Agent rules in `.cursor/rules/cortex.mdc` define a **discovery ladder** (token-efficient):

| Step | MCP tool | Purpose |
|------|----------|---------|
| L0 | `get_repo_overview` | Stats, folder tree, graph sample — no code |
| L1 | `search_codebase` / `find_symbol` | Find files and symbols |
| L2 | `get_file_metadata` | Classes, methods, line ranges — no code |
| L3 | `get_code` | Source for one symbol or line range only |
| L4 | usages / graph / trace | Impact before cross-file edits |
| L6 | `get_code_issues` | Lint after changes |

Responses are compact JSON (no extra whitespace). See the full manual in `core/integrations/templates/AGENT_RULES.md`.

Run `cortex agents sync` after upgrading Cortex to refresh rules from `core/integrations/templates/AGENT_RULES.md`.

## Optional framework skills

```bash
cortex skills add python django react
cortex restart
```

Skills add **MCP tools** and index framework metadata (routes, models, etc.).

If you already ran `cortex add cursor` (or `claude`), **`cortex skills add` / `remove` automatically writes** one rule file per prompt under `.cursor/rules/` (or `.claude/rules/`), e.g. `cortex-skill-python-python_patterns.mdc`, with the **full** markdown from `skills/*/prompts/*.md`. The main `cortex.mdc` stays a short index. You still need **`cortex restart`** so the daemon loads the new MCP tools.

## Skills vs agent rules

| | **Agent rules** (`cortex add`) | **Skills** (`cortex skills add`) |
|--|-------------------------------|----------------------------------|
| What | Markdown in `.cursor/rules/` or `.claude/rules/` | Python modules + MCP tools |
| When rules update | `cortex add`, or auto on `cortex skills add`/`remove` if agent is installed | Edit `cortex.toml` + run skills commands |
| Skill `prompts/*.md` | Copied as separate `.mdc`/`.md` rule files on sync | Not loaded by the daemon |
| Live tools | Listed in rules; invoked via MCP | Active after `cortex restart` |

## Interactive shell

Run **`cortex`** with no arguments to open a full-screen terminal (same as `cortex shell`).

Prompt is always:

```text
cortex /absolute/path/to/current/dir>
```

- **Filesystem:** `ls`, `cd`, `pwd`, `cat`, `mkdir`, `rm`, `mv`, `cp`, `clear`, `!command`
- **Cortex:** `status`, `start`, `stop`, `reindex`, `find`, `usages`, `metadata`, `issues`, `dashboard`, …

Classic subcommands still work: `cortex start`, `cortex reindex`, etc.

## Useful commands

| Command | What |
|---------|------|
| `cortex` | Interactive shell |
| `cortex dashboard` | http://localhost:7070 |
| `.venv/bin/cortex reindex` | Full re-scan (use project venv) |

**Database locked?** Stop other Cortex processes first: `cortex stop`, disable Cortex MCP in Cursor, then reindex.
| `cortex project-context` | Token-sized project overview |
| `cortex remove cursor` | Undo `cortex add` files |

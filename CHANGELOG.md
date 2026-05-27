# Changelog

All notable changes to this project are documented here.

## [Unreleased]

_Nothing yet._

## [0.0.7] — 2026-05-27

### Added

- **Dashboard "Feed" tab** — full-screen, searchable view of every non-LOG event published on the bus (`FILE_CHANGED`, `SYMBOLS_UPDATED`, `GRAPH_UPDATED`, `REINDEX_DONE`, …). Toolbar filters: event-type dropdown (auto-populated as events arrive), free-text or `/regex/` search, pause/resume, clear. 2000-event client-side buffer. The compact sidebar Live Feed panel is removed in favor of this tab, so the left column is just the file tree.

### Fixed

- **File click in the tree now always (re-)scopes the graph** to that file. Previously clicking a file that was *already* selected (e.g. selected earlier via a node click) toggled it off and cleared the graph filter, so the user saw an empty view. The tree-click handler no longer toggles; explicit deselect still works via the context-label "×" and Esc.
- **`CelerySkill` import error on daemon start** — `skills/celery/skill.py` was importing a non-existent `TaskInfo` symbol from `task_parser.py`. The import was orphaned (unused below the line where it appeared) and is now removed; the celery skill loads cleanly again.

## [0.0.6] — 2026-05-27

### Added

- **Dashboard "Logs" and "Feed" tabs** — two new full-screen tabs in the header next to Dashboard/Operations.
  - **Logs**: `cortex start` and `cortex serve` stream Python logger output to the UI over the existing WebSocket. A new `BusLogHandler` publishes `LOG` events on the event bus; the tab has toolbar filters (minimum level, exact logger, free-text or `/regex/` search), pause/resume auto-scroll, line-wrap toggle, clear, reload-from-server, and a "shown / total" counter. A 500-entry ring buffer on the bus + new `/api/logs` endpoint backfills history when the dashboard reconnects. Logs are buffered client-side too (cap 2000) so toggling filters re-renders without losing history.
  - **Feed**: full-screen, searchable view of every non-LOG event published on the bus (`FILE_CHANGED`, `SYMBOLS_UPDATED`, `GRAPH_UPDATED`, `REINDEX_DONE`, etc.). Filters: event type dropdown (auto-populated as events arrive), free-text or `/regex/` search, pause, clear. 2000-event client-side buffer.
- **Removed sidebar Live Feed panel** — the small fixed-height `#feed` div is replaced by the dedicated Feed tab so the left column is just the file tree.
- **Dual-level logging in `cortex serve`** — stderr stays at WARNING (MCP runs over stdio and must stay clean) but the bus handler stays at INFO so the dashboard sees the full stream. `_setup_logging` gained an optional `bus_level` kwarg and is now idempotent (re-attaching cortex handlers replaces the previous pair instead of duplicating).
- **`cortex status` shows the dashboard URL** — prints `dashboard: http://localhost:<port>` as the first line when the daemon is reachable, including a warning if the live port differs from the configured one (port-fallback case). When the daemon isn't running, prints the URL it *would* listen on plus a hint to run `cortex start`. Probing now tries the configured port plus a couple of common fallbacks before giving up.

## [0.0.5] — 2026-05-27

### Added

- **`cortex serve` now runs the file watcher** alongside the MCP server, so the SQLite index stays in sync with the codebase even when only `serve` is running (no separate `cortex start` daemon needed). Previously a long-running editor MCP session would drift away from the real codebase on every edit.
- **Cortexignore is the single source of truth** — when `.cortex/cortexignore` exists and has any non-comment line, only those rules apply at runtime (`DEFAULT_IGNORE` and `[watcher] ignore` are no longer merged in). Removing a line now actually un-ignores that path (the previously-reported bug). Built-in hard guardrails (`.cortex/`, `.git/`) are kept regardless, so an empty file cannot corrupt the index.
- **Live cortexignore reload with diff-reindex** — editing the ignore file no longer requires a restart. The existing config-watch poller routes the change through new `FileWatcher.reload_with_diff()`, which snapshots `before = indexed files`, recompiles rules, computes `after = files matching new rules`, and dispatches `DELETED` for `before - after` + `CREATED` for `after - before`. Same path handles edits to `[watcher] ignore` in `cortex.toml`.
- **Consolidated cortexignore on init** — `cortex init` writes a single file containing `DEFAULT_IGNORE` + every active skill's `default_ignores` + `[watcher] ignore`, grouped by section with comment headers and deduped. New `Skill.default_ignores` class attribute populated for Flutter (build/, .dart_tool/, *.g.dart, …), Django (migrations/, staticfiles/, …), Next.js (.next/, .turbo/, .vercel/, …), React (build/, storybook-static/, …), TypeScript (*.d.ts, …), Go (vendor/, *.pb.go, …), C# (bin/, obj/, Migrations/, *.Designer.cs, …).
- **`--force-cortexignore` flag** for `cortex init` — overwrites an existing cortexignore without prompting. Without the flag, `init` asks before overwriting (default = No). `cortex serve` / `cortex start` never overwrite.
- **Dashboard graph scoping by tree click** — clicking a folder in the file tree filters the graph to nodes belonging to that folder (and its descendants); clicking a file scopes to just that file. Clicking the same folder/file again clears the scope. The scoped folder is highlighted blue in the tree, matching the existing file-selection style. File and folder scopes are mutually exclusive.

### Changed

- Removed duplicate `[watcher] ignore` lists in `core/templates/cortex.toml`, `core/config_paths.py:_default_template_text`, and `core/init_setup.py:render_cortex_toml`. All three now write `ignore = []` and defer to the consolidated cortexignore.
- `FileWatcher.apply_watcher_config` kept for cheap reload (TOML-only changes); new `reload_with_diff` does the heavy snapshot + dispatch work. Daemon `_reload_runtime_config` and `serve`'s `on_config_change` both call `reload_with_diff` so cortexignore edits trigger reindex in either run mode.

## [0.0.4] — 2026-05-27

### Added

- **`search` MCP tool** — deep cross-table search across classes, methods, functions, constants, imports, and files. Supports `kind`, `path_filter`, `language`, `base_class`, `decorator`, `has_arg`, `returns`, `is_async`, sort, and pagination. Complements `search_codebase` when precision filters or paginated results are needed.
- **`SymbolRepository.deep_search`** — backing implementation for the new `search` tool, with cross-section filter gating to prevent class/method filter leakage.
- **Agent workflow prompts** under `docs/workflows/` — copy-paste prompts for understanding a codebase, adding features, debugging, refactoring, code review, and full-stack tracing.
- **`CLAUDE.md` template** under `core/integrations/templates/` — condensed quick-reference rules installed for Claude Code users, with Tool Priority table that defers to the full `cortex.md` manual.
- **Tool Priority table** in `AGENT_RULES.md` template — enforces MCP-first behavior across all installed agents (Claude, Cursor, Cline, Continue).
- **Ready-to-paste prompts** in `integrations/claude-code/example_prompts.md` — expanded with placeholders for the most common agent tasks.
- **PyPI changelog wiring** — `[project.urls]` in `pyproject.toml` (Homepage, Repository, Changelog, Issues) and a Changelog bullet in `README.pypi.md`. PyPI now shows a sidebar link to this file.
- **GitHub Release notes from CHANGELOG** — `.github/workflows/release.yml` now extracts the matching `## [X.Y.Z]` section (or `[Unreleased]` fallback) and posts it as the release body, with a trailing "Full diff" compare link.
- **Compare links footer** in this CHANGELOG so each `## [x.y.z]` heading is a clickable diff URL.

### Fixed

- **`get_code_issues` builtin false positives** — `core/diagnostics/builtin_python.py` now seeds the global scope with every Python builtin plus common dunders (`__file__`, `__name__`, `TYPE_CHECKING`, etc.). Eliminates thousands of false "Undefined name 'str'/'bool'/'list'" errors that previously produced 80k+ token responses for a single file.
- **Lambda / comprehension / walrus scoping** in builtin diagnostics — lambda args, list/set/dict/generator comprehensions, and `:=` named expressions now create proper scopes so their locals are not flagged as undefined.
- **`find_decorated_symbols` missing classes** — `skills/python/tools/python_tools.py` now scans the `classes` table in addition to `methods`, so `@dataclass`, `@router.get`, `@pytest.mark.*` and other class-level decorators are returned. Matching is also case-insensitive and tolerant of missing decorator arrays.
- **MCP server resilience after `pip uninstall`** — `core/integrations/installer.py` now writes MCP configs that use `python -m cortex serve` instead of the entry-point `cortex` script, which disappears when the wheel is uninstalled.
- **Venv discovery for non-standard layouts** — new `_find_venv_python` helper searches root-level `.venv`/`venv` first, then one level deep (e.g. `ecom-be/.venv`) verifying that `cortex` is actually installed there. Uses `.absolute()` (not `.resolve()`) to preserve the venv symlink so `pyvenv.cfg` activates the right `site-packages`.
- **Dev-mode `PYTHONPATH` injection** — `_is_cortex_source_root` detects the Cortex development repo and only injects `PYTHONPATH` for that case, so user projects do not get a path pointing at the wrong directory.

### Changed

- `_mcp_stdio_config` accepts an optional `pythonpath` kwarg to conditionally extend the spawned env.
- Cross-section filter gating in `deep_search`: `is_async` / `has_arg` / `returns` skip classes; `base_class` skips methods/functions; decorator/files sections respect method-only and class-only filters.

## [0.0.3] — 2026-05-26

- Interactive curses-based checkbox picker for `cortex init` skill selection.

## [0.0.2] — earlier

- Project renamed from `cortex-ai` to `agentcortex`.
- README and metadata cleanup.

## [0.0.1] — initial

- First public release on PyPI.

<!-- Compare links — GitHub renders the `## [x.y.z]` headings as links to these diff URLs -->
[Unreleased]: https://github.com/zohaib3249/cortex/compare/v0.0.7...HEAD
[0.0.7]: https://github.com/zohaib3249/cortex/compare/v0.0.6...v0.0.7
[0.0.6]: https://github.com/zohaib3249/cortex/compare/v0.0.5...v0.0.6
[0.0.5]: https://github.com/zohaib3249/cortex/compare/v0.0.4...v0.0.5
[0.0.4]: https://github.com/zohaib3249/cortex/compare/v0.0.3...v0.0.4
[0.0.3]: https://github.com/zohaib3249/cortex/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/zohaib3249/cortex/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/zohaib3249/cortex/releases/tag/v0.0.1

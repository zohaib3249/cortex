# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### Added

- **`search` MCP tool** — deep cross-table search across classes, methods, functions, constants, imports, and files. Supports `kind`, `path_filter`, `language`, `base_class`, `decorator`, `has_arg`, `returns`, `is_async`, sort, and pagination. Complements `search_codebase` when precision filters or paginated results are needed.
- **`SymbolRepository.deep_search`** — backing implementation for the new `search` tool, with cross-section filter gating to prevent class/method filter leakage.
- **Agent workflow prompts** under `docs/workflows/` — copy-paste prompts for understanding a codebase, adding features, debugging, refactoring, code review, and full-stack tracing.
- **`CLAUDE.md` template** under `core/integrations/templates/` — condensed quick-reference rules installed for Claude Code users, with Tool Priority table that defers to the full `cortex.md` manual.
- **Tool Priority table** in `AGENT_RULES.md` template — enforces MCP-first behavior across all installed agents (Claude, Cursor, Cline, Continue).
- **Ready-to-paste prompts** in `integrations/claude-code/example_prompts.md` — expanded with placeholders for the most common agent tasks.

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
[Unreleased]: https://github.com/zohaib3249/cortex/compare/v0.0.3...HEAD
[0.0.3]: https://github.com/zohaib3249/cortex/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/zohaib3249/cortex/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/zohaib3249/cortex/releases/tag/v0.0.1

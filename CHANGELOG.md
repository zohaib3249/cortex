# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### Added — Deeper Django / Celery / Flutter parsing

Three skill parsers had meaningful gaps that left common-but-important code invisible to the index. Each is now broader:

**Django model parser** (`skills/django/parser/model_parser.py`)
- **Auto-detects project base classes** — recognition is no longer limited to a hard-coded whitelist (`Model`, `AbstractModel`, …). A class is treated as a model when its base ends in `Model` / `Base` / `Abstract` / `Mixin`, OR it has an inner `class Meta`, OR it defines a `models.XxxField(...)`. Picks up project bases like `BaseModel`, `SoftDeleteModel`, `TenantModel`, etc. without configuration.
- **Methods** are extracted (`__str__`, `save`, `clean`, `@property`, `@cached_property`, `@classmethod`, `@staticmethod`, async methods) with decorators preserved.
- **Custom managers** captured: `objects = SoftDeleteManager()`, `objects = MyManager.from_queryset(...)`, `.as_manager()` — each becomes a `ModelManager` entry.
- **Meta options** are promoted to top-level fields: `is_abstract`, `is_proxy`, `db_table` so downstream consumers don't have to dig into the raw dict.
- **`to_model`** in relationships now handles string app refs (`'products.Product'`), `'self'`, `settings.AUTH_USER_MODEL`, and arbitrary expressions via `ast.unparse`.
- Verified: 128 ecom models (up from constant-bound count), 154 methods (14 properties), 3 custom managers, 4 abstract bases.

**Celery task parser** (`skills/celery/parser/task_parser.py`)
- **Structured retry policy**: `max_retries`, `default_retry_delay`, `retry_backoff`, `retry_backoff_max`, `retry_jitter`, `autoretry_for` (comma-joined exception class names). Surfaced as a nested `retry_policy` dict on every task.
- **Time / rate limits, ACKs, priority, canonical name**: `time_limit`, `soft_time_limit`, `rate_limit`, `acks_late`, `priority`, `canonical_name` (the Celery `name=` kwarg / registry key).
- **Celery app instantiation** parsed: `app = Celery('proj', broker=…, backend=…)` becomes a structured `CeleryApp` entry; the old `list[str]` of var names is preserved through a back-compat shim.
- **Beat schedules** extracted from both shapes: `app.conf.beat_schedule = {…}` dict literals and `sender.add_periodic_task(…)` calls inside `@app.on_after_configure.connect` / `@app.on_after_finalize.connect` handlers.
- `CelerySkill` gained a new `list_schedules()` method exposing beat entries to MCP tools.
- Verified: 27 ecom tasks parsed including `index_product` with `retry_policy.max=3, default_retry_delay=30, queue='search', bind=True` correctly captured.

**Flutter / Dart parser** (`skills/flutter/parser/dart_parser.py`)
- **`export 'foo.dart' show X hide Y;`** parsed into a `DartExport` list; legacy `exports: list[str]` kept for back-compat.
- **Riverpod top-level providers** detected: `final fooProvider = Provider/StateProvider/StateNotifierProvider/ChangeNotifierProvider/FutureProvider/StreamProvider/NotifierProvider/AsyncNotifierProvider<...>(...)`. Captures `kind`, generic type-args, `autoDispose` and `family` modifiers, and source line.
- **`mixin X on Y, Z implements W` and `extension X on Y`** declarations parsed as first-class entries with their method lists.
- **Enhanced enums** (`enum Foo implements Bar { a(1), b('x'); … }`) parsed into `DartEnumDecl` with `DartEnumValue` entries (name + constructor args).
- **Widget tree** for every widget class: `build()` body scanned for child-widget references (`WidgetName(`) with a curated non-widget exclusion list (`Future`, `List`, `Color`, `EdgeInsets`, etc.). Stored as `child_widgets: list[str]` on each `DartClass`.
- **`FlutterGraphEnricher`** emits a `RENDERS` edge per child-widget reference, so the dashboard graph and `get_graph_neighbors` MCP queries show widget composition.
- Verified on DarziApp: 64 files, 171 widgets, 26 routes, 8 providers, 8 enhanced enums, 205 widget classes (179 with child trees, 1179 total child references). Graph: 1242 nodes / 2600 edges (up from 892 / 1048).

### Added — Passive `cortex serve` when a daemon already owns the repo

Eliminates the root cause of `database is locked` errors instead of just absorbing them. When `cortex serve` (typically Cursor MCP) starts and detects an existing `cortex start` daemon for the same repo, it now goes **passive**: skills load into memory for MCP query handlers, but every writer path is disabled (no watcher subscription, no cluster engine, no graph replay, no skill-blob writes, no legacy-JSON purge).

- **`LoaderCore` gained a `passive` flag** which each skill's `register()` checks. When set, the skill skips `get_registry().register(...)` (no dispatcher subscription), `enricher = ...` (no graph writes), and `_replay_persisted_to_graph()` (daemon already did it). State is still loaded from `skill_blob` so MCP tool handlers can answer queries normally.
- **`cortex serve` daemon detection** is PID-file driven (authoritative). It finds the daemon's actual listening port via `port_for_pid()` even when the daemon has fallen back to a non-preferred port, then verifies identity via `/api/status.repo_path`.
- **Watcher + cluster engine startup are gated** behind `not passive_mode` in the warmup pipeline.
- Verified on DarziApp with a running `cortex start`: a fresh `cortex serve` logs `daemon (PID …) already owns DarziApp on :7071 — running passive (MCP only, no watcher / cluster engine / skill writers)` and serves 32 MCP tools including `list_flutter_widgets` against the shared SQLite without any DB-locked errors.

Patched skills: flutter, django, nextjs, celery, react, fastapi, csharp, golang, typescript, python.

### Fixed — Multi-process SQLite contention + TypeScript delete crash

- **`sqlite3.OperationalError: database is locked` was bubbling out** to indexer and cluster-worker logs whenever the user ran `cortex start` (standalone daemon) AND `cortex serve` (Cursor MCP) AND a manual reindex against the same project — three writers contending on the same SQLite file. `PRAGMA busy_timeout=60_000` covers normal cases, but watcher dispatch + cluster rebuilds at the same time exhaust it. `SqliteAdapter.execute / executemany / commit` now wrap each call in a small exponential-backoff loop (up to 6 retries, capped at 2s each) so transient cross-process contention is absorbed instead of surfaced as an error. Combined with passive-mode `cortex serve` above, this is now a defence-in-depth backstop rather than the primary fix.
- **TypeScript watcher crashed with `UnboundLocalError: cannot access local variable 'path'`** on every file delete because `path = Path(event.path)` was assigned AFTER the `event.type == DELETED` branch that already referenced `path`. The local is now bound before the branching.

### Added — Flutter graph enricher

Flutter projects had empty dashboards even after a successful reindex because the parser produced rich skill state but never pushed any node into the core graph. Result: 17 graph nodes (only Python `flutter_lldb_helper.py`'s functions), 0 widget clusters, no dashboard graph panel.

- **`FlutterGraphEnricher`** (`skills/flutter/enrichers/flutter_graph_enricher.py`) emits per file: a `FILE` node, a `COMPONENT` node per Dart class (with kind/is_widget/is_freezed metadata), a `METHOD` node per declared method, `INHERITS` edges to bases/mixins/implements, a `URL` node per route, and a `RENDERS` edge from each route to its widget. Mirrors the Django/Next.js enricher pattern.
- **`FlutterSkill.register()`** now wires the enricher when `core._graph_engine` is available and immediately calls `_replay_persisted_to_graph()` so a plain daemon restart (no full reindex) still hydrates the graph from `skill_blob`.
- **`FlutterSkill.index_file()`** now calls `enricher.enrich_file()` after parsing so live edits keep the graph in sync without a reindex.
- **`cortex reindex`** persists the graph snapshot a second time *after* the skill watcher pass. Before this fix, `run_parallel_reindex` saved the snapshot at the end of the core indexer pass (17 nodes for a Flutter repo) and the skill enrichers (875 more nodes) ran later with no save — so daemon restart found an effectively empty snapshot.

Verified on DarziApp: graph went from 17 nodes / 15 edges → **892 nodes / 1048 edges** (1 module + 45 files + 209 components + 601 methods + 20 URLs + 16 fns). Cluster engine then builds **202 feature clusters** off those URL/COMPONENT nodes.

### Fixed — Flutter/Dart parser correctness

The regex-based Dart parser had several long-standing bugs that surfaced once Flutter projects started indexing properly. Verified on the DarziApp project (46 files, 210 classes):

- **GoRoute widget extraction** captured the literal token `const` instead of the widget name from `builder: (_, __) => const HomeScreen()`. Now anchors on `GoRoute(`, balances parens to find the end, strips nested child routes (`ShellRoute { routes: [GoRoute(...), ...] }`), and skips an optional `const` keyword before the widget identifier.
- **`material_app` detection** only matched the literal `MaterialApp(` and `CupertinoApp(`. Apps using the common `MaterialApp.router(...)` constructor were flagged `material_app=False`. Now matches `(?:Material|Cupertino)App\s*(?:\.\w+)?\s*\(`.
- **`_classify_class`** only recognized the literal `StatelessWidget` / `StatefulWidget` names, so Riverpod's `ConsumerWidget` / `ConsumerStatefulWidget` and flutter_hooks' `HookWidget` / `HookConsumerWidget` were classified as the generic `widget`. Added a proper allowlist for both variants plus a new `state` kind for `State<T>` / `ConsumerState<T>` classes.
- **`_parse_top_level_fns`** counted class methods (like `build()`) as top-level functions because it didn't bracket out class/enum/mixin bodies. Now precomputes the brace-balanced range of every class/enum/mixin and skips matches inside them. The regex anchor was also tightened so indented `return Foo(...) {` expressions (common inside Riverpod `Provider<T>((ref) { return Foo(...); })`) no longer slip through.
- **`_parse_methods`** picked up method calls inside method bodies as if they were declarations (e.g. `getApplicationDocumentsDirectory()` after `await`). Now rejects matches preceded by call-like tokens (`(`, `,`, `=`, `>`, `.`, `?`).
- **`fromJson` / `toJson` detection** only matched plain methods, missing the common `factory X.fromJson(...)` pattern. Now scans the class body directly for both shapes and promotes a plain `class X { ... fromJson ... toJson ... }` to `kind='model'`.

### Fixed — Framework-only languages (Flutter, Go, C#) now indexable

Reindex and the watcher silently dropped every `.dart` / `.go` / `.cs` file even when the matching skill was enabled, so the dashboard and `files` count stayed at 1 on Flutter projects. Three layered gates were filtering these files:

- **`core/watcher/ignore_rules.py`** — `WATCHED_EXTENSIONS` was hard-coded to Python/JS/TS. Added `IgnoreRules(..., active_skills=[...])` that unions per-skill extensions (`flutter→.dart+pubspec.yaml`, `golang→.go+go.mod`, `csharp→.cs+.csproj`) into the watched set. Wired through every callsite (`cortex reindex`, `cortex explain`, `FileWatcher`, daemon, HTTP reindex service).
- **`cortex/cli.py reindex` + `core/http/reindex_service.py`** — `if language_for(p) is not None` filtered the scanner output to core-known languages only. Now also accepts files matching any active skill's `file_patterns`. Also flipped `--with-skills` default to **on** because framework-only projects yield an empty index without it.
- **`core/indexing/reindex_runner.py`** — `result is None` (core parser doesn't know the language) used to be counted as an error AND skip the `files` table upsert. Now skill-claimed files are registered in `files` with a guessed language label so the dashboard, graph, and `cortex status` count them. Skill watchers still own the rich state in the watcher pass that follows.

Verified on a Flutter project (DarziApp): 49 files in DB (48 dart + 1 python), Flutter skill populates 45 files / 202 classes / 20 routes.

### Fixed — Windows compatibility

- **`import curses` no longer crashes the whole CLI on Windows.** `core/init_setup.py` now guards the import with a try/except and falls back to a plain numbered picker (`ENTER=all / none / 1,3,5`) when curses isn't available. `windows-curses>=2.3` is also declared as a `sys_platform == 'win32'` dependency in `pyproject.toml`, so the curses path works on Windows once the package is installed.
- **MCP `serve_stdio` no longer raises `NotImplementedError` on Windows.** `loop.connect_read_pipe(sys.stdin)` is Unix-only on the default ProactorEventLoop. Replaced with `loop.run_in_executor(None, sys.stdin.readline)` — a worker thread blocks on stdin, freeing the event loop for everything else. Works identically on macOS / Linux (verified: 1.57s to MCP initialize on ecom).
- **`ShutdownHandler.install_signal_handlers` no longer raises `NotImplementedError` on Windows.** `loop.add_signal_handler` isn't supported on either Windows event loop; the handler now falls back to `signal.signal()` with a `call_soon_threadsafe` dispatch into the loop.
- **`cortex shell` `start` action detaches the daemon properly on Windows.** Previously `start_new_session=True` was silently ignored on Windows; the spawned daemon stayed bound to the shell's console and died when the shell closed. Now branches on `sys.platform`: `start_new_session=True` on POSIX, `creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` on Windows. The latter is also required for `cortex stop` to be able to deliver `CTRL_BREAK_EVENT`.

## [1.0.2] — 2026-05-28

### Fixed

- **Django `chain_builder` crashed in three more places** when fed restored-from-SQLite (dict-shaped) data: `_routes_for_viewset` (`a.methods`), `_resolve_include` (`child.view_name`, `router.viewset`, `router.prefix`), `_pattern_chain` (`pattern.view_name`), `_viewset_payload` (`vs.serializer_class`, `ser.model`, etc.), `build_api_chains` (`config.patterns`, `av.http_methods`, `fv.methods`), and `_index_configs_by_module` (`cfg.file`). All call sites now use the `_get` helper so dataclass and dict shapes work the same. Verified by replaying the live ecom skill blob — 394 chains built without error.

## [1.0.1] — 2026-05-28

### Added — Instant MCP startup + readiness reporting

- **`cortex serve` answers MCP `initialize` in under 1 second** even on large repos. Previously skill loading + graph hydration ran sequentially before `serve_stdio()` was called, so MCP clients (Cursor, Claude Code) hit their 30 s `initialize` timeout on first connection to projects with many skills.
- **Background warmup pipeline** in `cortex serve` — HTTP server binds first (so `cortex status` works), then skills load, then watcher starts, then cluster engine kicks off. Each step runs while MCP is already serving stdio.
- **`SkillLoader._load_skill` runs `skill.register()` in `asyncio.to_thread`** — every skill's `register` is synchronous CPU + I/O (graph hydration, AST parsing, SQLite reads). Without offloading, even an `asyncio.create_task` warmup would starve the event loop because there were no `await` points inside `register()`.
- **`McpServer.attach_skill_tools()` + `notify_tools_changed()`** — skill tools attach to the live registry once warmup finishes; a `notifications/tools/list_changed` push tells the MCP client to refresh its tool list. Core + cluster + redundancy tools (21 tools) are available from the first `tools/list` call; skill-specific tools (Django, Next.js, React, …) appear seconds later.
- **`/api/status` exposes a `readiness` block** — `stage` ∈ `starting | http_ready | skills_loading | ready`, plus `skills_loaded / skills_total` counters and a human message. `cortex status` renders `◐ cortexd warming up — loading skills 4/10` while the daemon is alive but not fully ready, instead of the misleading "not running".

### Fixed

- **Django `chain_builder._viewset_payload` crashed with `'dict' object has no attribute 'name'`** when models/serializers were restored from SQLite (skill index persisted as JSON blobs). The watcher's `_process_existing_files` initial sweep tripped this on every cold start. Field access in chain_builder is now tolerant of both dataclass and dict shapes via small `_field_dict / _model_field_dict / _relation_dict` helpers.

## [1.0.0] — 2026-05-28

### Added — Hierarchical clusters

- **Schema v3** (`core/storage/schema/v3_hierarchy_and_skills.sql`) — `clusters` gains `parent_id` / `level` / `kind`; idempotent migration applied on next startup via numbered migration runner. Existing v2 rows default `level='feature'` so prior installs upgrade cleanly.
- **Three-level tree: project → app → feature** — every project now has exactly one root cluster (`level='project'`), one cluster per detected app, and feature clusters parented to their owning app. Best-effort: features whose entry-point file doesn't match any app fall through to the project root rather than disappearing.
- **`HierarchyBuilder`** (`core/clusters/hierarchy_builder.py`) runs at the end of every `rebuild_all()` inside the same batch envelope as the cluster sweep. App paths come from either `[clusters] apps = [...]` globs in `cortex.toml` (override) OR from each loaded skill's `Skill.discover_apps()` (default). Apps that the watcher would ignore (`archive/`, `.venv/`, `node_modules/`, …) are filtered out before becoming clusters.
- **`Skill.get_cluster_seeders(storage, graph)`** + **`Skill.discover_apps()`** hooks on the `Skill` ABC so framework knowledge stays in the skills directory. Core never imports framework-specific clusterers — Django contributes `ViewsetClusterer`, `ApiViewClusterer`, `ModelUsageClusterer`; Celery contributes `TaskClusterer`.
- **`GET /api/clusters/tree`** — server assembles the full hierarchy into nested children arrays in one SQL pull via the new `ClusterRepository.all_for_tree()`. The route is registered *before* `/api/clusters/{cluster_id}` so FastAPI matches the literal path instead of parsing `"tree"` as an int.
- **`ClusterRepository.set_parent(cluster_id, parent_id)`** for cheap reparent UPDATEs and `all_for_tree()` for one-shot tree fetches.

### Added — Per-skill SQLite tables (no more JSON files)

- **27 new per-skill tables** replace the old `.cortex/skill_index/*.json` files: `django_models`, `django_serializers`, `django_viewsets`, `django_url_configs`, `django_api_chains`, `django_signals`, `nextjs_routes`, `nextjs_api_routes`, `nextjs_server_actions`, `nextjs_files`, `react_components`, `typescript_files`, `celery_tasks`, `celery_apps`, FastAPI / Flutter / Go / C# table sets, plus a `skill_blob` fallback for skills not yet migrated to structured writes.
- **`SkillIndexStore` is now SQLite-backed** (`core/storage/skill_index.py`) with the same `save / load / load_all / merge_file / remove_file` surface as before. Django and Next.js paths dual-write to their structured tables for cross-table SQL queries.
- **Legacy `.cortex/skill_index/*.json` is purged on daemon boot** (`core/daemon/daemon.py` and `cortex serve`) via `purge_legacy_json()` — files are deleted and the empty directory is cleaned up. Skills get their state back from the new SQLite tables.

### Added — Dashboard hierarchical view

- **Clusters tab is now a folder-style collapsible tree** (project → app → feature). The old flat list and the Tree/List toggle are gone — there is one view: hierarchical, with ▸/▾ carets, nested indent, and click-anywhere-on-a-parent-row to expand/collapse.
- **Expand all / Collapse all toolbar buttons** — one click opens or closes every parent in the tree.
- **Dynamic framework filter chips** — populated from the frameworks actually present in the loaded tree (e.g. `django`, `nextjs`, `react`, `celery`, `python`); compose with the existing type chips (`All / Execution / Pattern / Change`) and the free-text search box.
- **First-paint default** — every app starts collapsed so the dashboard opens with the app list, not 600+ inlined features. User toggles persist across live `CLUSTER_UPDATED` reloads.

### Fixed

- **`rebuild_all()` was wiping freshly-written rows** — multiple clusterers can share a `cluster_type` (e.g. Django's viewset / apiview / model-usage and Celery's task all emit `'execution'`), so calling `delete_all_of_type` *per clusterer* erased each prior clusterer's output. Fixed by wiping each TYPE exactly once before any clusterer of that type runs.
- **`rebuild_for_file()` was destroying the hierarchy on every watched edit** — the partial-update path constructed a fresh `Cluster` dataclass (default `parent_id=None, level='feature', kind=None`) and `repo.upsert()` wrote those defaults back, so every save-to-disk silently un-parented the touched feature cluster. Now the rebuilt cluster carries `parent_id` / `level` / `kind` from the prior row.

### Changed

- **`core/dashboard/clusters.js`** — rewritten around `state.tree` (single source of truth) instead of `state.clusters` (flat list). The flat-list code path, `state.view`, and the View toggle chip group were removed.
- **`/api/clusters/tree` empty case** — returns `{"tree": null, "orphans": []}` when no rows exist; the dashboard surfaces the existing empty-state with the ⟳ rebuild button.

## [0.0.9] — 2026-05-28

### Added

- **`cortex serve` now runs the cluster engine** (worker + orchestrator + bus consumer + initial sweep), not just `cortex start`. Editors that spawn `cortex serve` for MCP (Cursor, Claude Code, …) now populate clusters automatically. Without this, hitting `POST /api/clusters/rebuild` returned `{"error": "cluster engine not running"}` — which is exactly what users saw on projects that only had `cortex serve` running.
- **`cortex clusters` CLI subgroup** with four commands:
  - `cortex clusters rebuild` — force a full rebuild for this project.
  - `cortex clusters list [--type=…] [--limit=N]` — table view of clusters with member counts and cohesion.
  - `cortex clusters info <id>` — full member list (role, symbol, file) for one cluster.
  - `cortex clusters analyze-git [--since=Nd]` — one-shot co-change clustering from git history (requires `[clusters] change = true`).

### Changed

- **`cortex clusters` commands run in-process** against the project's SQLite + graph snapshot. They do NOT call the HTTP endpoint — the CLI already lives in the same Python process as the orchestrator; round-tripping through `localhost:7070` would add latency and a needless failure mode (CLI broken if daemon down). The HTTP endpoints exist for the dashboard's rebuild button, which has no in-process option. Both paths share the same `ClusterOrchestrator.rebuild_all()` underneath.

## [0.0.8] — 2026-05-28

### Added — Cluster Engine

- **Execution clusters** — Cortex now groups related symbols into named feature clusters (`POST /api/users/`, `serve (cli)`, `install_agent`, …) so agents can pull the whole story of a feature in one MCP call instead of stitching together 5–10 `find_symbol` / `find_symbol_usages` calls. Three seed sources covered:
  - URL / COMPONENT nodes (web apps — Django, Next.js, FastAPI).
  - **Decorator-driven** entry points read from the methods table: `@click.command`, `@shared_task` / `@app.task`, `@receiver`, Flask `app.route`, FastAPI `router.*`, pytest `@hookimpl`. Each yields a labelled seed like `"serve (cli)"`.
  - **Orphan roots** — exec nodes with no incoming `calls` edge (the natural roots of the call graph). Capped at 200 to bound noise.
- **Pattern clusters** (opt-in via `[clusters] pattern = true`) — one cluster per (pattern × framework) using the same `patterns.json` manifest that powers `get_pattern`. Reuses the existing `SymbolRepository.deep_search` filters; no new analysis layer.
- **Change clusters** (opt-in via `[clusters] change = true` AND `cortex clusters analyze-git`) — git co-change grouping via streaming `git log` with union-find on edges above a co-change threshold. Strictly opt-in; never runs from the watcher event loop.
- **`[clusters]` config section** in `cortex.toml` — `enabled = true` by default; `execution = true`, `pattern = false`, `change = false`. Per-clusterer toggles + `git_history_days` knob.
- **Single-worker pipeline** — `ClusterWorker` consumes `SYMBOLS_UPDATED` / `REINDEX_DONE` events via a private `asyncio.Queue(maxsize=500)` with 2-second per-file debounce, offloads CPU work to a dedicated `ThreadPoolExecutor(max_workers=1)`. Cluster rebuilds never block the watcher hot path.
- **`CLUSTERS_REBUILT` + `CLUSTER_UPDATED` events** on the existing bus, per-cluster rate-limited to 1 publish per 5 s so the dashboard's 100-slot subscriber queue stays safe.
- **2-member-minimum filter** in the orchestrator — single-symbol "clusters" (e.g. an interface stub with no callers) don't pollute the cluster store.

### Added — Cluster query surface

- **3 new MCP tools**: `find_clusters(type?, framework?, member_contains?, limit=20)`, `get_cluster(id)`, `get_cluster_members(id, role?)`. Empty installs return `[]` gracefully.
- **`get_related_clusters(symbol, limit=20)`** — clusters containing the symbol + clusters sharing members with them. Two-stage SQL on `cluster_members`; no graph traversal.
- **4 new HTTP endpoints**: `GET /api/clusters`, `GET /api/clusters/{id}`, `GET /api/clusters/{id}/graph` (mini-graph restricted to cluster members), `POST /api/clusters/rebuild` (dashboard rebuild button).
- **Dashboard Clusters tab** — new top-level tab next to Dashboard / Feed / Logs / Operations. Three-pane layout: filter chips (`All / Execution / Pattern / Change`) + free-text search + ⟳ rebuild button on the left; selected cluster's header + member table on the right. Live updates: subscribes to `CLUSTERS_REBUILT` / `CLUSTER_UPDATED` over the WebSocket, pulses affected rows.

### Added — Redundancy Engine

- **`check_impact(symbol, file?, depth=3)`** MCP tool — composes `find_symbol_usages` + `trace_symbol_calls` + `find_dependencies` + `get_graph_neighbors` into one trimmed payload (`{symbol, signature, direct_callers, indirect_callers, imports_from, imported_by, graph_neighbors, risk_level}`) capped at 30 rows per list. Replaces 4 round-trips with 1; ~500 tokens vs ~2000.
- **`get_pattern(pattern_name)`** MCP tool — reads `core/clusters/patterns.json` (5 patterns: `viewset_layer`, `service_layer`, `celery_task`, `next_app_route`, `dependency_injection`) and pulls **3 real examples from the live codebase** via existing `deep_search`. Tells the agent "here's how `*Service` is structured in *this* repo", not training-data patterns.
- **`[redundancy] enabled = true`** in `cortex.toml` by default. Flag exists as emergency-disable; flipping it false unregisters both tools.
- **Sharpened agent-rules templates** (`core/integrations/templates/AGENT_RULES.md`, `CLAUDE.md`) — the dedupe gate now has explicit `STOP if match` rules, a worked example walking through `find_clusters → find_symbol → check_impact → get_pattern`, and an expanded "what counts as redundant" list (second `*Service` / `*Manager` / `utils.py`, etc.).

### Added — Schema + storage

- **`clusters` + `cluster_members` SQLite tables** with indexes on type, entry_point, file, symbol. Migration runner bumps `schema_version` 1→2 on existing installs; fresh installs apply both schemas in one shot.
- **`core/storage/schema/migrations.py`** — idempotent, numbered migration steps. Re-running on an already-current DB is a cheap version check + no-op.
- **`ClusterRepository`** mirrors `SymbolRepository`'s shape exactly: raw SQL via `_db.execute`, `begin_batch()` / `end_batch()` for bulk writes, plain dataclasses (`Cluster`, `ClusterMember` in `core/clusters/cluster_models.py`) as return shapes — NOT ORM models. Codebase storage style stays consistent (invariant #7 in the plan).

### Fixed — multi-project port handling

- **`cortex serve` now spawns its own dashboard** even when another cortex daemon owns the preferred port. Previously `resolve_listen_port` returned `cortex_running` for *any* cortex on the preferred port, including another project's daemon — so `cortex serve` skipped HTTP startup entirely and the user never saw their dashboard. Now identity-checks `repo_path` and falls back to a free port on mismatch.
- **Port writeback to `cortex.toml`** — when either `cortex start` or `cortex serve --with-http` has to fall back to a non-configured port, the daemon writes the actual bound port back into THIS project's `cortex.toml [daemon] port`. Subsequent `cortex status` reads the toml and trusts it — no more port probing, lsof, or PID gymnastics.
- **`cortex status` rewritten** to trust the toml + verify identity via `/api/status.repo_path` matching `cfg.repo_path`. New outcomes: (a) running for our repo → full report, (b) port in use by another cortex project → names the foreign project and suggests `cortex start`, (c) not running → tells the user where the dashboard would be.
- **`cortex status` shows inactive available skills** in a second table below the active-skills table, with `cortex skills add <name>` hint.
- **`HttpServer.__init__` regression fix** — Phase-2 work had accidentally moved `self._app` / `self._server` initialization into `set_cluster_orchestrator()`, which `cortex serve` never calls. Result: `AttributeError` on `run()` / `stop()` during serve. Moved the three lines back to `__init__`.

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
[Unreleased]: https://github.com/zohaib3249/cortex/compare/v1.0.2...HEAD
[1.0.2]: https://github.com/zohaib3249/cortex/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/zohaib3249/cortex/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/zohaib3249/cortex/compare/v0.0.9...v1.0.0
[0.0.9]: https://github.com/zohaib3249/cortex/compare/v0.0.8...v0.0.9
[0.0.8]: https://github.com/zohaib3249/cortex/compare/v0.0.7...v0.0.8
[0.0.7]: https://github.com/zohaib3249/cortex/compare/v0.0.6...v0.0.7
[0.0.6]: https://github.com/zohaib3249/cortex/compare/v0.0.5...v0.0.6
[0.0.5]: https://github.com/zohaib3249/cortex/compare/v0.0.4...v0.0.5
[0.0.4]: https://github.com/zohaib3249/cortex/compare/v0.0.3...v0.0.4
[0.0.3]: https://github.com/zohaib3249/cortex/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/zohaib3249/cortex/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/zohaib3249/cortex/releases/tag/v0.0.1

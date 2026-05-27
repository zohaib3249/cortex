# Cortex flutter — Flutter/Dart patterns

**MCP tools:**
`list_flutter_widgets`, `get_widget_details`, `list_flutter_routes`,
`list_flutter_providers`, `list_flutter_api_calls`, `get_flutter_api_summary`,
`list_flutter_base_urls`, `list_flutter_constants`, `list_flutter_env_vars`,
`get_flutter_pubspec`, `get_flutter_project_map`

---

## When to use which tool

| Goal | Tool |
|------|------|
| Overview of the entire Flutter project | `get_flutter_project_map` |
| See all widgets by type | `list_flutter_widgets(kind="stateless")` |
| Inspect a specific widget's props/fields | `get_widget_details("MyWidget")` |
| See all app routes / navigation | `list_flutter_routes` |
| See all BLoC / Provider / Notifier classes | `list_flutter_providers` |
| Find all HTTP calls made by the app | `list_flutter_api_calls` |
| Get a grouped API call report | `get_flutter_api_summary` |
| Find Dio base URLs / Retrofit base URLs | `list_flutter_base_urls` |
| Find URL constants, color constants, string constants | `list_flutter_constants(category="url")` |
| Find dart-define / env config keys | `list_flutter_env_vars` |
| Check dependencies, assets, fonts | `get_flutter_pubspec` |

---

## Architecture patterns

### BLoC / Cubit
- Use `list_flutter_providers(kind="bloc")` to find all Bloc/Cubit classes.
- Use `get_widget_details` on the Bloc to see state fields and events.
- Events are inner classes or sealed classes — look for `extends …Event`.

### Riverpod
- Use `list_flutter_providers(kind="notifier")` for Notifier/AsyncNotifier.
- Look at `bases` field — `StateNotifier<T>` or `Notifier<T>` or `AsyncNotifier<T>`.
- Provider definitions (global `final xProvider = StateNotifierProvider(...)`) appear as constants.

### GoRouter
- Use `list_flutter_routes` — `router: "go_router"` entries show path, name, widget.
- `get_widget_details` on the router class shows `routes` field with full tree.

### Services and repositories
- `list_flutter_widgets(kind="service")` — classes named `*Service`.
- `list_flutter_widgets(kind="repository")` — classes named `*Repository` or `*Repo`.
- Cross-reference with `list_flutter_api_calls(widget="UserService")` to see their HTTP calls.

---

## API audit workflow

1. `get_flutter_api_summary` — total call count, unique endpoints, base URLs, breakdown by method.
2. `list_flutter_base_urls` — confirm which environments are targeted.
3. `list_flutter_api_calls(method="POST")` — review mutation endpoints.
4. `list_flutter_constants(category="url")` — find hardcoded URL strings not captured by Dio.
5. `list_flutter_env_vars` — check which API keys / endpoints are dart-defined.

---

## Freezed / json_serializable

- `get_widget_details` returns `is_freezed: true` and `is_json_serializable: true` flags.
- `list_flutter_widgets(kind="model")` — all Model classes.
- Generated files (`*.g.dart`, `*.freezed.dart`) are **skipped** by the watcher — only source is indexed.

---

## Build / ignore policy

The watcher automatically skips:
- `build/` directory (Flutter build output)
- `.dart_tool/` (pub cache metadata)
- `.pub-cache/`, `.pub/` (global package cache)
- `*.g.dart` — code-gen output
- `*.freezed.dart` — Freezed output

Only hand-authored `.dart` source files and `pubspec.yaml` are indexed.

---

## Pairing with backend tools

- Flutter `get_flutter_api_summary` → Django `trace_request_flow` → full stack trace.
- Match Flutter route names to backend URL patterns with `list_django_urls`.
- Match Flutter model field names to Django serializer fields with `get_serializer_fields`.

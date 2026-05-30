"""Flutter/Dart skill for Cortex — advanced.

Indexes:
  - Widgets (Stateless, Stateful, HookWidget, ConsumerWidget)
  - BLoC / Cubit / HydratedBloc / Notifiers
  - GoRouter / AutoRoute / named routes
  - Services, Repositories, Models (with Freezed / json_serializable detection)
  - HTTP clients: Dio base URLs + interceptors, Retrofit endpoints, direct http calls
  - Constants: top-level const/final + static const values
  - Env vars: dart-define / String.fromEnvironment
  - pubspec.yaml: name, version, dependencies, assets, fonts

Persists everything across restarts.
"""

import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)

DART_EXT = {".dart"}
PUBSPEC = "pubspec.yaml"


class FlutterSkill(Skill):
    name = "flutter"
    version = "0.3.0"
    languages = ["dart"]
    file_patterns = ["*.dart", "pubspec.yaml"]
    default_ignores = [
        "build/",
        ".dart_tool/",
        ".pub-cache/",
        ".pub/",
        "**/generated/",
        "*.g.dart",
        "*.freezed.dart",
        "*.gr.dart",
        "*.config.dart",
        "*.mocks.dart",
        "ios/Pods/",
        "macos/Pods/",
        "android/.gradle/",
        "android/build/",
        "android/app/build/",
        "ios/build/",
        "ios/DerivedData/",
        "windows/build/",
        "linux/build/",
    ]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._skill_store: SkillIndexStore | None = None
        # Graph enricher — pushes widgets / routes into the core graph
        # so the dashboard graph panel and URL/COMPONENT-driven cluster
        # seeders have something to walk. None when no graph engine is
        # wired (rare; only tests).
        self._enricher = None

        # keyed by resolved file path
        self._by_file: dict[str, dict] = {}

        # aggregated indexes
        self._classes: dict[str, dict] = {}
        self._routes: list[dict] = []
        self._constants: list[dict] = []
        self._api_calls: list[dict] = []
        self._base_urls: list[dict] = []
        self._env_vars: list[dict] = []

        # pubspec info
        self._pubspec: dict = {}

    # ── Lifecycle ────────────────────────────────────────────────────────────────

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        data = self._skill_store.load("flutter")
        if data:
            self._by_file = data.get("files", {})
            self._pubspec = data.get("pubspec", {})
            self._rebuild_indexes()

        # `passive=True` means another cortex process (the daemon)
        # already owns this repo — we skip the writer + watcher path
        # entirely and just keep state in memory for MCP query handlers.
        passive = bool(getattr(core, "passive", False))

        # Wire the graph enricher only when WE own writes. The daemon
        # has its own enricher running; replaying from this process
        # would double-write and contend on the graph snapshot.
        if not passive and hasattr(core, "_graph_engine") and core._graph_engine:
            from skills.flutter.enrichers.flutter_graph_enricher import FlutterGraphEnricher
            self._enricher = FlutterGraphEnricher(core._graph_engine._storage)
            self._replay_persisted_to_graph()

        if not passive:
            from core.watcher.dispatcher import get_registry
            from skills.flutter.watchers.flutter_watcher import FlutterWatcher

            self._watcher = FlutterWatcher(self)
            get_registry().register(self._watcher.on_file_change)
            logger.info(
                "flutter skill registered (%d files, %d classes, %d routes)",
                len(self._by_file), len(self._classes), len(self._routes),
            )
        else:
            logger.info(
                "flutter skill registered passively — daemon owns writes "
                "(%d files, %d classes loaded from blob)",
                len(self._by_file), len(self._classes),
            )

    def _replay_persisted_to_graph(self) -> None:
        """Re-emit graph nodes for every persisted file. Idempotent —
        the cluster orchestrator skips this when graph URLs/COMPONENTs
        are already present."""
        if not self._enricher or not self._by_file:
            return
        for file_str, fd in self._by_file.items():
            try:
                self._enricher.enrich_file(fd, Path(file_str))
            except Exception as e:
                logger.debug("flutter replay enrich %s failed: %s", file_str, e)
        logger.info("flutter: replayed %d files into graph", len(self._by_file))

    def _rebuild_indexes(self) -> None:
        self._classes = {}
        self._routes = []
        self._constants = []
        self._api_calls = []
        self._base_urls = []
        self._env_vars = []

        for fd in self._by_file.values():
            for cls in fd.get("classes", []):
                self._classes[cls["name"]] = cls
            self._routes.extend(fd.get("routes", []))
            self._constants.extend(fd.get("constants", []))
            self._api_calls.extend(fd.get("api_calls", []))
            self._base_urls.extend(fd.get("base_urls", []))
            self._env_vars.extend(fd.get("env_vars", []))

    def get_tools(self) -> list:
        from skills.flutter.tools.flutter_tools import make_flutter_tools
        return make_flutter_tools(self)

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)

    # ── Indexing ─────────────────────────────────────────────────────────────────

    def index_file(self, path: Path, source: str) -> None:
        from skills.flutter.parser.dart_parser import DartParser

        analysis = DartParser().parse(path, source)
        file_data = analysis.to_dict()
        key = str(path.resolve())
        self._by_file[key] = file_data
        self._rebuild_indexes()
        # Push classes / routes into the core graph. Without this, only
        # the in-memory skill dict knows about Flutter widgets — the
        # dashboard graph panel and URL/COMPONENT cluster seeders are
        # blind.
        if self._enricher:
            try:
                self._enricher.enrich_file(file_data, Path(key))
            except Exception as e:
                logger.debug("flutter: enrich %s failed: %s", key, e)
        self._persist()

    def index_pubspec(self, path: Path, source: str) -> None:
        from skills.flutter.parser.dart_parser import PubspecParser

        self._pubspec = PubspecParser().parse(source)
        self._persist()

    def remove_file(self, path: Path) -> None:
        key = str(path.resolve())
        self._by_file.pop(key, None)
        self._rebuild_indexes()
        if self._skill_store:
            self._skill_store.remove_file("flutter", path)
        self._persist()

    def _persist(self) -> None:
        if not self._skill_store:
            return
        widget_kinds = {"widget", "stateful", "stateless"}
        self._skill_store.save("flutter", {
            "summary": {
                "files": len(self._by_file),
                "widgets": sum(1 for c in self._classes.values() if c.get("kind") in widget_kinds),
                "blocs": sum(1 for c in self._classes.values() if c.get("kind") == "bloc"),
                "providers": sum(1 for c in self._classes.values() if c.get("kind") in {"provider", "notifier"}),
                "services": sum(1 for c in self._classes.values() if c.get("kind") == "service"),
                "models": sum(1 for c in self._classes.values() if c.get("kind") == "model"),
                "routes": len(self._routes),
                "constants": len(self._constants),
                "api_calls": len(self._api_calls),
                "base_urls": len(self._base_urls),
                "env_vars": len(self._env_vars),
            },
            "pubspec": self._pubspec,
            "files": self._by_file,
        })

    # ── Tool handlers ────────────────────────────────────────────────────────────

    def list_widgets(self, kind: str | None = None, limit: int = 100) -> list[dict]:
        """List all Flutter widgets/classes with optional kind filter."""
        out = []
        for cls in self._classes.values():
            if kind and cls.get("kind") != kind:
                continue
            out.append({
                "name": cls["name"],
                "kind": cls.get("kind"),
                "file": cls.get("file"),
                "line": cls.get("line"),
                "bases": cls.get("bases", []),
                "mixins": cls.get("mixins", []),
                "method_count": len(cls.get("methods", [])),
                "field_count": len(cls.get("fields", [])),
                "is_freezed": cls.get("is_freezed", False),
                "is_json_serializable": cls.get("is_json_serializable", False),
                "docstring": (cls.get("docstring") or "")[:120] or None,
            })
            if len(out) >= limit:
                break
        return out

    def get_widget_details(self, name: str) -> dict:
        """Full details for a widget/class including all fields and methods."""
        cls = self._classes.get(name)
        if not cls:
            name_lower = name.lower()
            for k, v in self._classes.items():
                if name_lower in k.lower():
                    cls = v
                    break
        if not cls:
            return {"error": f"Widget/class '{name}' not found. Use list_flutter_widgets."}
        return cls

    def list_routes(self) -> list[dict]:
        """All named routes, GoRouter routes, and AutoRoute entries."""
        seen: set[str] = set()
        out = []
        for r in self._routes:
            key = f"{r.get('name')}:{r.get('widget')}"
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def list_providers(self, kind: str | None = None, limit: int = 50) -> list[dict]:
        """List BLoC / Cubit / Provider / Notifier state management classes."""
        provider_kinds = {"provider", "bloc", "notifier"}
        out = []
        for cls in self._classes.values():
            cls_kind = cls.get("kind", "")
            if cls_kind not in provider_kinds:
                continue
            if kind and cls_kind != kind:
                continue
            out.append({
                "name": cls["name"],
                "kind": cls_kind,
                "file": cls.get("file"),
                "line": cls.get("line"),
                "bases": cls.get("bases", []),
                "state_fields": [
                    f for f in cls.get("fields", [])
                    if not f.get("is_static") and not f.get("name", "").startswith("_")
                ][:10],
                "methods": [m["name"] for m in cls.get("methods", [])][:15],
            })
            if len(out) >= limit:
                break
        return out

    def list_api_calls(
        self,
        method: str | None = None,
        widget: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """All HTTP API calls (Dio, http, Retrofit) with method, path, widget context."""
        out = []
        for call in self._api_calls:
            if method and call.get("method", "").upper() != method.upper():
                continue
            if widget and widget.lower() not in (call.get("class") or "").lower():
                continue
            out.append(call)
            if len(out) >= limit:
                break
        return out

    def list_base_urls(self) -> list[dict]:
        """All Dio baseUrl settings and Retrofit @RestApi baseUrl values."""
        seen: set[str] = set()
        out = []
        for u in self._base_urls:
            url = u.get("url", "")
            if url and url not in seen:
                seen.add(url)
                out.append(u)
        return out

    def list_constants(
        self,
        category: str | None = None,
        query: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """All top-level and static constants.

        category: 'url' | 'color' | 'string' | 'number' | 'bool' | 'other'
        query: filter by name substring
        """
        out = []
        q = (query or "").lower()
        for c in self._constants:
            if category and c.get("category") != category:
                continue
            if q and q not in (c.get("name") or "").lower():
                continue
            out.append(c)
            if len(out) >= limit:
                break
        return out

    def list_env_vars(self) -> list[dict]:
        """All dart-define env vars read via String.fromEnvironment / bool.fromEnvironment."""
        seen: set[str] = set()
        out = []
        for e in self._env_vars:
            key = e.get("key", "")
            if key not in seen:
                seen.add(key)
                out.append(e)
        return out

    def get_pubspec_info(self) -> dict:
        """Full pubspec.yaml info: name, version, deps, dev_deps, assets, fonts."""
        if not self._pubspec:
            return {"error": "pubspec.yaml not yet indexed. Trigger a file change or reindex."}
        return self._pubspec

    def get_project_slice(self) -> dict:
        """Compact Flutter project map with architecture patterns and key stats."""
        widget_kinds = {"widget", "stateful", "stateless"}
        patterns = []
        if any(c.get("kind") == "bloc" for c in self._classes.values()):
            patterns.append("BLoC/Cubit state management")
        if any(c.get("kind") in {"provider", "notifier"} for c in self._classes.values()):
            patterns.append("Riverpod/Provider")
        if any(r.get("router") == "go_router" for r in self._routes):
            patterns.append("GoRouter")
        if any(r.get("router") == "auto_route" for r in self._routes):
            patterns.append("AutoRoute")
        if any(
            i.get("uri", "").startswith("package:get_it")
            for fd in self._by_file.values()
            for i in fd.get("imports", [])
        ):
            patterns.append("GetIt service locator")
        if any(
            i.get("uri", "").startswith("package:injectable")
            for fd in self._by_file.values()
            for i in fd.get("imports", [])
        ):
            patterns.append("Injectable DI")

        base_urls = self.list_base_urls()
        unique_endpoints = len({c.get("path") for c in self._api_calls if c.get("path")})

        return {
            "project": self._pubspec.get("name", "unknown"),
            "version": self._pubspec.get("version", "unknown"),
            "flutter_sdk": self._pubspec.get("flutter_sdk", "unknown"),
            "files": len(self._by_file),
            "widgets": sum(1 for c in self._classes.values() if c.get("kind") in widget_kinds),
            "blocs": sum(1 for c in self._classes.values() if c.get("kind") == "bloc"),
            "providers": sum(1 for c in self._classes.values() if c.get("kind") in {"provider", "notifier"}),
            "services": sum(1 for c in self._classes.values() if c.get("kind") == "service"),
            "repositories": sum(1 for c in self._classes.values() if c.get("kind") == "repository"),
            "models": sum(1 for c in self._classes.values() if c.get("kind") == "model"),
            "routes": len(self.list_routes()),
            "api_calls_total": len(self._api_calls),
            "unique_endpoints": unique_endpoints,
            "base_urls": [u.get("url") for u in base_urls],
            "constants": len(self._constants),
            "env_vars": len(self._env_vars),
            "patterns_detected": patterns,
            "key_dependencies": list(self._pubspec.get("dependencies", {}).keys())[:20],
            "sample_widgets": [
                {"name": c["name"], "kind": c.get("kind"), "file": c.get("file")}
                for c in list(self._classes.values())[:8]
                if c.get("kind") in widget_kinds
            ],
            "sample_routes": self._routes[:8],
            "sample_api_calls": self._api_calls[:8],
        }

    def get_api_summary(self) -> dict:
        """Grouped view of all API calls: by method, by endpoint, by widget/service."""
        by_method: dict[str, int] = {}
        by_class: dict[str, list] = {}
        endpoints: dict[str, dict] = {}

        for call in self._api_calls:
            m = call.get("method", "?").upper()
            by_method[m] = by_method.get(m, 0) + 1

            cls = call.get("class") or call.get("file", "?")
            by_class.setdefault(cls, [])
            by_class[cls].append(f"{m} {call.get('path', '?')}")

            path = call.get("path", "")
            if path:
                endpoints[path] = {
                    "path": path,
                    "method": m,
                    "class": cls,
                    "file": call.get("file"),
                    "line": call.get("line"),
                }

        return {
            "total_calls": len(self._api_calls),
            "unique_paths": len(endpoints),
            "base_urls": [u.get("url") for u in self.list_base_urls()],
            "by_method": by_method,
            "calls_per_class": {k: len(v) for k, v in by_class.items()},
            "all_endpoints": list(endpoints.values())[:60],
        }


SKILL_CLASS = FlutterSkill

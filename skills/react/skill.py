import logging
from dataclasses import asdict
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)

REACT_EXTS = {".jsx", ".tsx"}


class ReactSkill(Skill):
    name = "react"
    version = "0.2.0"
    languages = ["javascript", "typescript"]
    file_patterns = ["*.jsx", "*.tsx"]
    default_ignores = [
        "build/",
        "dist/",
        ".parcel-cache/",
        "storybook-static/",
        "**/*.stories.tsx.snap",
    ]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._enricher = None
        self._skill_store: SkillIndexStore | None = None
        self._by_file: dict[str, dict] = {}
        self._components: dict[str, dict] = {}
        self._hooks: dict[str, dict] = {}

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        data = self._skill_store.load("react")
        if data:
            self._by_file = data.get("files", {})
            self._rebuild_indexes()

        if bool(getattr(core, "passive", False)):
            logger.info("react skill registered passively — daemon owns writes")
            return

        from core.watcher.dispatcher import get_registry
        from skills.react.watchers.react_watcher import ReactWatcher

        self._watcher = ReactWatcher(self)
        get_registry().register(self._watcher.on_file_change)

        if hasattr(core, "_graph_engine") and core._graph_engine:
            from skills.react.enrichers.component_graph_enricher import ComponentGraphEnricher
            self._enricher = ComponentGraphEnricher(core._graph_engine._storage)

    def _rebuild_indexes(self) -> None:
        self._components = {}
        self._hooks = {}
        for fd in self._by_file.values():
            for c in fd.get("components", []):
                self._components[c["name"]] = c
            for h in fd.get("hooks", []):
                self._hooks[h["name"]] = h

    def get_tools(self) -> list:
        from skills.react.tools.react_tools import make_react_tools
        return make_react_tools(self)

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    async def on_file_deleted(self, event: ChangeEvent) -> None:
        key = str(event.path.resolve())
        self._by_file.pop(key, None)
        self._rebuild_indexes()
        if self._skill_store:
            self._skill_store.remove_file("react", event.path)
            if self._by_file:
                self._skill_store.save(
                    "react",
                    {
                        "summary": {
                            "files": len(self._by_file),
                            "components": len(self._components),
                            "hooks": len(self._hooks),
                        },
                        "files": self._by_file,
                    },
                )

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)

    def index_file(self, path: Path, source: str) -> None:
        from skills._shared.js_analyzer import JavaScriptAnalyzer
        from skills.react.parser.component_parser import ReactComponent

        analysis = JavaScriptAnalyzer().analyze(path, source)
        file_data = analysis.to_dict()

        if self._enricher:
            for comp in analysis.components:
                rc = ReactComponent(
                    name=comp.name,
                    file=path,
                    line=comp.line_start,
                    props=[],
                    hooks=[],
                    children=comp.jsx_children,
                )
                self._enricher.enrich(rc, source)
                if comp.api_calls and self._core and hasattr(self._core, "_graph_engine"):
                    api = self._core._graph_engine.api
                    for call in comp.api_calls:
                        api.register_component(comp.name, call.url, str(path))

        key = str(path.resolve())
        self._by_file[key] = file_data
        self._rebuild_indexes()
        if self._skill_store:
            all_api = []
            for fd in self._by_file.values():
                all_api.extend(fd.get("api_calls", []))
            self._skill_store.save(
                "react",
                {
                    "summary": {
                        "files": len(self._by_file),
                        "components": len(self._components),
                        "hooks": len(self._hooks),
                        "api_calls": len(all_api),
                    },
                    "files": self._by_file,
                },
            )

    def get_component_props(self, name: str) -> dict:
        c = self._components.get(name)
        if not c:
            return {"error": f"Component '{name}' not found"}
        return c

    def trace_component_tree(self, name: str, depth: int = 3) -> dict:
        c = self._components.get(name)
        if not c:
            return {"error": f"Component '{name}' not found"}

        def walk(comp_name: str, d: int, seen: set) -> dict:
            if d <= 0 or comp_name in seen:
                return {"name": comp_name}
            seen.add(comp_name)
            comp = self._components.get(comp_name, {})
            children = comp.get("jsx_children") or comp.get("jsx_usage") or []
            return {
                "name": comp_name,
                "file": comp.get("file"),
                "docstring": comp.get("docstring"),
                "hooks": comp.get("hooks"),
                "api_calls": comp.get("api_calls"),
                "children": [walk(ch, d - 1, seen) for ch in children],
            }

        return walk(name, depth, set())

    def find_api_calls(self, name: str) -> list:
        c = self._components.get(name)
        if c:
            calls = c.get("api_calls", [])
            if calls:
                return calls
        h = self._hooks.get(name)
        if h:
            calls = h.get("api_calls", [])
            if calls:
                return calls
        # Fallback: scan all indexed file data for api_calls matching the component/hook
        all_calls = []
        seen: set[str] = set()
        for fd in self._by_file.values():
            for comp in fd.get("components", []):
                if comp.get("name") == name:
                    for call in comp.get("api_calls", []):
                        key = f"{call.get('url')}:{call.get('line')}"
                        if key not in seen:
                            seen.add(key)
                            all_calls.append(call)
            for hook in fd.get("hooks", []):
                if hook.get("name") == name:
                    for call in hook.get("api_calls", []):
                        key = f"{call.get('url')}:{call.get('line')}"
                        if key not in seen:
                            seen.add(key)
                            all_calls.append(call)
        return all_calls

    def list_components(self, limit: int = 100, with_api_calls: bool = False) -> list[dict]:
        out = []
        for c in self._components.values():
            row: dict = {
                "name": c["name"],
                "file": c.get("file"),
                "line": c.get("line_start"),
                "hooks": [h.get("name") for h in c.get("hooks", [])],
                "api_call_count": len(c.get("api_calls", [])),
                "child_count": len(c.get("jsx_children", [])),
            }
            if with_api_calls:
                row["api_calls"] = c.get("api_calls", [])
            out.append(row)
            if len(out) >= limit:
                break
        return out

    def all_api_calls(self) -> list[dict]:
        """Return every API call across all indexed components and hooks."""
        seen: set[str] = set()
        results = []
        for c in self._components.values():
            for call in c.get("api_calls", []):
                key = f"{c['name']}:{call.get('url')}:{call.get('line')}"
                if key not in seen:
                    seen.add(key)
                    results.append({"component": c["name"], "file": c.get("file"), **call})
        for h in self._hooks.values():
            for call in h.get("api_calls", []):
                key = f"{h['name']}:{call.get('url')}:{call.get('line')}"
                if key not in seen:
                    seen.add(key)
                    results.append({"hook": h["name"], "file": h.get("file"), **call})
        return results

    def get_project_slice(self) -> dict:
        api_urls = []
        for c in self._components.values():
            for call in c.get("api_calls", []):
                api_urls.append({"component": c["name"], **call})
        return {
            "components": len(self._components),
            "hooks": len(self._hooks),
            "api_calls_sample": api_urls[:30],
        }


SKILL_CLASS = ReactSkill

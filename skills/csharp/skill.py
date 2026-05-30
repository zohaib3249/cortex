"""C# skill for Cortex.

Indexes classes, interfaces, records, enums, ASP.NET Core routes,
DI registrations, and minimal API endpoints.
"""

import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class CSharpSkill(Skill):
    name = "csharp"
    version = "0.1.0"
    languages = ["csharp"]
    file_patterns = ["*.cs"]
    default_ignores = [
        "bin/",
        "obj/",
        "**/Migrations/",
        "**/*.Designer.cs",
        "**/*.g.cs",
        "**/*.g.i.cs",
        "TestResults/",
        "packages/",
    ]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._skill_store: SkillIndexStore | None = None
        self._by_file: dict[str, dict] = {}
        self._classes: dict[str, dict] = {}
        self._routes: list[dict] = []
        self._di: list[dict] = []
        self._namespaces: set[str] = set()

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        data = self._skill_store.load("csharp")
        if data:
            self._by_file = data.get("files", {})
            self._rebuild_indexes()

        if bool(getattr(core, "passive", False)):
            logger.info(
                "csharp skill registered passively (%d files pre-loaded)",
                len(self._by_file),
            )
            return

        from core.watcher.dispatcher import get_registry
        from skills.csharp.watchers.csharp_watcher import CSharpWatcher

        self._watcher = CSharpWatcher(self)
        get_registry().register(self._watcher.on_file_change)
        logger.info("csharp skill registered (%d files pre-loaded)", len(self._by_file))

    def _rebuild_indexes(self) -> None:
        self._classes = {}
        self._routes = []
        self._di = []
        self._namespaces = set()
        for fd in self._by_file.values():
            if fd.get("namespace"):
                self._namespaces.add(fd["namespace"])
            for cls in fd.get("classes", []):
                self._classes[cls["name"]] = cls
                # Collect controller routes
                if cls.get("is_controller"):
                    for method in cls.get("methods", []):
                        if method.get("http_method"):
                            self._routes.append({
                                "method": method["http_method"],
                                "route": method.get("route"),
                                "controller": cls["name"],
                                "action": method["name"],
                                "file": cls.get("file"),
                                "line": method.get("line"),
                            })
            # Minimal API routes
            for r in fd.get("minimal_api_routes", []):
                self._routes.append({**r, "type": "minimal_api", "file": fd.get("path")})
            # DI
            self._di.extend(fd.get("di_registrations", []))

    def get_tools(self) -> list:
        from skills.csharp.tools.csharp_tools import make_csharp_tools
        return make_csharp_tools(self)

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)

    def index_file(self, path: Path, source: str) -> None:
        from skills.csharp.parser.csharp_parser import CSharpParser

        analysis = CSharpParser().parse(path, source)
        file_data = analysis.to_dict()
        key = str(path.resolve())
        self._by_file[key] = file_data
        self._rebuild_indexes()
        self._persist()

    def remove_file(self, path: Path) -> None:
        key = str(path.resolve())
        self._by_file.pop(key, None)
        self._rebuild_indexes()
        if self._skill_store:
            self._skill_store.remove_file("csharp", path)
        self._persist()

    def _persist(self) -> None:
        if not self._skill_store:
            return
        self._skill_store.save("csharp", {
            "summary": {
                "files": len(self._by_file),
                "classes": sum(1 for c in self._classes.values() if c.get("kind") == "class"),
                "interfaces": sum(1 for c in self._classes.values() if c.get("kind") == "interface"),
                "controllers": sum(1 for c in self._classes.values() if c.get("is_controller")),
                "routes": len(self._routes),
                "di_registrations": len(self._di),
                "namespaces": len(self._namespaces),
            },
            "files": self._by_file,
        })

    # ── Tool handlers ──────────────────────────────────────────────────────────

    def list_classes(self, kind: str | None = None, query: str | None = None, limit: int = 80) -> list[dict]:
        out = []
        q = (query or "").lower()
        for cls in self._classes.values():
            if kind and cls.get("kind") != kind:
                continue
            if q and q not in cls["name"].lower():
                continue
            out.append({
                "name": cls["name"],
                "kind": cls.get("kind"),
                "namespace": cls.get("namespace"),
                "file": cls.get("file"),
                "line": cls.get("line"),
                "bases": cls.get("bases", []),
                "interfaces": cls.get("interfaces", []),
                "attributes": cls.get("attributes", [])[:5],
                "is_controller": cls.get("is_controller"),
                "method_count": len(cls.get("methods", [])),
                "docstring": (cls.get("docstring") or "")[:100] or None,
            })
            if len(out) >= limit:
                break
        return out

    def get_class(self, name: str) -> dict:
        cls = self._classes.get(name)
        if not cls:
            nl = name.lower()
            for k, v in self._classes.items():
                if nl in k.lower():
                    cls = v
                    break
        if not cls:
            return {"error": f"Class '{name}' not found. Use list_csharp_classes to browse."}
        return cls

    def list_routes(
        self,
        method: str | None = None,
        controller: str | None = None,
    ) -> list[dict]:
        seen: set[str] = set()
        out = []
        ctrl_lower = (controller or "").lower()
        for r in self._routes:
            if method and r.get("method", "").upper() != method.upper():
                continue
            if ctrl_lower and ctrl_lower not in (r.get("controller") or "").lower():
                continue
            key = f"{r.get('method')}:{r.get('route')}:{r.get('action', r.get('path', ''))}"
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def list_di(
        self,
        lifetime: str | None = None,
        query: str | None = None,
    ) -> list[dict]:
        q = (query or "").lower()
        out = []
        for d in self._di:
            if lifetime and d.get("lifetime") != lifetime:
                continue
            if q and q not in (d.get("service") or "").lower() and q not in (d.get("implementation") or "").lower():
                continue
            out.append(d)
        return out

    def get_project_slice(self) -> dict:
        return {
            "namespaces": sorted(self._namespaces),
            "files": len(self._by_file),
            "classes": sum(1 for c in self._classes.values() if c.get("kind") == "class"),
            "interfaces": sum(1 for c in self._classes.values() if c.get("kind") == "interface"),
            "records": sum(1 for c in self._classes.values() if c.get("kind") == "record"),
            "enums": sum(1 for c in self._classes.values() if c.get("kind") == "enum"),
            "controllers": sum(1 for c in self._classes.values() if c.get("is_controller")),
            "routes": len(self._routes),
            "di_registrations": len(self._di),
            "sample_routes": self.list_routes()[:20],
            "di_by_lifetime": {
                lt: [d["service"] for d in self._di if d.get("lifetime") == lt][:10]
                for lt in ("Singleton", "Scoped", "Transient")
            },
        }


SKILL_CLASS = CSharpSkill

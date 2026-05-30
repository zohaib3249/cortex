"""Go skill for Cortex.

Indexes structs, interfaces, HTTP handlers, routes, and packages.
Detects framework: gin, echo, fiber, chi, gorilla/mux, net/http.
"""

import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class GoSkill(Skill):
    name = "golang"
    version = "0.1.0"
    languages = ["go"]
    file_patterns = ["*.go"]
    default_ignores = [
        "vendor/",
        "**/*_generated.go",
        "**/*.pb.go",
        "**/*.gen.go",
        "**/mock_*.go",
        "**/*_mock.go",
        "bin/",
    ]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._skill_store: SkillIndexStore | None = None
        self._by_file: dict[str, dict] = {}
        self._structs: dict[str, dict] = {}
        self._interfaces: dict[str, dict] = {}
        self._functions: list[dict] = []
        self._routes: list[dict] = []
        self._packages: set[str] = set()
        self._framework: str | None = None

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        data = self._skill_store.load("golang")
        if data:
            self._by_file = data.get("files", {})
            self._rebuild_indexes()

        if bool(getattr(core, "passive", False)):
            logger.info(
                "golang skill registered passively (%d files pre-loaded)",
                len(self._by_file),
            )
            return

        from core.watcher.dispatcher import get_registry
        from skills.golang.watchers.go_watcher import GoWatcher

        self._watcher = GoWatcher(self)
        get_registry().register(self._watcher.on_file_change)
        logger.info("golang skill registered (%d files pre-loaded)", len(self._by_file))

    def _rebuild_indexes(self) -> None:
        self._structs = {}
        self._interfaces = {}
        self._functions = []
        self._routes = []
        self._packages = set()
        for fd in self._by_file.values():
            if fd.get("package"):
                self._packages.add(fd["package"])
            for s in fd.get("structs", []):
                self._structs[s["name"]] = s
            for i in fd.get("interfaces", []):
                self._interfaces[i["name"]] = i
            self._functions.extend(fd.get("functions", []))
            self._routes.extend(fd.get("routes", []))
            if fd.get("framework") and not self._framework:
                self._framework = fd["framework"]

    def get_tools(self) -> list:
        from skills.golang.tools.go_tools import make_go_tools
        return make_go_tools(self)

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
        from skills.golang.parser.go_parser import GoParser

        analysis = GoParser().parse(path, source)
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
            self._skill_store.remove_file("golang", path)
        self._persist()

    def _persist(self) -> None:
        if not self._skill_store:
            return
        self._skill_store.save("golang", {
            "summary": {
                "files": len(self._by_file),
                "packages": len(self._packages),
                "structs": len(self._structs),
                "interfaces": len(self._interfaces),
                "functions": len(self._functions),
                "routes": len(self._routes),
                "framework": self._framework,
            },
            "files": self._by_file,
        })

    # ── Tool handlers ──────────────────────────────────────────────────────────

    def list_structs(self, query: str | None = None, limit: int = 80) -> list[dict]:
        out = []
        q = (query or "").lower()
        for s in self._structs.values():
            if q and q not in s["name"].lower():
                continue
            out.append({
                "name": s["name"],
                "file": s.get("file"),
                "line": s.get("line"),
                "field_count": len(s.get("fields", [])),
                "embeds": s.get("embeds", []),
                "docstring": (s.get("docstring") or "")[:100] or None,
            })
            if len(out) >= limit:
                break
        return out

    def get_struct(self, name: str) -> dict:
        s = self._structs.get(name)
        if not s:
            nl = name.lower()
            for k, v in self._structs.items():
                if nl in k.lower():
                    s = v
                    break
        if not s:
            return {"error": f"Struct '{name}' not found. Use list_go_structs to browse."}
        return s

    def list_routes(
        self,
        method: str | None = None,
        prefix: str | None = None,
    ) -> list[dict]:
        seen: set[str] = set()
        out = []
        for r in self._routes:
            if method and r.get("method", "").upper() != method.upper():
                continue
            if prefix and not (r.get("path") or "").startswith(prefix):
                continue
            key = f"{r.get('method')}:{r.get('path')}:{r.get('handler')}"
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def list_interfaces(self, query: str | None = None, limit: int = 60) -> list[dict]:
        out = []
        q = (query or "").lower()
        for iface in self._interfaces.values():
            if q and q not in iface["name"].lower():
                continue
            out.append({
                "name": iface["name"],
                "file": iface.get("file"),
                "line": iface.get("line"),
                "methods": iface.get("methods", []),
                "docstring": (iface.get("docstring") or "")[:100] or None,
            })
            if len(out) >= limit:
                break
        return out

    def list_handlers(self, query: str | None = None, limit: int = 80) -> list[dict]:
        out = []
        q = (query or "").lower()
        for fn in self._functions:
            if not fn.get("is_handler"):
                continue
            if q and q not in fn["name"].lower() and q not in (fn.get("receiver") or "").lower():
                continue
            out.append({
                "name": fn["name"],
                "receiver": fn.get("receiver"),
                "file": fn.get("file"),
                "line": fn.get("line"),
                "params": fn.get("params"),
                "returns": fn.get("returns"),
                "docstring": (fn.get("docstring") or "")[:100] or None,
            })
            if len(out) >= limit:
                break
        return out

    def get_project_slice(self) -> dict:
        return {
            "framework": self._framework,
            "packages": sorted(self._packages),
            "files": len(self._by_file),
            "structs": len(self._structs),
            "interfaces": len(self._interfaces),
            "functions": len(self._functions),
            "handlers": sum(1 for f in self._functions if f.get("is_handler")),
            "routes": len(self._routes),
            "sample_routes": self.list_routes()[:20],
            "sample_structs": [
                {"name": s["name"], "fields": len(s.get("fields", [])), "file": s.get("file")}
                for s in list(self._structs.values())[:10]
            ],
        }


SKILL_CLASS = GoSkill

import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class TypeScriptSkill(Skill):
    name = "typescript"
    version = "0.2.0"
    languages = ["typescript"]
    file_patterns = ["*.ts", "*.tsx"]
    default_ignores = [
        "**/*.d.ts",
        "**/*.tsbuildinfo",
        "**/*.js.map",
    ]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._skill_store: SkillIndexStore | None = None
        self._by_file: dict[str, dict] = {}
        self._interfaces: dict[str, dict] = {}
        self._type_aliases: dict[str, dict] = {}

    def register(self, core) -> None:
        self._core = core
        if hasattr(core, "config"):
            self._repo_path = core.config.repo_path
        if hasattr(core, "_storage"):
            self._storage = core._storage
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        data = self._skill_store.load("typescript")
        if data:
            self._by_file = data.get("files", {})
            self._rebuild()

        if bool(getattr(core, "passive", False)):
            logger.info(
                "typescript skill registered passively (%d files pre-loaded)",
                len(self._by_file),
            )
            return

        from core.watcher.dispatcher import get_registry
        from skills.typescript.watchers.typescript_watcher import TypeScriptWatcher

        self._watcher = TypeScriptWatcher(self)
        get_registry().register(self._watcher.on_file_change)

    def _rebuild(self) -> None:
        self._interfaces = {}
        self._type_aliases = {}
        for fd in self._by_file.values():
            for t in fd.get("types", []):
                if t.get("fields") is not None:
                    self._interfaces[t["name"]] = t
            for name in fd.get("exports", []):
                pass

    def get_tools(self) -> list:
        from skills.typescript.tools.typescript_tools import make_typescript_tools
        return make_typescript_tools(self)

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
        from skills._shared.js_analyzer import JavaScriptAnalyzer

        analysis = JavaScriptAnalyzer().analyze(path, source)
        file_data = analysis.to_dict()
        key = str(path.resolve())
        self._by_file[key] = file_data
        self._rebuild()
        if self._skill_store:
            self._skill_store.save(
                "typescript",
                {
                    "summary": {
                        "files": len(self._by_file),
                        "types": sum(len(f.get("types", [])) for f in self._by_file.values()),
                        "exports": sum(len(f.get("exports", [])) for f in self._by_file.values()),
                    },
                    "files": self._by_file,
                },
            )

    def get_interface(self, name: str) -> dict:
        for fd in self._by_file.values():
            for t in fd.get("types", []):
                if t.get("name") == name:
                    return t
        return {"error": f"Interface or type '{name}' not found"}

    def find_type_references(self, name: str) -> list[dict]:
        import re
        refs = []
        pat = re.compile(rf"\b{re.escape(name)}\b")
        for path_str, fd in self._by_file.items():
            try:
                source = Path(path_str).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for m in pat.finditer(source):
                refs.append({
                    "file": path_str,
                    "line": source[: m.start()].count("\n") + 1,
                    "imports": [i.get("module") for i in fd.get("imports", [])[:5]],
                })
        return refs[:60]

    def list_exports(self, path: str) -> dict:
        resolved = None
        for k, fd in self._by_file.items():
            if path in k or k.endswith(path):
                resolved = fd
                break
        if not resolved:
            return {"error": f"File not indexed: {path}"}
        return {
            "path": path,
            "exports": resolved.get("exports", []),
            "types": resolved.get("types", []),
            "imports": resolved.get("imports", []),
            "components": [c.get("name") for c in resolved.get("components", [])],
        }


SKILL_CLASS = TypeScriptSkill

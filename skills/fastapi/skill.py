"""FastAPI/Flask skill for Cortex.

Indexes API routes, Pydantic models, routers/blueprints, and middleware.
Supports FastAPI, Flask, and Starlette.
"""

import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class FastApiSkill(Skill):
    name = "fastapi"
    version = "0.1.0"
    languages = ["python"]
    file_patterns = ["*.py"]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._skill_store: SkillIndexStore | None = None
        self._by_file: dict[str, dict] = {}
        self._routes: list[dict] = []
        self._pydantic_models: dict[str, dict] = {}
        self._routers: list[dict] = []
        self._middlewares: list[dict] = []
        self._framework: str = "fastapi"

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        data = self._skill_store.load("fastapi")
        if data:
            self._by_file = data.get("files", {})
            self._rebuild_indexes()

        if bool(getattr(core, "passive", False)):
            logger.info(
                "fastapi skill registered passively (%d files pre-loaded)",
                len(self._by_file),
            )
            return

        from core.watcher.dispatcher import get_registry
        from skills.fastapi.watchers.fastapi_watcher import FastApiWatcher

        self._watcher = FastApiWatcher(self)
        get_registry().register(self._watcher.on_file_change)
        logger.info("fastapi skill registered (%d files pre-loaded)", len(self._by_file))

    def _rebuild_indexes(self) -> None:
        self._routes = []
        self._pydantic_models = {}
        self._routers = []
        self._middlewares = []
        for fd in self._by_file.values():
            if fd.get("framework"):
                self._framework = fd["framework"]
            self._routes.extend(fd.get("routes", []))
            for m in fd.get("pydantic_models", []):
                self._pydantic_models[m["name"]] = m
            self._routers.extend(fd.get("routers", []))
            self._middlewares.extend(fd.get("middlewares", []))

    def get_tools(self) -> list:
        from skills.fastapi.tools.fastapi_tools import make_fastapi_tools
        return make_fastapi_tools(self)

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
        from skills.fastapi.parser.fastapi_parser import FastApiParser

        analysis = FastApiParser().parse(path, source)
        if not (analysis.routes or analysis.pydantic_models or analysis.routers):
            return  # skip non-API files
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
            self._skill_store.remove_file("fastapi", path)
        self._persist()

    def _persist(self) -> None:
        if not self._skill_store:
            return
        by_method: dict[str, int] = {}
        for r in self._routes:
            m = r.get("method", "?")
            by_method[m] = by_method.get(m, 0) + 1
        self._skill_store.save("fastapi", {
            "summary": {
                "framework": self._framework,
                "files": len(self._by_file),
                "routes": len(self._routes),
                "routes_by_method": by_method,
                "pydantic_models": len(self._pydantic_models),
                "routers": len(self._routers),
                "middlewares": len(self._middlewares),
            },
            "files": self._by_file,
        })

    # ── Tool handlers ──────────────────────────────────────────────────────────

    def list_routes(self, method: str | None = None, tag: str | None = None, limit: int = 100) -> list[dict]:
        out = []
        seen: set[str] = set()
        for r in self._routes:
            if method and r.get("method", "").upper() != method.upper():
                continue
            if tag and tag not in (r.get("tags") or []):
                continue
            key = f"{r.get('method')}:{r.get('path')}:{r.get('handler')}"
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "method": r.get("method"),
                "path": r.get("path"),
                "handler": r.get("handler"),
                "router": r.get("router_var"),
                "response_model": r.get("response_model"),
                "status_code": r.get("status_code"),
                "tags": r.get("tags", []),
                "summary": (r.get("summary") or "")[:120] or None,
                "file": r.get("file"),
                "line": r.get("line"),
                "framework": r.get("framework"),
            })
            if len(out) >= limit:
                break
        return out

    def get_route_handler(self, handler: str | None = None, path: str | None = None) -> dict:
        for r in self._routes:
            match_handler = not handler or r.get("handler") == handler
            match_path = not path or r.get("path") == path
            if match_handler and match_path:
                return r
        return {"error": f"Route not found for handler={handler!r} path={path!r}. Use list_api_routes."}

    def list_pydantic_models(
        self,
        query: str | None = None,
        base: str | None = None,
        limit: int = 60,
    ) -> list[dict]:
        out = []
        q = (query or "").lower()
        base_lower = (base or "").lower()
        for m in self._pydantic_models.values():
            if q and q not in m["name"].lower():
                continue
            if base_lower and not any(base_lower in b.lower() for b in m.get("bases", [])):
                continue
            out.append({
                "name": m["name"],
                "file": m.get("file"),
                "line": m.get("line"),
                "bases": m.get("bases", []),
                "field_count": len(m.get("fields", [])),
                "fields": m.get("fields", [])[:20],
                "validators": m.get("validators", []),
                "config": m.get("config", {}),
                "docstring": (m.get("docstring") or "")[:120] or None,
            })
            if len(out) >= limit:
                break
        return out

    def get_pydantic_model(self, name: str) -> dict:
        m = self._pydantic_models.get(name)
        if not m:
            nl = name.lower()
            for k, v in self._pydantic_models.items():
                if nl in k.lower():
                    m = v
                    break
        if not m:
            return {"error": f"Pydantic model '{name}' not found. Use list_pydantic_models."}
        return m

    def get_settings_models(self) -> list[dict]:
        """Return all Pydantic BaseSettings models — these define env vars consumed by the app."""
        out = []
        for m in self._pydantic_models.values():
            if not any("BaseSettings" in b for b in m.get("bases", [])):
                continue
            config = m.get("config", {})
            env_prefix = config.get("env_prefix", "")
            fields = []
            for f in m.get("fields", []):
                fields.append({
                    "name": f.get("name"),
                    "type": f.get("type"),
                    "env_var": (env_prefix + f.get("name", "")).upper(),
                    "default": f.get("default"),
                    "required": f.get("required", True),
                })
            out.append({
                "name": m["name"],
                "file": m.get("file"),
                "line": m.get("line"),
                "env_prefix": env_prefix,
                "fields": fields,
                "config": config,
            })
        return out

    def list_middlewares(self) -> list[dict]:
        """All registered middleware with class name and constructor args."""
        return self._middlewares

    def list_routers(self) -> list[dict]:
        seen: set[str] = set()
        out = []
        for r in self._routers:
            key = f"{r.get('var_name')}:{r.get('prefix')}"
            if key not in seen:
                seen.add(key)
                out.append(r)
        return out

    def get_project_slice(self) -> dict:
        by_method: dict[str, int] = {}
        for r in self._routes:
            m = r.get("method", "?")
            by_method[m] = by_method.get(m, 0) + 1

        settings_models = self.get_settings_models()
        env_var_count = sum(len(s.get("fields", [])) for s in settings_models)

        return {
            "framework": self._framework,
            "files": len(self._by_file),
            "routes": len(self._routes),
            "routes_by_method": by_method,
            "pydantic_models": len(self._pydantic_models),
            "settings_models": [s["name"] for s in settings_models],
            "env_vars_count": env_var_count,
            "routers": len(self._routers),
            "middlewares": [m.get("middleware") for m in self._middlewares],
            "sample_routes": self.list_routes(limit=20),
            "sample_models": [
                {"name": m["name"], "bases": m.get("bases", []),
                 "fields": len(m.get("fields", [])), "file": m.get("file")}
                for m in list(self._pydantic_models.values())[:10]
            ],
            "sample_settings": settings_models[:3],
        }


SKILL_CLASS = FastApiSkill

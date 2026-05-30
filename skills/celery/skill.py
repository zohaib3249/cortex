"""Celery skill for Cortex.

Indexes all @task and @shared_task decorated functions with queue,
retry policy, bind flag, and docstring. Persists across restarts.
"""

import ast
import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.storage.skill_index import SkillIndexStore
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class CelerySkill(Skill):
    name = "celery"
    version = "0.2.0"
    languages = ["python"]
    file_patterns = ["*.py"]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._skill_store: SkillIndexStore | None = None
        self._tasks: dict[str, object] = {}
        self._apps: list[str] = []

    def register(self, core) -> None:
        self._core = core
        root = core.config.project_root if hasattr(core, "config") else Path(".")
        self._skill_store = SkillIndexStore(root)
        self._load_persisted()

        if bool(getattr(core, "passive", False)):
            logger.info(
                "celery skill registered passively (%d tasks pre-loaded)",
                len(self._tasks),
            )
            return

        from core.watcher.dispatcher import get_registry
        from skills.celery.watchers.celery_watcher import CeleryWatcher

        self._watcher = CeleryWatcher(self)
        get_registry().register(self._watcher.on_file_change)
        logger.info("celery skill registered (%d tasks pre-loaded)", len(self._tasks))

    def _load_persisted(self) -> None:
        if not self._skill_store:
            return
        data = self._skill_store.load("celery")
        if not data:
            return
        for name, t in data.get("tasks", {}).items():
            if isinstance(t, dict):
                self._tasks[name] = _DictProxy(t)
        self._apps = data.get("apps", [])

    def _persist(self) -> None:
        if not self._skill_store:
            return
        tasks_dict = {}
        for name, t in self._tasks.items():
            if isinstance(t, _DictProxy):
                tasks_dict[name] = t._d
            else:
                tasks_dict[name] = {
                    "name": t.name,
                    "file": str(t.file),
                    "line": t.line,
                    "queue": t.queue,
                    "bind": t.bind,
                    "retry": t.retry,
                    "decorators": t.decorators,
                    "docstring": getattr(t, "docstring", None),
                }
        self._skill_store.save("celery", {
            "summary": {
                "tasks": len(self._tasks),
                "apps": len(self._apps),
            },
            "tasks": tasks_dict,
            "apps": self._apps,
        })

    def get_tools(self) -> list:
        from skills.celery.tools.celery_tools import make_celery_tools
        return make_celery_tools(self)

    def get_cluster_seeders(self, storage, graph) -> list:
        from skills.celery.clusters.task_clusterer import TaskClusterer
        return [TaskClusterer(storage)]

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)

    def index_file(self, tree: ast.Module, path: Path) -> None:
        from skills.celery.parser.task_parser import TaskParser

        tasks, apps = TaskParser().parse(tree, path)
        # Remove old tasks from this file
        file_str = str(path.resolve())
        self._tasks = {
            k: v for k, v in self._tasks.items()
            if str(getattr(v, "file", getattr(v, "_d", {}).get("file", ""))) != file_str
        }
        for t in tasks:
            self._tasks[t.name] = t
        for app in apps:
            if app not in self._apps:
                self._apps.append(app)
        self._persist()
        logger.debug("[celery] indexed %d tasks from %s", len(tasks), path.name)

    def _task_dict(self, t) -> dict:
        if isinstance(t, _DictProxy):
            return t._d
        return {
            "name": t.name,
            "file": str(t.file),
            "line": t.line,
            "queue": t.queue,
            "bind": t.bind,
            "retry": t.retry,
            "decorators": t.decorators,
            "docstring": getattr(t, "docstring", None),
        }

    def list_tasks(self) -> list[dict]:
        return [self._task_dict(t) for t in self._tasks.values()]

    def get_task(self, name: str) -> dict:
        t = self._tasks.get(name)
        if not t:
            # fuzzy match
            nl = name.lower()
            for k, v in self._tasks.items():
                if nl in k.lower():
                    t = v
                    break
        if not t:
            return {"error": f"Task '{name}' not found"}
        return self._task_dict(t)

    def find_tasks_by_queue(self, queue: str) -> list[dict]:
        return [
            self._task_dict(t) for t in self._tasks.values()
            if self._task_dict(t).get("queue") == queue
        ]

    def list_celery_apps(self) -> list[str]:
        return self._apps


class _DictProxy:
    def __init__(self, d: dict):
        self._d = d

    def __getattr__(self, name: str):
        try:
            return self._d[name]
        except KeyError:
            raise AttributeError(name)


SKILL_CLASS = CelerySkill

import ast
import logging
from pathlib import Path

from core.skill_loader.skill_interface import Skill
from core.watcher.change_event import ChangeEvent

logger = logging.getLogger(__name__)


class CelerySkill(Skill):
    name = "celery"
    version = "0.1.0"
    languages = ["python"]
    file_patterns = ["*.py"]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._tasks: dict[str, object] = {}
        self._apps: list[str] = []

    def register(self, core) -> None:
        self._core = core
        from core.watcher.dispatcher import get_registry
        from skills.celery.watchers.celery_watcher import CeleryWatcher

        self._watcher = CeleryWatcher(self)
        get_registry().register(self._watcher.on_file_change)

    def get_tools(self) -> list:
        from skills.celery.tools.celery_tools import make_celery_tools
        return make_celery_tools(self)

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
        for t in tasks:
            self._tasks[t.name] = t
        for app in apps:
            if app not in self._apps:
                self._apps.append(app)
        logger.debug(f"[celery] indexed {len(tasks)} tasks from {path.name}")

    def list_tasks(self) -> list[dict]:
        return [
            {
                "name": t.name,
                "file": str(t.file),
                "line": t.line,
                "queue": t.queue,
                "bind": t.bind,
                "retry": t.retry,
                "decorators": t.decorators,
            }
            for t in self._tasks.values()
        ]

    def get_task(self, name: str) -> dict:
        t = self._tasks.get(name)
        if not t:
            return {"error": f"Task '{name}' not found"}
        return {
            "name": t.name,
            "file": str(t.file),
            "line": t.line,
            "queue": t.queue,
            "bind": t.bind,
            "retry": t.retry,
            "decorators": t.decorators,
            "docstring": t.docstring,
        }

    def find_tasks_by_queue(self, queue: str) -> list[dict]:
        return [t for t in self.list_tasks() if t.get("queue") == queue]

    def list_celery_apps(self) -> list[str]:
        return self._apps


SKILL_CLASS = CelerySkill

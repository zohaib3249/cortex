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
        # Each entry: {var_name, project_name, broker, backend, file, line}
        # Stored as dicts (not just var names) since the upgraded parser
        # emits CeleryApp dataclasses.
        self._apps: list[dict] = []
        # Beat schedule entries, keyed by their name in beat_schedule.
        self._schedules: dict[str, dict] = {}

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
        # Backwards-compat: old `apps` was list[str], new is list[dict].
        raw_apps = data.get("apps", [])
        self._apps = []
        for a in raw_apps:
            if isinstance(a, dict):
                self._apps.append(a)
            elif isinstance(a, str):
                self._apps.append({"var_name": a})
        self._schedules = dict(data.get("schedules") or {})

    def _persist(self) -> None:
        if not self._skill_store:
            return
        tasks_dict = {}
        for name, t in self._tasks.items():
            tasks_dict[name] = self._task_dict(t)
        self._skill_store.save("celery", {
            "summary": {
                "tasks": len(self._tasks),
                "apps": len(self._apps),
                "schedules": len(self._schedules),
                "periodic_tasks": sum(
                    1 for t in tasks_dict.values() if t.get("is_periodic")
                ),
            },
            "tasks": tasks_dict,
            "apps": self._apps,
            "schedules": self._schedules,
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

        # Parser now returns three lists: tasks, apps, schedules.
        tasks, apps, schedules = TaskParser().parse(tree, path)
        file_str = str(path.resolve())
        # Drop entries that previously lived in this file (replaced on
        # re-parse). Same scheme for tasks AND beat-schedules — schedules
        # are tracked by the dict key but we evict by file so a removed
        # `beat_schedule` entry doesn't linger.
        self._tasks = {
            k: v for k, v in self._tasks.items()
            if str(getattr(v, "file", getattr(v, "_d", {}).get("file", ""))) != file_str
        }
        self._schedules = {
            k: v for k, v in self._schedules.items()
            if str(v.get("file", "")) != file_str
        }
        self._apps = [a for a in self._apps if str(a.get("file") or "") != file_str]

        for t in tasks:
            self._tasks[t.name] = t
        for app in apps:
            self._apps.append({
                "var_name": app.var_name,
                "project_name": app.project_name,
                "broker": app.broker,
                "backend": app.backend,
                "file": str(app.file) if app.file else "",
                "line": app.line,
            })
        for s in schedules:
            self._schedules[s.name] = {
                "name": s.name,
                "task": s.task,
                "schedule": s.schedule,
                "args": s.args,
                "kwargs": s.kwargs_repr,
                "file": str(s.file) if s.file else "",
                "line": s.line,
            }
        self._persist()
        logger.debug(
            "[celery] %s: %d task(s), %d schedule(s)",
            path.name, len(tasks), len(schedules),
        )

    def _task_dict(self, t) -> dict:
        """Serialize a CeleryTask (or already-dict proxy) to a JSON-safe
        dict. Includes the retry policy as a nested object and surfaces
        every new field added by the upgraded parser."""
        if isinstance(t, _DictProxy):
            return t._d
        rp = getattr(t, "retry_policy", None)
        retry_policy = None
        if rp is not None:
            retry_policy = {
                "max_retries": getattr(rp, "max_retries", None),
                "default_retry_delay": getattr(rp, "default_retry_delay", None),
                "retry_backoff": getattr(rp, "retry_backoff", None),
                "retry_backoff_max": getattr(rp, "retry_backoff_max", None),
                "retry_jitter": getattr(rp, "retry_jitter", None),
                "autoretry_for": getattr(rp, "autoretry_for", None),
            }
        return {
            "name": t.name,
            "canonical_name": getattr(t, "canonical_name", None),
            "file": str(t.file),
            "line": t.line,
            "queue": t.queue,
            "bind": t.bind,
            "retry": t.retry,
            "retry_policy": retry_policy,
            "time_limit": getattr(t, "time_limit", None),
            "soft_time_limit": getattr(t, "soft_time_limit", None),
            "rate_limit": getattr(t, "rate_limit", None),
            "acks_late": getattr(t, "acks_late", None),
            "priority": getattr(t, "priority", None),
            "is_periodic": getattr(t, "is_periodic", False),
            "schedule": getattr(t, "schedule", None),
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

    def list_celery_apps(self) -> list[dict]:
        """Returns the full app entries (var_name + project_name + broker
        + backend). Old shape was `list[str]` of var names; callers that
        only need names can read `[a['var_name'] for a in result]`."""
        return list(self._apps)

    def list_schedules(self) -> list[dict]:
        """Beat schedule entries (from `app.conf.beat_schedule = {...}`
        or `sender.add_periodic_task(...)` in `@on_after_configure`)."""
        return list(self._schedules.values())


class _DictProxy:
    def __init__(self, d: dict):
        self._d = d

    def __getattr__(self, name: str):
        try:
            return self._d[name]
        except KeyError:
            raise AttributeError(name)


SKILL_CLASS = CelerySkill

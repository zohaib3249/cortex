from core.skill_loader.skill_interface import Skill
from core.watcher.change_event import ChangeEvent


class PythonSkill(Skill):
    name = "python"
    version = "0.1.0"
    languages = ["python"]
    file_patterns = ["*.py"]

    def __init__(self):
        self._core = None
        self._watcher = None
        self._enricher = None

    def register(self, core) -> None:
        self._core = core

        from core.watcher.dispatcher import get_registry
        from skills.python.watchers.python_watcher import PythonWatcher
        from pathlib import Path

        repo_path = core.config.repo_path if hasattr(core, "config") else Path(".")

        self._watcher = PythonWatcher(repo_path)
        get_registry().register(self._watcher.on_file_change)

    def get_tools(self) -> list:
        if self._core is None or not hasattr(self._core, "_storage"):
            return []
        from skills.python.tools.python_tools import make_python_tools
        storage = self._core._storage
        return make_python_tools(storage)

    def get_enrichers(self) -> list:
        return [self._enricher] if self._enricher else []

    async def on_file_change(self, event: ChangeEvent) -> None:
        if self._watcher:
            await self._watcher.on_file_change(event)

    def health_check(self) -> bool:
        return True

    def stop(self) -> None:
        if self._watcher:
            from core.watcher.dispatcher import get_registry
            get_registry().unregister(self._watcher.on_file_change)


SKILL_CLASS = PythonSkill

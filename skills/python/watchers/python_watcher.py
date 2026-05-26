import logging
from pathlib import Path
from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)


class PythonWatcher:
    """
    Reacts to Python-specific file change patterns:
    - requirements.txt / pyproject.toml changes → log dependency change
    - __init__.py changes → flag package structure change
    """

    def __init__(self, repo_path: Path):
        self._repo = repo_path

    async def on_file_change(self, event: ChangeEvent) -> None:
        name = event.path.name

        if name in ("requirements.txt", "requirements-dev.txt", "pyproject.toml", "setup.cfg", "setup.py"):
            logger.info(f"[python] dependency file changed: {event.path.name}")
            return

        if name == "__init__.py":
            logger.debug(f"[python] package structure changed: {event.path.parent}")
            return

import ast
import logging
from pathlib import Path

from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)


class CeleryWatcher:
    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        if event.path.suffix != ".py":
            return
        if event.type == ChangeType.DELETED:
            path = event.path.resolve()
            self._skill._tasks = {
                k: v for k, v in self._skill._tasks.items() if Path(v.file).resolve() != path
            }
            return
        try:
            source = event.path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source, filename=str(event.path))
        except (OSError, SyntaxError):
            return
        if not self._looks_like_celery(tree, event.path.name):
            return
        self._skill.index_file(tree, event.path)

    def _looks_like_celery(self, tree: ast.Module, name: str) -> bool:
        if "task" in name.lower() or "celery" in name.lower():
            return True
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if "celery" in node.module:
                    return True
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "celery" in (alias.name or ""):
                        return True
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for dec in node.decorator_list:
                    n = getattr(dec, "id", None) or getattr(getattr(dec, "attr", None), "__str__", lambda: "")()
                    if isinstance(dec, ast.Attribute) and dec.attr in ("task", "shared_task"):
                        return True
                    if isinstance(dec, ast.Name) and dec.id in ("task", "shared_task"):
                        return True
        return False

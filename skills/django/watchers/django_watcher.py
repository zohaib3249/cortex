import ast
import logging
from pathlib import Path
from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)


class DjangoWatcher:
    """
    Detects Django-specific file change patterns and triggers
    the right Django parsers.
    """

    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        path = event.path
        name = path.name

        if event.type == ChangeType.DELETED:
            await self._skill.on_file_deleted(event)
            return

        if not path.suffix == ".py":
            return

        if "migrations" in path.parts:
            logger.debug(f"[django] migration changed: {path.name}")
            return

        try:
            source = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source, filename=str(path))
        except (OSError, SyntaxError):
            return

        if self._looks_like_models(tree, name):
            self._skill.index_models(tree, path)

        if self._looks_like_serializers(tree, name):
            self._skill.index_serializers(tree, path)

        if self._looks_like_views(tree, name):
            self._skill.index_viewsets(tree, path)

        if self._looks_like_urls(tree, name):
            self._skill.index_urls(tree, path)

        if self._looks_like_signals(tree, name):
            self._skill.index_signals(tree, path)

    def _looks_like_models(self, tree: ast.Module, name: str) -> bool:
        if "model" in name.lower():
            return True
        return self._has_import(tree, "django.db.models") or self._has_import(tree, "django.db")

    def _looks_like_serializers(self, tree: ast.Module, name: str) -> bool:
        if "serial" in name.lower():
            return True
        return self._has_import(tree, "rest_framework.serializers") or self._has_import(tree, "rest_framework")

    def _looks_like_views(self, tree: ast.Module, name: str) -> bool:
        if any(kw in name.lower() for kw in ("view", "api")):
            return True
        return (self._has_import(tree, "rest_framework.viewsets")
                or self._has_import(tree, "rest_framework.views")
                or self._has_import(tree, "django.views"))

    def _looks_like_urls(self, tree: ast.Module, name: str) -> bool:
        return "url" in name.lower() or self._has_assign(tree, "urlpatterns")

    def _looks_like_signals(self, tree: ast.Module, name: str) -> bool:
        if "signal" in name.lower():
            return True
        return self._has_import(tree, "django.db.models.signals") or self._has_import(tree, "django.dispatch")

    def _has_import(self, tree: ast.Module, module: str) -> bool:
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(module):
                return True
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(module):
                        return True
        return False

    def _has_assign(self, tree: ast.Module, name: str) -> bool:
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == name:
                        return True
        return False

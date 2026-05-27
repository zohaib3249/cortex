"""Filesystem watcher for Flutter/Dart files and pubspec.yaml."""

import logging
from pathlib import Path

from core.watcher.change_event import ChangeEvent, ChangeType

logger = logging.getLogger(__name__)

_DART_SIGNALS = frozenset({
    "StatelessWidget", "StatefulWidget", "HookWidget", "ConsumerWidget",
    "Bloc", "Cubit", "ChangeNotifier", "StateNotifier", "Notifier",
    "AsyncNotifier", "GetxController",
    "dio.get(", "dio.post(", "http.get(", "http.post(",
    "@GET(", "@POST(", "@PUT(", "@DELETE(", "@PATCH(",
    "GoRouter", "AutoRouter", "MaterialApp", "Scaffold",
    "const ", "static const",
})


class FlutterWatcher:
    def __init__(self, skill):
        self._skill = skill

    async def on_file_change(self, event: ChangeEvent) -> None:
        path = event.path

        # Handle pubspec.yaml
        if path.name == "pubspec.yaml":
            if event.type == ChangeType.DELETED:
                return
            try:
                source = path.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                logger.debug("flutter watcher pubspec read error: %s", e)
                return
            self._skill.index_pubspec(path, source)
            return

        # Handle .dart files
        if path.suffix != ".dart":
            return

        # Skip generated, build, and cache directories
        parts = set(path.parts)
        if parts & {".dart_tool", "build", ".pub-cache", ".pub", "generated"}:
            return
        if path.name.endswith(".g.dart") or path.name.endswith(".freezed.dart"):
            return  # auto-generated — skip

        if event.type == ChangeType.DELETED:
            self._skill.remove_file(path)
            return

        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.debug("flutter watcher read error: %s", e)
            return

        if not self._looks_like_flutter(source):
            return

        self._skill.index_file(path, source)

    def _looks_like_flutter(self, source: str) -> bool:
        if "package:flutter/" in source or "dart:" in source:
            return True
        if any(sig in source for sig in _DART_SIGNALS):
            return True
        return False

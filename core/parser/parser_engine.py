import logging
from pathlib import Path

from .ast_parser import PythonAstParser
from .treesitter_parser import TreeSitterParser
from .incremental_parser import IncrementalParser
from .language_registry import language_for
from .parse_result import ParseResult

logger = logging.getLogger(__name__)


class ParserEngine:
    def __init__(self):
        self._py = PythonAstParser()
        self._ts = TreeSitterParser()
        self._incremental = IncrementalParser()
        self._cache: dict[Path, ParseResult] = {}

    def parse(self, path: Path) -> ParseResult | None:
        language = language_for(path)
        if language is None:
            return None

        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.error(f"cannot read {path}: {e}")
            return None

        if language == "python":
            result = self._py.parse(path, source)
        else:
            result = self._ts.parse(path, source, language)

        if not result.ok:
            logger.warning(f"parse error in {path}: {result.parse_error}")

        old = self._cache.get(path)
        added, removed, changed = self._incremental.diff(old, result)
        result.incremental = (added, removed, changed)  # type: ignore[attr-defined]

        self._cache[path] = result
        return result

    def evict(self, path: Path) -> None:
        self._cache.pop(path, None)

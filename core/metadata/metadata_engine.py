import logging
import time
from pathlib import Path

from core.parser.parse_result import ParseResult
from .extractor import MetadataExtractor
from .diff_engine import DiffEngine
from .cache import MetadataCache
from .indexer import Indexer
from .models import FileMetadata, MetadataDiff

logger = logging.getLogger(__name__)


class MetadataEngine:
    def __init__(self, storage_manager, graph_engine=None):
        self._extractor = MetadataExtractor()
        self._diff = DiffEngine()
        self._cache = MetadataCache()
        self._indexer = Indexer(storage_manager)
        self._graph = graph_engine

    def process(self, result: ParseResult) -> MetadataDiff | None:
        if not result.ok:
            return None

        new_meta = self._extractor.extract(result)
        new_meta.last_indexed = time.time()

        old_meta = self._cache.get(result.file_path)
        diff = self._diff.diff(old_meta, new_meta)

        if diff.has_changes or old_meta is None:
            self._indexer.index(new_meta)
            self._cache.put(new_meta)
            if self._graph is not None:
                self._graph.updater.apply(new_meta, diff)
            logger.debug(
                f"indexed {result.file_path.name}: "
                f"+{len(diff.added_classes)}cls +{len(diff.added_methods)}fn"
            )

        return diff

    def remove_file(self, path: Path) -> None:
        self._cache.evict(path)
        self._indexer.remove(path)
        if self._graph is not None:
            self._graph.updater.remove_file(str(path))

    def get_cached(self, path: Path) -> FileMetadata | None:
        return self._cache.get(path)

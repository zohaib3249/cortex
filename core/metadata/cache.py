from collections import OrderedDict
from pathlib import Path
from .models import FileMetadata


class MetadataCache:
    """LRU in-memory cache for hot FileMetadata objects."""

    def __init__(self, max_size: int = 256):
        self._max = max_size
        self._store: OrderedDict[Path, FileMetadata] = OrderedDict()

    def get(self, path: Path) -> FileMetadata | None:
        if path not in self._store:
            return None
        self._store.move_to_end(path)
        return self._store[path]

    def put(self, meta: FileMetadata) -> None:
        if meta.path in self._store:
            self._store.move_to_end(meta.path)
        self._store[meta.path] = meta
        if len(self._store) > self._max:
            self._store.popitem(last=False)

    def evict(self, path: Path) -> None:
        self._store.pop(path, None)

    def __len__(self) -> int:
        return len(self._store)

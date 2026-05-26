import logging
from .models import FileMetadata

logger = logging.getLogger(__name__)


class Indexer:
    """Writes FileMetadata to persistent storage."""

    def __init__(self, storage_manager):
        self._storage = storage_manager

    def index(self, meta: FileMetadata) -> None:
        try:
            with self._storage._db.atomic():
                self._storage.symbols.upsert_file_metadata(meta)
                self._storage.symbols.sync_refs(meta)
        except Exception as e:
            logger.error(f"indexer error for {meta.path}: {e}", exc_info=True)

    def remove(self, path) -> None:
        try:
            with self._storage._db.atomic():
                self._storage.symbols.delete_file(path)
        except Exception as e:
            logger.error(f"indexer remove error for {path}: {e}", exc_info=True)

import logging
from core.daemon.bootstrap import StorageConfig
from .adapters.sqlite_adapter import SqliteAdapter
from .repositories.symbol_repository import SymbolRepository
from .repositories.file_repository import FileRepository
from .repositories.cluster_repository import ClusterRepository

logger = logging.getLogger(__name__)


class StorageManager:
    def __init__(self, config: StorageConfig):
        self._config = config
        self._db = SqliteAdapter(config.metadata_db)
        self.symbols: SymbolRepository | None = None
        self.files: FileRepository | None = None
        self.clusters: ClusterRepository | None = None

    async def initialize(self) -> None:
        self._db.initialize()
        self.symbols = SymbolRepository(self._db)
        self.files = FileRepository(self._db)
        self.clusters = ClusterRepository(self._db)
        logger.info("storage manager ready")

    def stop(self) -> None:
        self._db.close()
        logger.info("storage closed")

    def stats(self) -> dict:
        if self.symbols is None:
            return {}
        return {
            "files": self.symbols.count_files(),
            "symbols": self.symbols.count_symbols(),
        }

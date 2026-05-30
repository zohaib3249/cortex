"""Runtime core object passed to skills on registration."""

from core.daemon.bootstrap import CortexConfig


class LoaderCore:
    def __init__(
        self,
        config: CortexConfig,
        storage_manager,
        graph_engine,
        *,
        passive: bool = False,
    ):
        self.config = config
        self._storage = storage_manager
        self._graph_engine = graph_engine
        # `passive=True` is set by `cortex serve` when it detects another
        # cortex process already owns this repo (the daemon spawned by
        # `cortex start`). Skills that read this flag should:
        #   - skip dispatcher registration (no watcher in serve mode)
        #   - skip graph replay (daemon already populated it)
        #   - skip any write to skill_blob / structured tables
        # In-memory state is still loaded from skill_blob so MCP tool
        # handlers can answer queries; the daemon's writes flow back to
        # this serve process via shared SQLite.
        self.passive = passive

"""Runtime core object passed to skills on registration."""

from core.daemon.bootstrap import CortexConfig


class LoaderCore:
    def __init__(self, config: CortexConfig, storage_manager, graph_engine):
        self.config = config
        self._storage = storage_manager
        self._graph_engine = graph_engine

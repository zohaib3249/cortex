"""Clusterer abstract base.

Every clusterer answers two questions:
  1. What are my seeds? (entry points to start expansion from)
  2. Given a seed, who belongs in the same cluster?

The orchestrator handles persistence, cohesion scoring, and event emission.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterable

from core.clusters.cluster_models import Cluster, ClusterMember


@dataclass
class Seed:
    """One entry point a clusterer wants to expand from."""

    name: str               # human-readable cluster name, e.g. "POST /api/users/"
    entry_node_id: str      # graph node id, e.g. "exec:/abs/path.py:create_user"
    framework: str | None = None
    kind: str | None = None     # cluster `kind` column: 'url_flow' | 'viewset' | 'celery_task' | 'apiview' | 'model_usage' | 'orphan_root' | ...
    file: str | None = None     # absolute file path of the entry, used by the hierarchy builder for app-parent assignment


class Clusterer(ABC):
    """Abstract interface every clusterer implements."""

    cluster_type: str  # one of ClusterType values

    @abstractmethod
    def seeds(self) -> Iterable[Seed]:
        """Yield seeds. Cheap; called every full sweep."""

    @abstractmethod
    def expand(self, seed: Seed) -> list[ClusterMember]:
        """Given a seed, return the members of its cluster.
        Implementations enforce their own caps (members, depth, time)."""

    def build(self, seed: Seed) -> Cluster:
        """Default builder: call expand(), wrap in a Cluster header."""
        members = self.expand(seed)
        return Cluster(
            id=None,
            name=seed.name,
            type=self.cluster_type,
            framework=seed.framework,
            entry_point=seed.entry_node_id,
            members=members,
        )

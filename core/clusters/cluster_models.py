"""Cluster value types — return shapes for ClusterRepository.

These are NOT ORM models. They mirror the pattern in `core/metadata/models.py`:
plain dataclasses that the repository fills from raw SQLite rows and returns
to callers. The DB schema is the source of truth (see `clusters_schema.sql`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ClusterType(str, Enum):
    """Kinds of clusters Cortex builds. Stored as TEXT in the `clusters.type`
    column; keep these strings stable — they are part of the DB contract."""

    EXECUTION = "execution"   # BFS from an entry point (URL, route, task)
    PATTERN = "pattern"       # Structural fingerprint match (ViewSet layer, Service layer)
    CHANGE = "change"         # Git co-change set


@dataclass
class ClusterMember:
    """One symbol participating in a cluster."""

    symbol: str               # qualified name, e.g. "UserService.create_user"
    file: str                 # absolute path
    role: str | None = None   # 'entry' | 'view' | 'serializer' | 'model' | 'task' | …


@dataclass
class Cluster:
    """A named, typed group of symbols built by one of the clusterers."""

    id: int | None
    name: str
    type: str                 # ClusterType value
    framework: str | None = None
    cohesion_score: float = 0.0
    entry_point: str | None = None
    last_updated: float = 0.0
    member_count: int = 0
    members: list[ClusterMember] = field(default_factory=list)
    # v3 hierarchy:
    parent_id: int | None = None      # FK to clusters.id; None = root
    level: str = "feature"            # 'project' | 'app' | 'feature'
    kind: str | None = None           # e.g. 'url_flow' | 'viewset' | 'celery_task'

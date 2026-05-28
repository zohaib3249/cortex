"""Pattern clusterer — one cluster per (pattern × framework).

Reads `core/clusters/patterns.json` (shared with redundancy_tools.get_pattern)
and runs `SymbolRepository.deep_search` (existing tool) with the pattern's
fingerprint filters. Each pattern that matches at least one symbol in the
repo becomes one cluster.

Cheap and deterministic — no graph BFS, no string fuzzing. Triggered the
same way as ExecutionClusterer (full sweep + partial updates on file
change), but only for patterns whose filters could match the changed file.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from pathlib import Path

from core.clusters.cluster_models import ClusterMember, ClusterType
from core.clusters.clusterers.base import Clusterer, Seed

logger = logging.getLogger(__name__)

_PATTERNS_PATH = Path(__file__).parent.parent / "patterns.json"
_MEMBER_CAP = 50


class PatternClusterer(Clusterer):
    cluster_type = ClusterType.PATTERN.value

    def __init__(self, storage):
        self._storage = storage
        self._manifest: dict = {}
        try:
            self._manifest = json.loads(_PATTERNS_PATH.read_text(encoding="utf-8"))
        except Exception as e:
            logger.warning("patterns.json unavailable: %s", e)

    def seeds(self) -> Iterable[Seed]:
        for name, spec in self._manifest.items():
            yield Seed(
                name=_display_name(name),
                entry_node_id=f"pattern:{name}",
                framework=spec.get("framework"),
            )

    def expand(self, seed: Seed) -> list[ClusterMember]:
        symbols = getattr(self._storage, "symbols", None)
        if symbols is None or not hasattr(symbols, "deep_search"):
            return []
        # entry_node_id is `pattern:<key>` — recover the key.
        key = seed.entry_node_id.split(":", 1)[1] if ":" in seed.entry_node_id else seed.entry_node_id
        spec = self._manifest.get(key)
        if spec is None:
            return []
        search_args = dict(spec.get("search") or {})
        # cap rows
        search_args.setdefault("per_page", _MEMBER_CAP)
        search_args.setdefault("page", 1)
        try:
            result = symbols.deep_search(**search_args)
        except Exception as e:
            logger.debug("pattern_clusterer deep_search(%s) failed: %s", key, e)
            return []

        rows = (
            result.get("results")
            if isinstance(result, dict)
            else (result if isinstance(result, list) else [])
        )
        members: list[ClusterMember] = []
        for row in (rows or [])[:_MEMBER_CAP]:
            if not isinstance(row, dict):
                continue
            sym = row.get("name") or row.get("symbol")
            file_path = row.get("file") or row.get("path")
            if not sym or not file_path:
                continue
            members.append(ClusterMember(
                symbol=sym,
                file=file_path,
                role=row.get("kind") or "member",
            ))
        return members


def _display_name(key: str) -> str:
    """Human-readable cluster name from the manifest key."""
    return key.replace("_", " ").title()

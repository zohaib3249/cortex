"""Change clusterer — files that consistently change together in git.

Builds the pairwise co-change matrix from `git log`, finds connected
components above a co-change threshold, materializes one cluster per
component.

Strictly opt-in. The orchestrator only calls this when
`[clusters] change = true` AND a one-shot `analyze_git()` has been
invoked (either via `cortex clusters analyze-git` or the optional
daemon-start hook).
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Iterable

from core.clusters.cluster_models import ClusterMember, ClusterType
from core.clusters.clusterers.base import Clusterer, Seed
from core.clusters.git_history import iter_commit_files

logger = logging.getLogger(__name__)

# Files must co-change at least this many times to be considered linked.
_MIN_COCHANGE = 3
# Hard cap on the co-occurrence Counter to avoid blowing up on huge histories.
_PAIR_CAP = 50_000
# Cap on members per cluster.
_MEMBER_CAP = 50


class ChangeClusterer(Clusterer):
    cluster_type = ClusterType.CHANGE.value

    def __init__(self, repo_path: str, *, since_days: int | None = 90):
        self._repo_path = repo_path
        self._since_days = since_days
        # Computed lazily by analyze() and cached for seeds()/expand().
        self._components: list[list[str]] = []
        self._analyzed = False

    def analyze(self) -> None:
        """One-shot analysis. Safe to call multiple times — recomputes."""
        pairs: Counter[tuple[str, str]] = Counter()
        for files in iter_commit_files(
            self._repo_path,
            since_days=self._since_days,
        ):
            files = sorted(set(files))
            if len(files) < 2:
                continue
            for i in range(len(files)):
                for j in range(i + 1, len(files)):
                    pairs[(files[i], files[j])] += 1
                    if len(pairs) > _PAIR_CAP:
                        # Drop the bottom 25% of the heap to make room.
                        # Counter doesn't have an LRU eviction; we trim the
                        # least-frequent pairs.
                        for k, _ in sorted(pairs.items(), key=lambda x: x[1])[: len(pairs) // 4]:
                            del pairs[k]

        adjacency: dict[str, set[str]] = defaultdict(set)
        for (a, b), n in pairs.items():
            if n < _MIN_COCHANGE:
                continue
            adjacency[a].add(b)
            adjacency[b].add(a)
        self._components = _connected_components(adjacency)
        self._analyzed = True
        logger.info(
            "change clusterer: %d components (>=%d co-changes) from %d pairs",
            len(self._components), _MIN_COCHANGE, len(pairs),
        )

    def seeds(self) -> Iterable[Seed]:
        if not self._analyzed:
            self.analyze()
        for idx, comp in enumerate(self._components):
            if not comp:
                continue
            yield Seed(
                name=_component_name(comp),
                entry_node_id=f"change:{idx}",
                framework=None,
            )

    def expand(self, seed: Seed) -> list[ClusterMember]:
        if not self._analyzed:
            return []
        try:
            idx = int(seed.entry_node_id.split(":", 1)[1])
        except (ValueError, IndexError):
            return []
        if idx < 0 or idx >= len(self._components):
            return []
        files = self._components[idx][:_MEMBER_CAP]
        return [
            ClusterMember(symbol=_basename(f), file=f, role="cochange")
            for f in files
        ]


# ── helpers ────────────────────────────────────────────────────────────


def _connected_components(adjacency: dict[str, set[str]]) -> list[list[str]]:
    """Union-find over the adjacency map. Returns one list per component."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for a, neighbors in adjacency.items():
        parent.setdefault(a, a)
        for b in neighbors:
            parent.setdefault(b, b)
            union(a, b)

    groups: dict[str, list[str]] = defaultdict(list)
    for node in parent:
        groups[find(node)].append(node)
    return [sorted(g) for g in groups.values() if len(g) >= 2]


def _component_name(files: list[str]) -> str:
    """Use the dominant top-dir + member count as the cluster name."""
    top_counts: Counter[str] = Counter()
    for f in files:
        parts = [p for p in f.split("/") if p]
        if parts:
            top_counts[parts[0]] += 1
    if not top_counts:
        return f"co-change set ({len(files)} files)"
    top = top_counts.most_common(1)[0][0]
    return f"co-change: {top} ({len(files)} files)"


def _basename(path: str) -> str:
    return path.rsplit("/", 1)[-1] or path

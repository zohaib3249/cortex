"""Cluster orchestrator — coordinates clusterers, persistence, and events.

Two entry points:
  - rebuild_all(): full sweep, used at daemon start and after a full reindex.
  - rebuild_for_file(file_path): incremental, called by the worker on
    SYMBOLS_UPDATED. Re-evaluates only clusters touching that file.

Both paths batch ClusterRepository writes via begin_batch/end_batch so the
SQLite RLock is held for one bounded period.

Cluster type registration is config-aware: we instantiate only the
clusterers enabled in `cortex.toml [clusters]`.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict

from core.clusters.cluster_models import Cluster, ClusterType
from core.clusters.clusterers.base import Clusterer
from core.clusters.clusterers.execution_clusterer import ExecutionClusterer
from core.clusters.clusterers.pattern_clusterer import PatternClusterer
from core.clusters.clusterers.change_clusterer import ChangeClusterer
from core.clusters.events import CLUSTERS_REBUILT, CLUSTER_UPDATED
from core.clusters.hierarchy_builder import HierarchyBuilder
from core.http.event_bus import get_bus

logger = logging.getLogger(__name__)

# Rate-limit per-cluster updates so we never flood the bus.
_PUBLISH_INTERVAL_S = 5.0


class ClusterOrchestrator:
    def __init__(self, *, storage, graph, config, skill_loader=None):
        self._storage = storage
        self._graph = graph
        self._config = config
        self._skill_loader = skill_loader
        self._last_publish: dict[int, float] = {}
        self._clusterers: list[Clusterer] = self._build_clusterers()

    def _hydrate_graph_from_skills(self) -> None:
        """Re-emit URL / COMPONENT / class-API nodes from each skill's
        persisted state before a sweep. Defensive: covers the case where
        a recent `cortex reindex` called `graph.reset_for_reindex()` and
        the skill pass either didn't run or didn't finish before this
        rebuild started.

        Skip if the graph already has URL/COMPONENT nodes — the skills
        already replayed (typically at skill_loader.load_all() time) so
        we don't pay the cost twice.

        Each skill exposes `_replay_persisted_to_graph()` (Django + Next.js
        today) — best-effort; skills without the method are silently
        skipped, exceptions are caught and logged.
        """
        if self._skill_loader is None:
            return
        # Cheap pre-check — if URL or COMPONENT nodes already exist, the
        # skill replays already ran and we don't need to re-fire them.
        try:
            for n in self._graph._storage.all_nodes():
                t = n.type.value if hasattr(n.type, "value") else n.type
                if t in ("url", "component"):
                    return
        except Exception:
            pass

        registry = getattr(self._skill_loader, "registry", None)
        if registry is None:
            return
        try:
            skills = list(registry.all())
        except Exception:
            return
        for skill in skills:
            fn = getattr(skill, "_replay_persisted_to_graph", None)
            if not callable(fn):
                continue
            try:
                fn()
            except Exception as e:
                name = getattr(skill, "name", skill.__class__.__name__)
                logger.debug("skill %s replay failed: %s", name, e)

    def _build_clusterers(self) -> list[Clusterer]:
        cfg = self._config.clusters
        out: list[Clusterer] = []
        if cfg.execution:
            # Pass storage so the clusterer can pull decorator-driven seeds
            # (click commands, celery tasks, signal receivers, …) in addition
            # to URL/COMPONENT graph nodes.
            out.append(ExecutionClusterer(self._graph, storage=self._storage))
        if cfg.pattern:
            out.append(PatternClusterer(self._storage))
        if cfg.change:
            # repo_path comes from the global CortexConfig, not [clusters].
            repo_path = getattr(self._config, "repo_path", ".")
            out.append(ChangeClusterer(
                str(repo_path),
                since_days=cfg.git_history_days,
            ))
        # Skill-contributed seeders — Django adds viewset/apiview/model_usage,
        # Celery adds task. Core never imports these directly; the skill
        # opts in via Skill.get_cluster_seeders().
        if self._skill_loader is not None:
            registry = getattr(self._skill_loader, "registry", None)
            if registry is not None:
                try:
                    skills = list(registry.all())
                except Exception:
                    skills = []
                for skill in skills:
                    fn = getattr(skill, "get_cluster_seeders", None)
                    if not callable(fn):
                        continue
                    try:
                        for clusterer in fn(self._storage, self._graph) or []:
                            out.append(clusterer)
                    except Exception as e:
                        name = getattr(skill, "name", skill.__class__.__name__)
                        logger.debug("skill %s seeders failed: %s", name, e)
        return out

    # ── full sweep ─────────────────────────────────────────────────────

    def rebuild_all(self) -> dict:
        """Wipe and rebuild every cluster of every enabled type.
        Returns a stats dict for logging / event payload."""
        started = time.monotonic()
        # Hydrate the graph from skill JSON first. Cheap, idempotent, and
        # catches the post-reindex case where reset_for_reindex() cleared
        # URL/COMPONENT nodes that only get re-added by skill enrichers.
        self._hydrate_graph_from_skills()
        # Persist the hydrated graph snapshot so URL/COMPONENT nodes survive
        # process exit (CLI rebuild) or daemon restart. Without this the
        # next process starts with an empty graph again and the cycle repeats.
        try:
            self._graph._storage.maybe_persist_snapshot(force=True)
        except Exception as e:
            logger.debug("graph snapshot save failed: %s", e)
        repo = self._storage.clusters
        type_breakdown: dict[str, int] = defaultdict(int)
        total = 0

        repo.begin_batch()
        try:
            # Multiple clusterers can share a `cluster_type` (e.g. Django's
            # viewset / apiview / model-usage and Celery's task all emit
            # 'execution'). Wipe each TYPE exactly once up front, otherwise
            # the second clusterer's `delete_all_of_type` erases the first
            # clusterer's freshly written rows.
            wiped_types: set[str] = set()
            for clusterer in self._clusterers:
                ctype = clusterer.cluster_type
                if ctype in wiped_types:
                    continue
                wiped = repo.delete_all_of_type(ctype)
                wiped_types.add(ctype)
                logger.info("wiped type=%s (%d stale)", ctype, wiped)

            for clusterer in self._clusterers:
                logger.info("rebuilding from clusterer=%s", clusterer.__class__.__name__)
                for seed in clusterer.seeds():
                    try:
                        cluster = clusterer.build(seed)
                    except Exception as e:
                        logger.warning("clusterer %s seed %s failed: %s",
                                       clusterer.cluster_type, seed.name, e)
                        continue
                    # A "cluster of one" is just a symbol — not worth storing.
                    # Cuts the orphan-root noise without losing real flows.
                    if len(cluster.members) < 2:
                        continue
                    # Propagate the seed's kind (url_flow / viewset / ...)
                    # onto the cluster header so the tree UI can group.
                    if seed.kind:
                        cluster.kind = seed.kind
                    cluster.cohesion_score = _cohesion_score(cluster)
                    # parent_id is filled in by the hierarchy pass below.
                    repo.upsert(cluster)
                    type_breakdown[cluster.kind or clusterer.cluster_type] += 1
                    total += 1

            # Hierarchy pass — runs inside the same batch envelope so the
            # project/app upserts and the feature reparenting commit together.
            hierarchy_stats: dict = {}
            try:
                hierarchy_stats = HierarchyBuilder(
                    storage=self._storage,
                    config=self._config,
                    skill_loader=self._skill_loader,
                ).build()
            except Exception as e:
                logger.warning("hierarchy build failed: %s", e)
        finally:
            repo.end_batch()

        duration_ms = int((time.monotonic() - started) * 1000)
        logger.info(
            "cluster sweep complete: total=%d types=%s duration_ms=%d",
            total, dict(type_breakdown), duration_ms,
        )
        payload = {
            "count": total,
            "type_breakdown": dict(type_breakdown),
            "duration_ms": duration_ms,
            "hierarchy": hierarchy_stats,
        }
        try:
            get_bus().publish(CLUSTERS_REBUILT, payload)
        except Exception as e:
            logger.debug("CLUSTERS_REBUILT publish failed: %s", e)
        return payload

    # ── incremental ────────────────────────────────────────────────────

    def rebuild_for_file(self, file_path: str) -> int:
        """Re-evaluate clusters touching `file_path`. Returns count of
        clusters updated."""
        repo = self._storage.clusters
        affected_ids = repo.clusters_touching_file(file_path)
        if not affected_ids:
            # File is in no cluster yet. We don't expand here in Phase 1 —
            # a new entry-point-bearing file will be picked up by the next
            # full sweep (or by an explicit `cortex clusters rebuild`).
            return 0

        updated = 0
        repo.begin_batch()
        try:
            for cid in affected_ids:
                old = repo.get(cid, with_members=False)
                if old is None or old.entry_point is None:
                    continue
                clusterer = self._clusterer_for(old.type)
                if clusterer is None:
                    continue
                # Re-expand using the stored entry point. Construct a Seed
                # with the previous name/framework so the rebuild is stable.
                from core.clusters.clusterers.base import Seed
                seed = Seed(
                    name=old.name,
                    entry_node_id=old.entry_point,
                    framework=old.framework,
                )
                rebuilt = clusterer.build(seed)
                if not rebuilt.members:
                    # Entry point no longer reaches anything (file deleted etc.)
                    repo.delete(cid)
                    self._publish_update(cid, old.name, old.type, 0)
                    updated += 1
                    continue
                rebuilt.id = cid
                rebuilt.cohesion_score = _cohesion_score(rebuilt)
                # Critical: preserve hierarchy fields from the old row.
                # The rebuilt Cluster defaults parent_id=None / level='feature',
                # which would otherwise wipe the work the HierarchyBuilder did
                # at the last full sweep every time a watched file changes.
                rebuilt.parent_id = old.parent_id
                rebuilt.level = old.level or "feature"
                rebuilt.kind = old.kind or rebuilt.kind
                repo.upsert(rebuilt)
                self._publish_update(cid, rebuilt.name, rebuilt.type, len(rebuilt.members))
                updated += 1
        finally:
            repo.end_batch()
        return updated

    def _clusterer_for(self, cluster_type: str) -> Clusterer | None:
        for c in self._clusterers:
            if c.cluster_type == cluster_type:
                return c
        return None

    def _publish_update(self, cid: int, name: str, type_: str, member_count: int) -> None:
        """Rate-limited per-cluster publish."""
        now = time.monotonic()
        last = self._last_publish.get(cid, 0.0)
        if (now - last) < _PUBLISH_INTERVAL_S:
            return
        self._last_publish[cid] = now
        try:
            get_bus().publish(CLUSTER_UPDATED, {
                "id": cid, "name": name, "type": type_, "member_count": member_count,
            })
        except Exception as e:
            logger.debug("CLUSTER_UPDATED publish failed: %s", e)


# ── helpers ────────────────────────────────────────────────────────────


def _cohesion_score(cluster: Cluster) -> float:
    """Deterministic cohesion: fraction of members in the dominant top-dir.

    Definition: pick the top-level directory under repo root that the most
    members live in; score = that count / total members. Range [0, 1].
    No ML, no thresholds, no I/O.
    """
    if not cluster.members:
        return 0.0
    counts: dict[str, int] = defaultdict(int)
    for m in cluster.members:
        top = _top_dir(m.file)
        counts[top] += 1
    dominant = max(counts.values())
    return round(dominant / len(cluster.members), 3)


def _top_dir(path: str) -> str:
    """Return the first significant directory of a path. We use the second
    component when the path is absolute (skipping the leading /), and the
    first component otherwise — a simple, stable bucket."""
    if not path:
        return ""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return ""
    if path.startswith("/") and len(parts) >= 2:
        return parts[1]
    return parts[0]

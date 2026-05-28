"""Hierarchy builder — Phase A5.

Three-level cluster tree:

  project   ← one synthetic root, name = project_name
    └── app   ← one per detected Django/Next.js/etc. app
          └── feature   ← all existing seeded clusters (viewset, url_flow, …)

The orchestrator calls `build()` at the end of `rebuild_all()`. We do NOT
delete pre-existing feature clusters here — they were just written by the
sweep. We only:

  1. Upsert a single project-root cluster (level='project').
  2. Resolve app paths from `cortex.toml [clusters] apps` if non-empty,
     otherwise union each loaded skill's `discover_apps()`.
  3. Upsert one cluster per app (level='app', kind='app').
  4. For every level='feature' row, decide its parent by matching the
     cluster's entry-point file (or its first member's file) against the
     app paths. Unmatched features parent to the project root — best-effort,
     per user spec: "every feature cluster MUST have an app parent: its
     okay to if any folder/app/file dose not then its okay".

All writes go through ClusterRepository so they participate in the
batch/commit envelope. The hierarchy pass is cheap: O(apps + features),
no graph walking, no I/O beyond SQLite.
"""

from __future__ import annotations

import logging
from pathlib import Path

from core.clusters.cluster_models import Cluster

logger = logging.getLogger(__name__)


class HierarchyBuilder:
    def __init__(self, *, storage, config, skill_loader=None):
        self._storage = storage
        self._config = config
        self._skill_loader = skill_loader

    # ── public entry point ─────────────────────────────────────────────

    def build(self) -> dict:
        """Run the hierarchy pass. Caller is responsible for batch mode
        (orchestrator already holds begin_batch / end_batch around the
        sweep). Returns a small stats dict for logging."""
        repo = self._storage.clusters

        project_id = self._upsert_project_root(repo)
        app_clusters = self._resolve_apps()
        app_id_by_path = self._upsert_app_clusters(repo, project_id, app_clusters)
        feature_count, matched_count = self._reparent_features(
            repo, project_id, app_id_by_path
        )

        stats = {
            "project_id": project_id,
            "apps": len(app_id_by_path),
            "features": feature_count,
            "features_matched": matched_count,
        }
        logger.info(
            "hierarchy built: %d app(s), %d feature(s) (%d matched to an app)",
            stats["apps"], stats["features"], stats["features_matched"],
        )
        return stats

    # ── project root ───────────────────────────────────────────────────

    def _upsert_project_root(self, repo) -> int:
        """One project-level cluster. If one already exists (re-run) we
        update it in place to keep the same id; otherwise we insert."""
        existing = self._find_root(repo)
        name = getattr(self._config, "project_name", None) or "project"
        cluster = Cluster(
            id=existing.id if existing else None,
            name=name,
            type="project",
            framework=None,
            cohesion_score=1.0,
            entry_point=None,
            level="project",
            kind="project",
            parent_id=None,
            members=[],
        )
        return repo.upsert(cluster)

    @staticmethod
    def _find_root(repo) -> Cluster | None:
        for c in repo.all_for_tree():
            if c.level == "project":
                return c
        return None

    # ── app discovery ──────────────────────────────────────────────────

    def _resolve_apps(self) -> list[dict]:
        """Return [{name, path}]. Toml override wins when set; otherwise
        union of each skill's `discover_apps()`. Either way we filter the
        result through `IgnoreRules` so archive / vendor / .venv paths
        never become app clusters."""
        clusters_cfg = getattr(self._config, "clusters", None)
        overrides = list(getattr(clusters_cfg, "apps", []) or []) if clusters_cfg else []
        apps = self._apps_from_globs(overrides) if overrides else self._apps_from_skills()
        return self._filter_ignored(apps)

    def _filter_ignored(self, apps: list[dict]) -> list[dict]:
        """Drop apps whose path the watcher would skip. Mirrors what the
        indexer does — we don't want clusters for `archive/`, `.venv/`,
        `node_modules/`, etc."""
        from core.watcher.ignore_rules import IgnoreRules

        watcher_cfg = getattr(self._config, "watcher", None)
        patterns = list(getattr(watcher_cfg, "ignore", []) or []) if watcher_cfg else []
        rules = IgnoreRules(patterns, Path(self._config.repo_path))
        out: list[dict] = []
        for app in apps:
            try:
                p = Path(app["path"])
            except (KeyError, TypeError):
                continue
            if rules.path_is_ignored(p, is_dir=True):
                continue
            out.append(app)
        return out

    def _apps_from_globs(self, globs: list[str]) -> list[dict]:
        """Expand `[clusters] apps = ["apps/*", "services/*"]` against the
        repo root. Each matched directory becomes one app cluster."""
        repo_root = Path(self._config.repo_path).resolve()
        out: list[dict] = []
        seen: set[str] = set()
        for pattern in globs:
            for match in repo_root.glob(pattern):
                if not match.is_dir():
                    continue
                path = str(match.resolve())
                if path in seen:
                    continue
                seen.add(path)
                try:
                    rel = match.resolve().relative_to(repo_root)
                    name = ".".join(rel.parts) or match.name
                except ValueError:
                    name = match.name
                out.append({"name": name, "path": path})
        return out

    def _apps_from_skills(self) -> list[dict]:
        """Union of `Skill.discover_apps()` across loaded skills.
        Duplicate paths are de-duped; first-seen wins on name."""
        if self._skill_loader is None:
            return []
        registry = getattr(self._skill_loader, "registry", None)
        if registry is None:
            return []
        try:
            skills = list(registry.all())
        except Exception:
            return []
        out: list[dict] = []
        seen: set[str] = set()
        for skill in skills:
            fn = getattr(skill, "discover_apps", None)
            if not callable(fn):
                continue
            try:
                entries = fn() or []
            except Exception as e:
                logger.debug("skill %s discover_apps failed: %s",
                             getattr(skill, "name", skill.__class__.__name__), e)
                continue
            for entry in entries:
                try:
                    name = entry["name"]
                    path = str(Path(entry["path"]).resolve())
                except (KeyError, TypeError):
                    continue
                if path in seen:
                    continue
                seen.add(path)
                out.append({"name": name, "path": path})
        return out

    # ── app cluster upsert ─────────────────────────────────────────────

    def _upsert_app_clusters(
        self, repo, project_id: int, apps: list[dict]
    ) -> dict[str, int]:
        """Insert/update one cluster per app. Returns a map of
        absolute-path → cluster_id used by the reparenting pass."""
        existing_by_name: dict[str, Cluster] = {}
        for c in repo.all_for_tree():
            if c.level == "app":
                existing_by_name[c.name] = c

        result: dict[str, int] = {}
        for app in apps:
            name = app["name"]
            path = app["path"]
            prior = existing_by_name.get(name)
            cluster = Cluster(
                id=prior.id if prior else None,
                name=name,
                type="app",
                framework=None,
                cohesion_score=1.0,
                # `entry_point` doubles as the app directory so the dashboard
                # can resolve it back to a folder on click.
                entry_point=path,
                level="app",
                kind="app",
                parent_id=project_id,
                members=[],
            )
            cid = repo.upsert(cluster)
            result[path] = cid

        # Sweep stale app clusters: an app may have been removed from
        # cortex.toml or its apps.py deleted. Cheap rename detection is
        # out of scope — just delete unmatched 'app'-level rows whose
        # name isn't in the new set.
        new_names = {a["name"] for a in apps}
        for prior_name, prior in existing_by_name.items():
            if prior_name not in new_names:
                repo.delete(prior.id)

        return result

    # ── feature reparenting ────────────────────────────────────────────

    def _reparent_features(
        self,
        repo,
        project_id: int,
        app_id_by_path: dict[str, int],
    ) -> tuple[int, int]:
        """Walk every feature cluster and set parent_id by file-path
        match. Returns (total_features, matched_to_app)."""
        all_clusters = repo.all_for_tree()
        # Sort app paths longest-first so nested apps (e.g.
        # `services/auth` inside `services`) win over their parent.
        app_paths = sorted(app_id_by_path.keys(), key=len, reverse=True)

        total = 0
        matched = 0
        for c in all_clusters:
            if c.level != "feature":
                continue
            total += 1
            file_hint = self._file_hint_for(repo, c)
            parent_id = self._match_app_for_file(file_hint, app_paths, app_id_by_path)
            if parent_id is None:
                parent_id = project_id
            else:
                matched += 1
            if c.parent_id != parent_id:
                repo.set_parent(c.id, parent_id)
        return total, matched

    @staticmethod
    def _file_hint_for(repo, cluster: Cluster) -> str | None:
        """Best file path we can derive for an app-match attempt.
        Prefer the entry-point file (clusterers set this to the symbol's
        file when it has one); fall back to the first member's file."""
        ep = cluster.entry_point
        # entry_point may be a node id like "exec:/path/to/file.py:Func" —
        # split on ':' and take the longest path-looking chunk.
        if ep:
            for chunk in ep.split(":"):
                if "/" in chunk or "\\" in chunk:
                    return chunk
        # Fall back to a member's file (cheap — single LIMIT 1 query).
        try:
            members = repo.members_of(cluster.id)
        except Exception:
            return None
        return members[0].file if members else None

    @staticmethod
    def _match_app_for_file(
        file_path: str | None,
        app_paths_longest_first: list[str],
        app_id_by_path: dict[str, int],
    ) -> int | None:
        if not file_path:
            return None
        # Normalize: strip trailing slashes, resolve relative segments.
        try:
            normalized = str(Path(file_path).resolve())
        except (OSError, ValueError):
            normalized = file_path
        for app_path in app_paths_longest_first:
            if normalized == app_path or normalized.startswith(app_path + "/"):
                return app_id_by_path[app_path]
        return None

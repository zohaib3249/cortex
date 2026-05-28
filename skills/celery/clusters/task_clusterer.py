"""Celery task clusterer — one cluster per @task / @shared_task.

Members: the task itself + every caller that fires it (`.delay()`,
`.apply_async()`). Caller resolution is best-effort — we use the symbol
refs table for now (the same one find_symbol_usages reads).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from core.clusters.cluster_models import ClusterMember, ClusterType
from core.clusters.clusterers.base import Clusterer, Seed

logger = logging.getLogger(__name__)

_CLUSTER_KIND = "celery_task"


class TaskClusterer(Clusterer):
    cluster_type = ClusterType.EXECUTION.value

    def __init__(self, storage):
        self._storage = storage

    def seeds(self) -> Iterable[Seed]:
        db = self._storage._db
        try:
            rows = db.execute(
                "SELECT name, file FROM celery_tasks"
            ).fetchall()
        except Exception as e:
            logger.debug("task seeds query failed: %s", e)
            return
        for row in rows:
            yield Seed(
                name=row["name"],
                entry_node_id=f"task:{row['name']}",
                framework="celery",
                kind=_CLUSTER_KIND,
                file=row["file"],
            )

    def expand(self, seed: Seed) -> list[ClusterMember]:
        """Task itself + every symbol that calls it (from refs)."""
        db = self._storage._db
        task_name = seed.entry_node_id.split(":", 1)[1]

        members: list[ClusterMember] = [
            ClusterMember(symbol=task_name, file=seed.file or "", role="task"),
        ]

        # Find callers: any ref whose to_symbol contains the task name.
        # The refs table doesn't qualify by class, so this is a substring
        # match; it'll false-positive occasionally on common names.
        try:
            ref_rows = db.execute(
                "SELECT DISTINCT from_file, from_symbol FROM refs"
                " WHERE to_symbol = ? OR to_symbol LIKE ?",
                (task_name, f"%.{task_name}"),
            ).fetchall()
        except Exception as e:
            logger.debug("task caller query failed: %s", e)
            ref_rows = []

        seen = {task_name}
        for r in ref_rows:
            sym = r["from_symbol"]
            if sym in seen:
                continue
            seen.add(sym)
            members.append(ClusterMember(
                symbol=sym, file=r["from_file"] or "", role="caller",
            ))

        return members

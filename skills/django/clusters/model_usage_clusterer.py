"""Model-usage clusterer — one cluster per Django model that has callers.

For each model, finds every symbol that references it: serializers via
`django_serializers.model = <name>`, viewsets via the serializer chain,
and direct code refs via the refs table (Model.objects, Model() calls,
type hints, etc.).

Skipped if a model has fewer than 2 distinct call sites (no point
creating a cluster for an unused model).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from core.clusters.cluster_models import ClusterMember, ClusterType
from core.clusters.clusterers.base import Clusterer, Seed

logger = logging.getLogger(__name__)

_CLUSTER_KIND = "model_usage"
_MIN_CALLERS = 2  # don't make a cluster for a model nothing uses


class ModelUsageClusterer(Clusterer):
    cluster_type = ClusterType.EXECUTION.value

    def __init__(self, storage):
        self._storage = storage

    def seeds(self) -> Iterable[Seed]:
        db = self._storage._db
        try:
            rows = db.execute("SELECT name, file FROM django_models").fetchall()
        except Exception as e:
            logger.debug("model_usage seeds query failed: %s", e)
            return
        for row in rows:
            yield Seed(
                name=f"{row['name']} (usages)",
                entry_node_id=f"model_usage:{row['name']}",
                framework="django",
                kind=_CLUSTER_KIND,
                file=row["file"],
            )

    def expand(self, seed: Seed) -> list[ClusterMember]:
        db = self._storage._db
        model_name = seed.entry_node_id.split(":", 1)[1]

        # Model itself
        model_row = db.execute(
            "SELECT name, file FROM django_models WHERE name = ?",
            (model_name,),
        ).fetchone()
        if model_row is None:
            return []

        members: list[ClusterMember] = [
            ClusterMember(symbol=model_row["name"], file=model_row["file"], role="model"),
        ]
        seen = {model_row["name"]}

        # Serializers tied to this model.
        for r in db.execute(
            "SELECT name, file FROM django_serializers WHERE model = ?",
            (model_name,),
        ).fetchall():
            if r["name"] in seen:
                continue
            seen.add(r["name"])
            members.append(ClusterMember(
                symbol=r["name"], file=r["file"], role="serializer",
            ))

        # Viewsets that use one of those serializers.
        ser_names = [m.symbol for m in members if m.role == "serializer"]
        if ser_names:
            placeholders = ",".join("?" * len(ser_names))
            for r in db.execute(
                f"SELECT name, file FROM django_viewsets"
                f" WHERE serializer_class IN ({placeholders})",
                tuple(ser_names),
            ).fetchall():
                if r["name"] in seen:
                    continue
                seen.add(r["name"])
                members.append(ClusterMember(
                    symbol=r["name"], file=r["file"], role="viewset",
                ))

        # Direct callers from the refs table.
        try:
            ref_rows = db.execute(
                "SELECT DISTINCT from_file, from_symbol FROM refs"
                " WHERE to_symbol = ? OR to_symbol LIKE ?",
                (model_name, f"{model_name}.%"),
            ).fetchall()
        except Exception as e:
            logger.debug("model_usage ref query failed: %s", e)
            ref_rows = []
        for r in ref_rows:
            sym = r["from_symbol"]
            if sym in seen:
                continue
            seen.add(sym)
            members.append(ClusterMember(
                symbol=sym, file=r["from_file"] or "", role="caller",
            ))

        # Drop the cluster entirely if it'd be just the model + nothing else.
        if len(members) < (_MIN_CALLERS + 1):
            return []
        return members

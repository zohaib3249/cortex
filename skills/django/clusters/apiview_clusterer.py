"""ApiView clusterer — one cluster per DRF ApiView or function view.

These come from `django_api_chains` rows where `type` is 'apiview' or
'function_view' (the ones the chain builder collects from
ApiViewParser + function-view parser). Each becomes its own feature
cluster — they're entry points that the URL clusterer alone wouldn't
catch (no URL → ViewSet edge to expand from).

Member set: the view function/class itself. Future work: pull in any
serializer the view declares via `serializer_class`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from core.clusters.cluster_models import ClusterMember, ClusterType
from core.clusters.clusterers.base import Clusterer, Seed

logger = logging.getLogger(__name__)

_CLUSTER_KIND = "apiview"


class ApiViewClusterer(Clusterer):
    cluster_type = ClusterType.EXECUTION.value

    def __init__(self, storage):
        self._storage = storage

    def seeds(self) -> Iterable[Seed]:
        db = self._storage._db
        try:
            rows = db.execute(
                "SELECT DISTINCT view, file FROM django_api_chains"
                " WHERE type IN ('apiview', 'function_view') AND view IS NOT NULL"
            ).fetchall()
        except Exception as e:
            logger.debug("apiview seeds query failed: %s", e)
            return
        for row in rows:
            view = row["view"]
            file = row["file"] or ""
            yield Seed(
                name=view,
                entry_node_id=f"apiview:{view}",
                framework="django",
                kind=_CLUSTER_KIND,
                file=file,
            )

    def expand(self, seed: Seed) -> list[ClusterMember]:
        """The view itself + (if resolvable) its serializer + model."""
        db = self._storage._db
        view_name = seed.entry_node_id.split(":", 1)[1]
        members: list[ClusterMember] = []

        # The view itself.
        members.append(ClusterMember(
            symbol=view_name, file=seed.file or "", role="view",
        ))

        # Try to attach a serializer + model if the chain has them.
        try:
            chain = db.execute(
                "SELECT serializer, model FROM django_api_chains"
                " WHERE view = ? LIMIT 1",
                (view_name,),
            ).fetchone()
        except Exception:
            chain = None
        if chain is None:
            return members

        ser_name = chain["serializer"]
        if ser_name:
            ser_row = db.execute(
                "SELECT name, file FROM django_serializers WHERE name = ?",
                (ser_name,),
            ).fetchone()
            if ser_row is not None:
                members.append(ClusterMember(
                    symbol=ser_row["name"], file=ser_row["file"], role="serializer",
                ))

        model_name = chain["model"]
        if model_name:
            model_row = db.execute(
                "SELECT name, file FROM django_models WHERE name = ?",
                (model_name,),
            ).fetchone()
            if model_row is not None:
                members.append(ClusterMember(
                    symbol=model_row["name"], file=model_row["file"], role="model",
                ))

        return members

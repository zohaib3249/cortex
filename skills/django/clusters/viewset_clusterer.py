"""Viewset clusterer — one cluster per Django viewset.

Members include the viewset itself, its serializer, the model, and any
custom actions (which are methods on the viewset). Reads directly from
the `django_viewsets` / `django_serializers` / `django_models` tables
that the Django skill now populates (schema v3).

Skipped when the django skill isn't active (no rows in django_viewsets).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable

from core.clusters.cluster_models import ClusterMember, ClusterType
from core.clusters.clusterers.base import Clusterer, Seed

logger = logging.getLogger(__name__)

_CLUSTER_KIND = "viewset"


class ViewsetClusterer(Clusterer):
    cluster_type = ClusterType.EXECUTION.value  # viewsets are execution-flow roots

    def __init__(self, storage):
        self._storage = storage

    def seeds(self) -> Iterable[Seed]:
        db = self._storage._db
        try:
            rows = db.execute(
                "SELECT name, file, serializer_class FROM django_viewsets"
            ).fetchall()
        except Exception as e:
            logger.debug("viewset seeds query failed: %s", e)
            return
        for row in rows:
            name = row["name"]
            file = row["file"] or ""
            yield Seed(
                name=name,
                entry_node_id=f"viewset:{name}",
                framework="django",
                kind=_CLUSTER_KIND,
                file=file,
            )

    def expand(self, seed: Seed) -> list[ClusterMember]:
        """Pull viewset row + its serializer + model + actions; emit each as a member."""
        db = self._storage._db
        viewset_name = seed.entry_node_id.split(":", 1)[1]
        try:
            vs = db.execute(
                "SELECT name, file, line, serializer_class, actions"
                " FROM django_viewsets WHERE name = ?",
                (viewset_name,),
            ).fetchone()
        except Exception as e:
            logger.debug("viewset expand query failed: %s", e)
            return []
        if vs is None:
            return []

        members: list[ClusterMember] = []
        # 1. The viewset itself.
        members.append(ClusterMember(
            symbol=vs["name"], file=vs["file"], role="viewset",
        ))

        # 2. Serializer.
        ser_class = vs["serializer_class"]
        ser_model = None
        if ser_class:
            ser_row = db.execute(
                "SELECT name, file, model FROM django_serializers WHERE name = ?",
                (ser_class,),
            ).fetchone()
            if ser_row is not None:
                ser_model = ser_row["model"]
                members.append(ClusterMember(
                    symbol=ser_row["name"], file=ser_row["file"], role="serializer",
                ))

        # 3. Model (resolved via serializer).
        if ser_model:
            model_row = db.execute(
                "SELECT name, file FROM django_models WHERE name = ?",
                (ser_model,),
            ).fetchone()
            if model_row is not None:
                members.append(ClusterMember(
                    symbol=model_row["name"], file=model_row["file"], role="model",
                ))

        # 4. Custom actions (DRF @action decorators on the viewset).
        try:
            actions = json.loads(vs["actions"] or "[]")
        except Exception:
            actions = []
        for action in actions:
            if not isinstance(action, dict):
                continue
            action_name = action.get("name")
            if not action_name:
                continue
            members.append(ClusterMember(
                symbol=f"{vs['name']}.{action_name}",
                file=vs["file"],
                role="action",
            ))

        return members

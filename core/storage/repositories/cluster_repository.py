"""CRUD for `clusters` + `cluster_members`.

Mirrors `SymbolRepository`'s style verbatim: raw `self._db.execute(SQL, …)`,
explicit `begin_batch()` / `end_batch()` for bulk writes, plain dataclasses
returned to callers from `core.clusters.cluster_models`. No ORM.

The DB schema lives in `core/storage/schema/clusters_schema.sql`; this file
is the only place that knows the column layout.
"""

from __future__ import annotations

import logging
import time

from core.clusters.cluster_models import Cluster, ClusterMember
from core.storage.adapters.sqlite_adapter import SqliteAdapter

logger = logging.getLogger(__name__)


class ClusterRepository:
    def __init__(self, db: SqliteAdapter):
        self._db = db
        self._defer_commit = False

    # ── batch mode (matches SymbolRepository.begin_batch / end_batch) ──

    def begin_batch(self) -> None:
        self._defer_commit = True

    def end_batch(self) -> None:
        if self._defer_commit:
            self._defer_commit = False
            self._db.commit()

    def _maybe_commit(self) -> None:
        if not self._defer_commit:
            self._db.commit()

    # ── writes ─────────────────────────────────────────────────────────

    def upsert(self, cluster: Cluster) -> int:
        """Insert or update a cluster header. Returns the cluster id.

        Replaces members atomically when the cluster carries a `members`
        list: old members for this cluster are wiped, new ones inserted.
        Pass `cluster.members = []` to clear; pass with values to replace.
        """
        now = cluster.last_updated or time.time()
        if cluster.id is None:
            cur = self._db.execute(
                "INSERT INTO clusters"
                " (name, type, framework, cohesion_score, entry_point, last_updated,"
                "  parent_id, level, kind)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    cluster.name,
                    cluster.type,
                    cluster.framework,
                    cluster.cohesion_score,
                    cluster.entry_point,
                    now,
                    cluster.parent_id,
                    cluster.level or "feature",
                    cluster.kind,
                ),
            )
            cluster_id = int(cur.lastrowid)
        else:
            cluster_id = cluster.id
            self._db.execute(
                "UPDATE clusters SET"
                " name = ?, type = ?, framework = ?, cohesion_score = ?,"
                " entry_point = ?, last_updated = ?,"
                " parent_id = ?, level = ?, kind = ?"
                " WHERE id = ?",
                (
                    cluster.name,
                    cluster.type,
                    cluster.framework,
                    cluster.cohesion_score,
                    cluster.entry_point,
                    now,
                    cluster.parent_id,
                    cluster.level or "feature",
                    cluster.kind,
                    cluster_id,
                ),
            )

        self._db.execute(
            "DELETE FROM cluster_members WHERE cluster_id = ?", (cluster_id,)
        )
        if cluster.members:
            self._db.executemany(
                "INSERT OR IGNORE INTO cluster_members"
                " (cluster_id, symbol, role, file) VALUES (?, ?, ?, ?)",
                [(cluster_id, m.symbol, m.role, m.file) for m in cluster.members],
            )

        self._maybe_commit()
        return cluster_id

    def delete(self, cluster_id: int) -> None:
        # `cluster_members.cluster_id` has ON DELETE CASCADE; one delete is enough.
        self._db.execute("DELETE FROM clusters WHERE id = ?", (cluster_id,))
        self._maybe_commit()

    def delete_all_of_type(self, cluster_type: str) -> int:
        """Used by full rebuilds: wipe every cluster of one kind before rewriting."""
        cur = self._db.execute(
            "DELETE FROM clusters WHERE type = ?", (cluster_type,)
        )
        self._maybe_commit()
        return cur.rowcount or 0

    # ── reads ──────────────────────────────────────────────────────────

    def count(self) -> int:
        row = self._db.execute("SELECT COUNT(*) FROM clusters").fetchone()
        return int(row[0]) if row else 0

    def count_by_type(self) -> dict[str, int]:
        rows = self._db.execute(
            "SELECT type, COUNT(*) AS n FROM clusters GROUP BY type"
        ).fetchall()
        return {r["type"]: int(r["n"]) for r in rows}

    def get(self, cluster_id: int, *, with_members: bool = True) -> Cluster | None:
        row = self._db.execute(
            "SELECT id, name, type, framework, cohesion_score, entry_point,"
            " last_updated, parent_id, level, kind FROM clusters WHERE id = ?",
            (cluster_id,),
        ).fetchone()
        if row is None:
            return None
        cluster = _cluster_from_row(row)
        if with_members:
            cluster.members = self.members_of(cluster_id)
            cluster.member_count = len(cluster.members)
        else:
            cluster.member_count = self._member_count(cluster_id)
        return cluster

    def members_of(self, cluster_id: int, *, role: str | None = None) -> list[ClusterMember]:
        if role is not None:
            rows = self._db.execute(
                "SELECT symbol, role, file FROM cluster_members"
                " WHERE cluster_id = ? AND role = ?",
                (cluster_id, role),
            ).fetchall()
        else:
            rows = self._db.execute(
                "SELECT symbol, role, file FROM cluster_members"
                " WHERE cluster_id = ?",
                (cluster_id,),
            ).fetchall()
        return [
            ClusterMember(symbol=r["symbol"], role=r["role"], file=r["file"])
            for r in rows
        ]

    def _member_count(self, cluster_id: int) -> int:
        row = self._db.execute(
            "SELECT COUNT(*) FROM cluster_members WHERE cluster_id = ?",
            (cluster_id,),
        ).fetchone()
        return int(row[0]) if row else 0

    def list(
        self,
        *,
        type: str | None = None,
        framework: str | None = None,
        member_contains: str | None = None,
        limit: int = 20,
    ) -> list[Cluster]:
        """List clusters with optional filters. Returns headers + member_count,
        but NOT the full member list (cheap, dashboard-friendly).
        """
        where: list[str] = []
        params: list[object] = []
        if type is not None:
            where.append("c.type = ?")
            params.append(type)
        if framework is not None:
            where.append("c.framework = ?")
            params.append(framework)

        # `member_contains` does a substring match on cluster_members.symbol —
        # used by the dashboard "search for the user-checkout cluster" UX.
        join_clause = ""
        if member_contains:
            join_clause = (
                " JOIN cluster_members m ON m.cluster_id = c.id"
                " AND m.symbol LIKE ?"
            )
            params.append(f"%{member_contains}%")

        sql = (
            "SELECT DISTINCT c.id, c.name, c.type, c.framework, c.cohesion_score,"
            " c.entry_point, c.last_updated, c.parent_id, c.level, c.kind"
            " FROM clusters c"
            + join_clause
        )
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY c.last_updated DESC LIMIT ?"
        params.append(int(limit))

        rows = self._db.execute(sql, tuple(params)).fetchall()
        clusters = [_cluster_from_row(r) for r in rows]

        # Fill in member_count cheaply — one aggregate query covering all hits.
        if clusters:
            ids = [c.id for c in clusters]
            placeholders = ",".join("?" * len(ids))
            counts = {
                r["cluster_id"]: int(r["n"])
                for r in self._db.execute(
                    f"SELECT cluster_id, COUNT(*) AS n FROM cluster_members"
                    f" WHERE cluster_id IN ({placeholders}) GROUP BY cluster_id",
                    tuple(ids),
                ).fetchall()
            }
            for c in clusters:
                c.member_count = counts.get(c.id, 0)
        return clusters

    def clusters_containing(self, symbol: str) -> list[int]:
        """Membership index lookup — used by the partial updater to decide
        which clusters need recomputing when a symbol changes."""
        rows = self._db.execute(
            "SELECT DISTINCT cluster_id FROM cluster_members WHERE symbol = ?",
            (symbol,),
        ).fetchall()
        return [int(r["cluster_id"]) for r in rows]

    def clusters_touching_file(self, file_path: str) -> list[int]:
        """Same idea as `clusters_containing` but keyed on file path — used
        when the watcher emits SYMBOLS_UPDATED and we don't know which
        symbols inside the file changed."""
        rows = self._db.execute(
            "SELECT DISTINCT cluster_id FROM cluster_members WHERE file = ?",
            (file_path,),
        ).fetchall()
        return [int(r["cluster_id"]) for r in rows]

    def all_for_tree(self) -> list[Cluster]:
        """All clusters across the project, in id order. Used by the
        /api/clusters/tree endpoint and the hierarchy builder."""
        rows = self._db.execute(
            "SELECT id, name, type, framework, cohesion_score, entry_point,"
            " last_updated, parent_id, level, kind FROM clusters"
            " ORDER BY level, id"
        ).fetchall()
        clusters: list[Cluster] = []
        if not rows:
            return clusters
        # Build member_count in a single aggregate query.
        counts = {
            r["cluster_id"]: int(r["n"])
            for r in self._db.execute(
                "SELECT cluster_id, COUNT(*) AS n FROM cluster_members GROUP BY cluster_id"
            ).fetchall()
        }
        for r in rows:
            c = _cluster_from_row(r)
            c.member_count = counts.get(c.id, 0)
            clusters.append(c)
        return clusters

    def set_parent(self, cluster_id: int, parent_id: int | None) -> None:
        """Used by the hierarchy builder once it's decided what app a
        feature cluster belongs to. Cheap UPDATE; no member changes."""
        self._db.execute(
            "UPDATE clusters SET parent_id = ? WHERE id = ?",
            (parent_id, int(cluster_id)),
        )
        self._maybe_commit()

    def related_to_symbol(self, symbol: str, *, limit: int = 20) -> dict:
        """Return clusters containing `symbol` plus clusters that share at
        least one member with them. Two-stage SQL — first the direct hits,
        then a join to find sibling clusters.

        Used by the `get_related_clusters` MCP tool. Single shape:
          {"direct": [Cluster, …], "related": [Cluster, …]}
        """
        direct_rows = self._db.execute(
            "SELECT DISTINCT c.id, c.name, c.type, c.framework, c.cohesion_score,"
            " c.entry_point, c.last_updated, c.parent_id, c.level, c.kind"
            " FROM clusters c JOIN cluster_members m ON m.cluster_id = c.id"
            " WHERE m.symbol = ?"
            " ORDER BY c.last_updated DESC LIMIT ?",
            (symbol, int(limit)),
        ).fetchall()
        direct = [_cluster_from_row(r) for r in direct_rows]
        if not direct:
            return {"direct": [], "related": []}

        direct_ids = [c.id for c in direct]
        placeholders = ",".join("?" * len(direct_ids))
        related_rows = self._db.execute(
            f"SELECT DISTINCT c2.id, c2.name, c2.type, c2.framework,"
            f" c2.cohesion_score, c2.entry_point, c2.last_updated,"
            f" c2.parent_id, c2.level, c2.kind"
            f" FROM cluster_members m1"
            f" JOIN cluster_members m2 ON m2.symbol = m1.symbol AND m2.file = m1.file"
            f"   AND m2.cluster_id != m1.cluster_id"
            f" JOIN clusters c2 ON c2.id = m2.cluster_id"
            f" WHERE m1.cluster_id IN ({placeholders})"
            f"   AND c2.id NOT IN ({placeholders})"
            f" ORDER BY c2.last_updated DESC LIMIT ?",
            tuple(direct_ids) + tuple(direct_ids) + (int(limit),),
        ).fetchall()
        return {
            "direct": direct,
            "related": [_cluster_from_row(r) for r in related_rows],
        }


# ── helpers ────────────────────────────────────────────────────────────


def _cluster_from_row(row) -> Cluster:
    """Build a Cluster from a sqlite3.Row over the `clusters` table.
    Handles both v2 (no hierarchy cols) and v3 (parent_id/level/kind)
    by checking the row keys."""
    keys = row.keys() if hasattr(row, "keys") else []
    return Cluster(
        id=int(row["id"]),
        name=row["name"],
        type=row["type"],
        framework=row["framework"],
        cohesion_score=float(row["cohesion_score"]),
        entry_point=row["entry_point"],
        last_updated=float(row["last_updated"]),
        parent_id=(int(row["parent_id"]) if "parent_id" in keys and row["parent_id"] is not None else None),
        level=(row["level"] if "level" in keys and row["level"] else "feature"),
        kind=(row["kind"] if "kind" in keys else None),
    )

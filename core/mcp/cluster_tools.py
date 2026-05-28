"""MCP tools for the cluster engine.

Three read-only tools — the minimum surface needed for the dashboard tab
and for agents to ask "what cluster is this symbol in?".

  - find_clusters: filtered listing
  - get_cluster:    header + full member list for one cluster
  - get_cluster_members: paginated member rows

The handlers return plain dicts (matches how core_tools.py serializes).
Empty results when the cluster engine is disabled or hasn't run yet.
"""

from __future__ import annotations

from dataclasses import asdict

from .tool_registry import ToolDefinition, ToolRegistry


def register_cluster_tools(registry: ToolRegistry, storage) -> None:
    """Register the cluster query tools. Safe to call when storage.clusters
    is empty — tools just return [] in that case."""
    registry.register_many([
        ToolDefinition(
            name="find_clusters",
            description=(
                "List clusters by type / framework / symbol membership. "
                "Returns headers (no full member list — use get_cluster for that). "
                "Empty list means no clusters built yet."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "description": "execution | pattern | change",
                    },
                    "framework": {"type": "string"},
                    "member_contains": {
                        "type": "string",
                        "description": "Substring filter on member symbol names",
                    },
                    "limit": {"type": "integer", "default": 20},
                },
            },
            handler=lambda type=None, framework=None, member_contains=None, limit=20:
                _list_clusters(storage, type, framework, member_contains, limit),
        ),
        ToolDefinition(
            name="get_cluster",
            description=(
                "Return one cluster's header + full member list. "
                "Use after `find_clusters` to drill in."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                },
                "required": ["id"],
            },
            handler=lambda id: _get_cluster(storage, id),
        ),
        ToolDefinition(
            name="get_cluster_members",
            description=(
                "Paginated member list for a cluster. Use when a cluster has "
                "many members and you only want a slice."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "role": {"type": "string"},
                },
                "required": ["id"],
            },
            handler=lambda id, role=None: _get_members(storage, id, role),
        ),
        ToolDefinition(
            name="get_related_clusters",
            description=(
                "Given a symbol, return clusters containing it plus clusters "
                "that share members with them. Useful for 'what else does "
                "this touch?' questions without composing 3-4 separate calls."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "limit": {"type": "integer", "default": 20},
                },
                "required": ["symbol"],
            },
            handler=lambda symbol, limit=20: _related_clusters(storage, symbol, limit),
        ),
    ])


# ── handler helpers ────────────────────────────────────────────────────


def _list_clusters(storage, type, framework, member_contains, limit) -> list[dict]:
    repo = getattr(storage, "clusters", None)
    if repo is None:
        return []
    clusters = repo.list(
        type=type,
        framework=framework,
        member_contains=member_contains,
        limit=int(limit or 20),
    )
    return [_cluster_header_dict(c) for c in clusters]


def _get_cluster(storage, cluster_id) -> dict:
    repo = getattr(storage, "clusters", None)
    if repo is None:
        return {"error": "cluster engine disabled"}
    cluster = repo.get(int(cluster_id), with_members=True)
    if cluster is None:
        return {"error": f"cluster {cluster_id} not found"}
    out = _cluster_header_dict(cluster)
    out["members"] = [asdict(m) for m in cluster.members]
    return out


def _get_members(storage, cluster_id, role) -> list[dict]:
    repo = getattr(storage, "clusters", None)
    if repo is None:
        return []
    members = repo.members_of(int(cluster_id), role=role)
    return [asdict(m) for m in members]


def _related_clusters(storage, symbol: str, limit) -> dict:
    repo = getattr(storage, "clusters", None)
    if repo is None:
        return {"direct": [], "related": []}
    result = repo.related_to_symbol(symbol, limit=int(limit or 20))
    return {
        "direct": [_cluster_header_dict(c) for c in result.get("direct", [])],
        "related": [_cluster_header_dict(c) for c in result.get("related", [])],
    }


def _cluster_header_dict(cluster) -> dict:
    return {
        "id": cluster.id,
        "name": cluster.name,
        "type": cluster.type,
        "framework": cluster.framework,
        "cohesion_score": cluster.cohesion_score,
        "entry_point": cluster.entry_point,
        "last_updated": cluster.last_updated,
        "member_count": cluster.member_count,
    }

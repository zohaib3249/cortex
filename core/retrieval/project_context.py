"""Build token-optimized full-project context for agents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.mcp.compact import build_file_tree
from core.retrieval.token_optimizer import TokenOptimizer
from core.storage.skill_index import SkillIndexStore


def _estimate_tokens(obj: Any) -> int:
    return max(1, len(json.dumps(obj, default=str)) // 4)


def _truncate_doc(doc: str | None, limit: int = 160) -> str | None:
    if not doc:
        return None
    text = " ".join(doc.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


class ProjectContextBuilder:
    def __init__(
        self,
        storage,
        graph_engine=None,
        repo_path: Path | str | None = None,
        project_name: str = "project",
        skill_loader=None,
        token_budget: int = 8000,
    ):
        self._storage = storage
        self._graph = graph_engine
        self._repo_path = Path(repo_path) if repo_path else Path()
        self._project_name = project_name
        self._skill_loader = skill_loader
        self._budget = token_budget
        self._optimizer = TokenOptimizer()
        self._skill_index = SkillIndexStore(self._repo_path)

    def build(self, sections: list[str] | None = None, budget: int | None = None) -> dict:
        budget = budget or self._budget
        sections = sections or ["summary", "files", "graph", "skills", "symbols_compact"]

        payload: dict[str, Any] = {
            "project": self._project_name,
            "repo_path": str(self._repo_path),
            "token_budget": budget,
        }

        if "summary" in sections:
            stats = self._storage.stats()
            gstats = self._graph.stats() if self._graph else {"nodes": 0, "edges": 0}
            payload["summary"] = {
                "files": stats.get("files", 0),
                "symbols": stats.get("symbols", 0),
                "graph_nodes": gstats.get("nodes", 0),
                "graph_edges": gstats.get("edges", 0),
                "active_skills": (
                    [s.name for s in self._skill_loader.registry.all()]
                    if self._skill_loader
                    else []
                ),
            }

        if "symbols_compact" in sections:
            payload["symbols_compact"] = self._compact_symbol_index()

        if "graph" in sections and self._graph:
            payload["graph_overview"] = {
                "stats": self._graph.stats(),
                "sample_edges_by_type": self._sample_edges(30),
            }

        if "skills" in sections:
            payload["skills"] = self._skill_summaries()

        if "files" in sections:
            paths = self._storage.symbols.all_file_paths()
            payload["file_tree"] = build_file_tree(paths, self._repo_path.resolve())
            payload["file_index"] = self._file_index(compact=True)

        payload["estimated_tokens"] = _estimate_tokens(payload)
        if payload["estimated_tokens"] > budget:
            payload = self._shrink(payload, budget)

        payload["estimated_tokens"] = _estimate_tokens(payload)
        return payload

    def _compact_symbol_index(self) -> list[dict]:
        rows = []
        for path in self._storage.symbols.all_file_paths()[:200]:
            try:
                rel = str(Path(path).resolve().relative_to(self._repo_path.resolve()))
            except ValueError:
                rel = Path(path).name
            meta = self._storage.symbols.get_file_metadata(path)
            if not meta:
                continue
            entry = {"path": rel, "classes": [], "functions": []}
            for c in meta.get("classes", [])[:15]:
                entry["classes"].append({
                    "name": c["name"],
                    "line": c.get("line_start"),
                    "doc": _truncate_doc(c.get("docstring"), 80),
                    "methods": [
                        {
                            "name": m["name"],
                            "doc": _truncate_doc(m.get("docstring"), 60),
                            "returns": m.get("returns"),
                        }
                        for m in c.get("methods", [])[:12]
                    ],
                })
            for f in meta.get("functions", [])[:20]:
                if not f["name"].startswith("_"):
                    entry["functions"].append({
                        "name": f["name"],
                        "doc": _truncate_doc(f.get("docstring"), 80),
                    })
            rows.append(entry)
        return rows

    def _file_index(self, compact: bool = True) -> list[str]:
        paths = self._storage.symbols.all_file_paths()
        out = []
        for p in sorted(paths):
            try:
                out.append(str(Path(p).resolve().relative_to(self._repo_path.resolve())))
            except ValueError:
                out.append(p)
        return out[:500] if compact else out

    def _sample_edges(self, limit: int) -> dict:
        if not self._graph:
            return {}
        by_type: dict[str, list] = {}
        for e in self._graph._storage.all_edges()[: limit * 3]:
            t = e.type.value if hasattr(e.type, "value") else str(e.type)
            if t not in by_type:
                by_type[t] = []
            if len(by_type[t]) < 8:
                by_type[t].append({"from": e.from_id, "to": e.to_id})
        return by_type

    def _skill_summaries(self) -> dict:
        summaries = {}
        stored = self._skill_index.load_all()
        for name, data in stored.items():
            summaries[name] = data.get("summary", {})
            if not summaries[name] and isinstance(data, dict):
                summaries[name] = {
                    k: v for k, v in data.items()
                    if k in ("counts", "api_chains", "api_routes_sample", "components", "routes")
                }
                if "files" in data:
                    summaries[name]["indexed_files"] = len(data["files"])
        if self._skill_loader:
            for skill in self._skill_loader.registry.all():
                if skill.name not in summaries:
                    summaries[skill.name] = {"tools": len(skill.get_tools()), "healthy": skill.health_check()}
        return summaries

    def _shrink(self, payload: dict, budget: int) -> dict:
        order = ["symbols_compact", "file_index", "graph_overview", "skills"]
        for key in order:
            if payload.get("estimated_tokens", _estimate_tokens(payload)) <= budget:
                break
            if key in payload:
                if key == "symbols_compact" and isinstance(payload[key], list):
                    payload[key] = payload[key][: max(10, len(payload[key]) // 2)]
                elif key == "file_index":
                    payload[key] = payload[key][:100]
                elif key == "skills":
                    for sk in list(payload[key].keys()):
                        if isinstance(payload[key][sk], dict):
                            payload[key][sk] = {"truncated": True, "keys": list(payload[key][sk].keys())[:10]}
        if _estimate_tokens(payload) > budget:
            payload["symbols_compact"] = payload.get("symbols_compact", [])[:5]
            payload["_note"] = "Response trimmed to fit token budget; request a file or symbol for full detail."
        return payload

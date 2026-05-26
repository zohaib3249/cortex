import json
from .query_models import ContextItem, ContextPayload


class TokenOptimizer:
    """
    Trims a ContextPayload to fit within a token budget
    without losing the highest-value items.
    """

    # Priority: exact symbol matches > graph paths > file metadata > semantic
    _PRIORITY = {"symbol": 0, "usage": 1, "graph": 2, "file": 3, "semantic": 4}

    def optimize(self, payload: ContextPayload, budget: int) -> ContextPayload:
        items = sorted(payload.items, key=lambda i: self._PRIORITY.get(i.type, 9))

        kept: list[ContextItem] = []
        used = 0

        for item in items:
            cost = item.token_estimate or max(1, len(json.dumps(item.content, default=str)) // 4)
            if used + cost <= budget:
                kept.append(item)
                used += cost
            else:
                trimmed = self._trim_item(item, budget - used)
                if trimmed is not None:
                    kept.append(trimmed)
                    used += trimmed.token_estimate
                if used >= budget:
                    break

        payload.items = kept
        payload.total_tokens = used
        return payload

    def _trim_item(self, item: ContextItem, remaining: int) -> ContextItem | None:
        if remaining < 50:
            return None

        content = item.content
        if isinstance(content, dict):
            trimmed = {}
            cost = 0
            for k, v in content.items():
                v_str = json.dumps(v, default=str)
                v_cost = len(v_str) // 4
                if cost + v_cost < remaining:
                    trimmed[k] = v
                    cost += v_cost
                else:
                    trimmed[k] = "..."
            return ContextItem(
                type=item.type,
                label=item.label + " [trimmed]",
                content=trimmed,
                token_estimate=cost,
            )

        return None

    def optimize_dict(self, data: dict, budget: int) -> dict:
        """Shrink a plain dict for agent responses."""
        import copy
        out = copy.deepcopy(data)

        def _walk(obj, depth: int = 0):
            if depth > 8:
                return
            if isinstance(obj, dict):
                for k, v in list(obj.items()):
                    if k == "docstring" and isinstance(v, str) and len(v) > 200:
                        obj[k] = v[:199] + "…"
                    elif isinstance(v, list) and len(v) > 25:
                        obj[k] = v[:25]
                        obj[f"{k}_truncated"] = True
                    else:
                        _walk(v, depth + 1)
            elif isinstance(obj, list):
                if len(obj) > 25:
                    del obj[25:]
                for item in obj:
                    _walk(item, depth + 1)

        _walk(out)
        cost = len(json.dumps(out, default=str)) // 4
        if cost > budget:
            for key in ("symbols_compact", "file_index", "api_chains", "skills"):
                if key in out and isinstance(out[key], list):
                    out[key] = out[key][: max(5, budget // 200)]
            out["_trimmed"] = True
        return out

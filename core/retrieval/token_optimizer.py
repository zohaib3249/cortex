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

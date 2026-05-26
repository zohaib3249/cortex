from .query_models import ContextPayload, ContextItem
from .token_optimizer import TokenOptimizer


class ContextBuilder:
    """Assembles a final LLM-ready ContextPayload from multiple retrieval results."""

    def __init__(self, token_budget: int = 8000):
        self._budget = token_budget
        self._optimizer = TokenOptimizer()

    def build(self, query: str, items: list[ContextItem], strategy: str = "combined") -> ContextPayload:
        payload = ContextPayload(
            query=query,
            items=items,
            total_tokens=sum(i.token_estimate for i in items),
            strategy_used=strategy,
        )

        if payload.total_tokens > self._budget:
            payload = self._optimizer.optimize(payload, self._budget)

        return payload

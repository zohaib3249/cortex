from dataclasses import dataclass, field
from enum import Enum


class RetrievalStrategy(str, Enum):
    EXACT = "exact"
    GRAPH = "graph"
    SEMANTIC = "semantic"
    COMBINED = "combined"


@dataclass
class RetrievalQuery:
    query: str
    strategy: RetrievalStrategy = RetrievalStrategy.COMBINED
    file_filter: str | None = None
    graph_depth: int = 2
    max_tokens: int = 8000


@dataclass
class ContextItem:
    type: str        # "symbol", "file", "graph", "semantic"
    label: str
    content: dict
    token_estimate: int = 0


@dataclass
class ContextPayload:
    query: str
    items: list[ContextItem] = field(default_factory=list)
    total_tokens: int = 0
    strategy_used: str = ""

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "strategy": self.strategy_used,
            "total_tokens": self.total_tokens,
            "items": [{"type": i.type, "label": i.label, "content": i.content} for i in self.items],
        }

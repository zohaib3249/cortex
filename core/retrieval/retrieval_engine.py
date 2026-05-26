import logging
from .query_models import RetrievalQuery, RetrievalStrategy, ContextPayload, ContextItem
from .symbol_retriever import SymbolRetriever
from .graph_retriever import GraphRetriever
from .semantic_retriever import SemanticRetriever
from .context_builder import ContextBuilder

logger = logging.getLogger(__name__)


class RetrievalEngine:
    """
    Main dispatcher. Routes queries to the right retrievers,
    assembles and optimizes the final context payload.
    """

    def __init__(self, storage, graph_engine, vector_db_path: str, token_budget: int = 8000, semantic_fallback: bool = True):
        self._symbols = SymbolRetriever(storage)
        self._graph = GraphRetriever(graph_engine)
        self._semantic = SemanticRetriever(vector_db_path)
        self._builder = ContextBuilder(token_budget)
        self._semantic_fallback = semantic_fallback

        self._semantic.initialize()

    def query(self, q: RetrievalQuery) -> ContextPayload:
        items: list[ContextItem] = []

        if q.strategy in (RetrievalStrategy.EXACT, RetrievalStrategy.COMBINED):
            exact = self._symbols.find(q.query, q.file_filter)
            items.extend(exact)

        if q.strategy in (RetrievalStrategy.GRAPH, RetrievalStrategy.COMBINED) and items:
            for item in list(items):
                file_path = item.content.get("file", "")
                name = item.content.get("name", q.query)
                if file_path and name:
                    graph_item = self._graph.trace_calls(file_path, name, q.graph_depth)
                    items.append(graph_item)

        if self._semantic_fallback and not items:
            semantic = self._semantic.search(q.query)
            items.extend(semantic)

            for s_item in semantic:
                sym_id = s_item.content.get("id", "")
                if ":" in sym_id:
                    _, name = sym_id.split(":", 1)
                    exact = self._symbols.find(name, q.file_filter)
                    items.extend(exact)

        strategy = q.strategy.value if items else "semantic_fallback"
        payload = self._builder.build(q.query, items, strategy=strategy)
        logger.debug(f"retrieval: {len(payload.items)} items, {payload.total_tokens} tokens")
        return payload

    def find_symbol(self, name: str, file_filter: str | None = None) -> ContextPayload:
        q = RetrievalQuery(query=name, strategy=RetrievalStrategy.COMBINED, file_filter=file_filter)
        return self.query(q)

    def find_usages(self, name: str) -> ContextPayload:
        items = self._symbols.find_usages(name)
        return self._builder.build(name, items, strategy="exact_usages")

    def get_file(self, path: str) -> ContextPayload:
        item = self._symbols.get_file(path)
        items = [item] if item else []
        return self._builder.build(path, items, strategy="file_metadata")

    def trace_calls(self, file_path: str, symbol: str, depth: int = 3) -> ContextPayload:
        item = self._graph.trace_calls(file_path, symbol, depth)
        return self._builder.build(symbol, [item], strategy="call_trace")

    def trace_endpoint(self, url: str) -> ContextPayload:
        item = self._graph.trace_endpoint(url)
        return self._builder.build(url, [item], strategy="endpoint_trace")
